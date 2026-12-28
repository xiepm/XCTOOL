"""Resolve the declared CSV tool in the selected library without borrowing names from another library."""
from collections import defaultdict
from pathlib import Path
import hashlib

class Library:
    def __init__(self,ref):
        import ms_tool_library_reader as reader,xc_hole_tools as holes
        self.ref=dict(ref)
        self.path=ref['path']
        self.raw=Path(self.path).read_bytes()
        if hashlib.sha256(self.raw).hexdigest()!=ref['sha256']:raise ValueError('刀库内容已变化')
        self.data=reader.parse_bytes(self.raw,self.path)
        self.named=defaultdict(list)
        for rec in self.data['records']:self.named[rec['name']['value']].append(rec)
        catalog=holes.catalog(self.path)
        if catalog['sha256']!=self.ref['sha256']:raise ValueError('孔刀目录与原刀库版本不一致')
        self.holes={v['index']:v for v in catalog['tools']}
        if len(self.holes)!=len(catalog['tools']):raise ValueError('孔刀目录原记录索引不唯一')
    def read(self,name):
        records=self.named.get(name,[])
        if len(records)!=1:raise ValueError('刀具名称不唯一' if records else '库内无此刀名')
        return self._read(records[0])

    def check_preview(self,row):
        """Recheck tool claims made by xc_template_match.qualify."""
        if 'tool_status' not in row and 'tool_id' not in row:return
        name=row['tool']
        records=self.named.get(name,())
        status=('rule' if not name or name.startswith('{') else
                'missing' if not records else 'ambiguous' if len(records)>1 else 'named')
        if row.get('tool_status','named')!=status:
            raise ValueError('预览刀具与所选刀库的记录状态冲突')
        identity=None
        if status=='named':
            rec=records[0]
            identity='%s:%d:%d'%(self.ref['sha256'],rec['index'],rec['offset'])
        if row.get('tool_id')!=identity:
            raise ValueError('预览刀具的库、索引或偏移不符')

    def read_source(self,identity):
        # A name is not a durable key. Equal display names stay ambiguous
        # for the name-only API even if some dimensions happen to match.
        if not isinstance(identity,str):raise ValueError('缺少原始刀具标识')
        parts=identity.split(':')
        if len(parts)!=3 or parts[0]!=self.ref['sha256'] or not parts[1].isdigit():
            raise ValueError('原始刀具标识不符')
        idx=int(parts[1])
        if not 0<=idx<len(self.data['records']):raise ValueError('刀具索引越界')
        rec=self.data['records'][idx]
        if identity!='%s:%d:%d'%(parts[0],rec['index'],rec['offset']):
            raise ValueError('原始刀具偏移不符')
        return self._read(rec)

    def _read(self,rec,*,browse=False):
        import xc_auto_tools as mills,xc_frame_chamfer as chamfer
        name=rec['name']['value']
        idx=rec['index']
        codes=tuple(v['value'] for v in rec['integers_a'])
        key='%s:%d:%d'%(self.ref['sha256'],idx,rec['offset'])
        if idx in self.holes:
            row=dict(self.holes[idx])
            if row['family']=='countersink':
                row['countersink_included_angle_deg']=180.-2.*row['fields']['250']['value']
                if not 0<row['countersink_included_angle_deg']<180:raise ValueError('沉头刀角度不符')
            if row['family']=='thread_mill' and row['fields']['2F0']['value']==0:
                # UF1187 = 0 is Unified. The automatic Metric route continues to require 5.
                f={k:v['value'] for k,v in row['fields'].items()}
                if not 0<f['1B8']<=f['1B0'] or not f['2A8']>0:raise ValueError('螺纹铣刀刀杆或螺距不符合要求')
                row['angled_fields']=dict(TlDiameterBuilder=f['1B0'],TlHeightBuilder=f['268'],
                    TlFluteLnBuilder=f['2B0'],TlNumFlutesBuilder=f['2B8'],TlPitchBuilder=f['2A8'],TlShankDiaBuilder=f['1B8'])
                row.update(uf_codes=[2,10],native_form=0)
        else:
            row=mills._record(rec,self.data,self.raw,self.path,None,native_types=True)
            if codes==(0,1,5):
                f=rec['fields_by_memory_offset']
                if f['248']['value']==45. and f['200']['value']>f['1B0']['value']*.5:
                    row['reasons']=['SOURCE_CHAMFER_CROSSES_TOOL_CENTERLINE']
                    row['sourcekind']='chamfer'
                else:
                    row['chamfer']=chamfer.tool_contract(dict(row,original_record=rec,source_id=key))
                    row['reasons']=[]
            elif codes in ((0,2,4),(0,1,1),(0,1,4)):
                row.update(angled(rec,codes))
                row['reasons']=[]
            # The catalog already has the hash-checked snapshot and _record validated
            # the geometry. Actual lookup/creation still re-reads the selected source.
            elif not browse and not row['reasons']:mills.native_mill_metadata(row)
        if row['id']!=key or name!=row['name']:raise ValueError('刀具版本或来源错位')
        return dict(row,selected_id=key)

def create_tool(part,nx,row,prefix):
    """Bind one unmodified catalog item. The caller owns the undo mark and checks availability."""
    import complex_cam as cc
    from WorkbenchCurrent import allowed
    if not allowed(nx,part):raise ValueError('原刀库复核仅支持 NX 独立会话')
    if row['reasons']:raise ValueError(str(row['reasons']))
    setup=part.CAMSetup
    if hashlib.sha256(Path(row['source']).read_bytes()).hexdigest()!=row['sha256']:raise ValueError('刀库哈希已改变')
    if 'angled_fields' in row:
        uf=nx.UF.UFSession.GetUFSession()
        groups=setup.CAMGroupCollection
        number=cc._next_tool_number(cc._reserved_tool_numbers(setup,nx,uf))
        tool=groups.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),row['template'],row['subtype'],
                               nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,prefix+'_ANGLE')
        setup.SetTemplateStatus([tool],False,False)
        with cc._core._builder(getattr(groups,row['builder'])(tool))as b:
            if row.get('native_form')==0:b.TlFormType=nx.CAM.DrillThreadMillToolBuilder.ToolFormTypeTypes.Unified
            for field,value in dict(row['angled_fields'],TlNumberBuilder=number,TlAdjRegBuilder=number).items():
                cc._core._value(b,field,value)
            cc._core._commit(b)
        if row['uf_codes']==[2,4]:
            # NX 2412 resets these fields on a SPOT_DRILL builder commit.
            # Preserve the .ms values using UF parameters before independent readback.
            uf.Param.SetDoubleValue(tool.Tag,1002,row['dimensions_mm']['FL'])
            uf.Param.SetDoubleValue(tool.Tag,1005,row['dimensions_mm']['R'])
        tool.SetUserAttribute('XC_TOOL_SOURCE_ID',-1,row['selected_id'],nx.Update.Option.Now)
    elif 'chamfer' not in row:
        result=dict(operations=[dict(kind='probe',auto_tool=row)],created=[])
        tool=cc._create_auto_tools(part,setup,nx,dict(name_prefix=prefix),result)[row['selected_id']]
        number=result['automatic_tool_number_allocation']['assigned'][0]['number']
    else:
        uf=nx.UF.UFSession.GetUFSession()
        groups=setup.CAMGroupCollection
        number=cc._next_tool_number(cc._reserved_tool_numbers(setup,nx,uf))
        tool=groups.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),'mill_planar','CHAMFER_MILL',
                               nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,prefix+'_CH')
        setup.SetTemplateStatus([tool],False,False)
        if list(uf.Cutter.AskTypeAndSubtype(tool.Tag))!=[1,5]:raise ValueError('倒角刀类型不符')
        for q in row['chamfer']['writes']:
            fn=uf.Param.SetIntValue if q.get('kind')=='uf_int' else uf.Param.SetDoubleValue
            fn(tool.Tag,q['parameter'],q['value'])
        with cc._core._builder(groups.CreateMillToolBuilder(tool)) as b:
            cc._core._value(b,'TlNumberBuilder',number)
            cc._core._value(b,'TlAdjRegBuilder',number)
            cc._core._commit(b)
        tool.SetUserAttribute('XC_TOOL_SOURCE_ID',-1,row['selected_id'],nx.Update.Option.Now)
    cc._finish_new_tool_registers(tool,number,nx.UF.UFSession.GetUFSession())
    confirm(part,nx,tool,row,number)
    return tool,number

def confirm(part,nx,tool,row,number):
    import complex_cam as cc
    uf=nx.UF.UFSession.GetUFSession()
    if any(uf.Param.AskIntValue(tool.Tag,q)!=number for q in (1038,1040,1041)):raise ValueError('刀号、长度补偿或半径补偿与分配记录不符')
    if tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)!=row['selected_id']:raise ValueError('刀具来源未持久化')
    oc=part.CAMSetup.CAMGroupCollection
    factory=getattr(oc,row.get('builder') or 'CreateMillToolBuilder')
    with cc._core._builder(factory(tool))as b:
        if b.TlNumberBuilder.Value!=number or b.TlAdjRegBuilder.Value!=number:raise ValueError('刀号、补偿号与分配记录不符')
        for field,value in row.get('angled_fields',{}).items():
            if not abs(getattr(b,field).Value-value)<1.e-6:raise ValueError('刀具参数不符 '+field)
        if row.get('family')=='thread_mill':
            form=row['fields']['2F0']['value']
            if form not in (0,5) or uf.Param.AskIntValue(tool.Tag,1187)!=form or abs(b.TlPitchBuilder.Value-row['fields']['2A8']['value'])>1.e-6:
                raise ValueError('螺纹铣刀牙型或螺距不符')
        if 'point_length' in row and not abs(b.TlPointLengthBuilder.Value-row['point_length'])<1.e-6:
            raise ValueError('点钻刀尖长度回读不符')
    if row.get('uf_codes') and list(uf.Cutter.AskTypeAndSubtype(tool.Tag))!=row['uf_codes']:
        raise ValueError('UF 刀具类型不符')
    if 'chamfer' in row:
        if list(uf.Cutter.AskTypeAndSubtype(tool.Tag))!=[1,5]:raise ValueError('倒角刀类型不符')
        for q in row['chamfer']['writes']:
            fn=uf.Param.AskIntValue if q.get('kind')=='uf_int' else uf.Param.AskDoubleValue
            if not abs(fn(tool.Tag,q['parameter'])-q['value'])<1.e-6:raise ValueError('倒角刀刀具回读不符')
    else:
        fields=row['dimensions_mm']
        for index,key in [(1000,'D'),(1001,'L'),(1002,'FL')]+([(1005,'R')] if row.get('uf_codes') else []):
            expected=row['ball_radius_mm'] if key=='R' and row.get('uf_codes')==[1,4] else fields[key]
            if not abs(uf.Param.AskDoubleValue(tool.Tag,index)-expected)<1.e-6:raise ValueError('刀具回读不符 '+key)
    return True

def angled(rec,codes):
    import math
    f={k:v['value'] for k,v in rec['fields_by_memory_offset'].items()}
    d,length,fl,count=f['1B0'],f['268'],f['2B0'],f['2B8']
    if not (0<d<math.inf and 0<fl<=length<math.inf and type(count)==int and count>0):
        raise ValueError('刀具尺寸或刃数不明确')
    fields=dict(TlDiameterBuilder=d,TlHeightBuilder=length,TlFluteLnBuilder=fl,
                TlShankDiaBuilder=d,TlNumFlutesBuilder=count)
    if f['1B8'] not in (0.,d) or f['1D0'] or f['248']:raise ValueError('存在未验证的刀杆、圆角或锥角')
    if codes==(0,2,4):
        a=f['230']
        if (not 0<a<180 or rec['strings_a'][0]['value']!='SPOTDRILLING_TOOL' or
            not abs(d/2/math.tan(math.radians(a/2))-f['240'])<1.e-6 or f['250']):
            raise ValueError('点钻刀尖与原数据不一致')
        fields['TlPointAngBuilder']=a
        return dict(template='hole_making',subtype='SPOT_DRILL',builder='CreateDrillSpotdrillToolBuilder',
                    angled_fields=fields,uf_codes=[2,4],point_length=f['240'])
    if codes==(0,1,4):
        if f['230'] or f['250'] or fl<d/2:raise ValueError('球刀几何与 UF 类型不符')
        return dict(template='mill_contour',subtype='BALL_MILL',builder='CreateMillToolBuilder',
            angled_fields=fields,uf_codes=[1,4],sourcekind='ball',ball_radius_mm=d/2)
    if not (codes==(0,1,1) and 0<f['250']<90. and fl>=d/2 and f['250'] in (45.,63.44) and not f['230']):
        raise ValueError('非已验证的铣刀尖角')
    fields.update(TlTipAngBuilder=f['250'],TlCor1RadBuilder=0.,TlTaperAngBuilder=0.)
    return dict(template='mill_contour',subtype='MILL',builder='CreateMillToolBuilder',
                angled_fields=fields,uf_codes=[1,1])
