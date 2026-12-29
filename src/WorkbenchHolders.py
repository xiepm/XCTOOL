"""Explicit source-library holder assemblies, shared by existing and new XC tools."""
import copy
import math
import re
import json
import os
import time
from pathlib import Path

import MosmNative as m
import WorkbenchXctool as xc
import xc_tool_assembly as assembly
import xc_tool_presets as presets

from WorkbenchPaths import INSTALLED
SOURCE = INSTALLED/'MosmData/MsAutoCamMassed/SysSource/ToolManagement'
ATTRIBUTE = 'XC_ASSEMBLY_PLAN_SHA256'


def source_id(tool):
    values=[x.StringValue for x in tool.GetUserAttributes()
            if x and x.Title=='XC_TOOL_SOURCE_ID' and x.StringValue]
    m.require(len(values)<=1,'刀具来源标记不唯一：'+tool.Name)
    return values[0] if values else None


LABELS={'flat':'平底刀','ball':'球刀','bull_nose':'圆鼻刀','drill':'钻头','bore':'镗刀','ream':'铰刀',
        'thread_mill':'螺纹铣刀','spot':'点钻','tip':'尖角铣刀','chamfer':'倒角刀','tap':'丝锥','countersink':'沉头刀'}

def cutter_type(row):
    if 'family'in row:return row['family']
    if 'chamfer'in row:return 'chamfer'
    if row.get('uf_codes')==[1,1]:return 'tip'
    if row.get('uf_codes')==[2,4]:return 'spot'
    return row.get('sourcekind') or 'unknown'

def _check_source(source,current):
    # xc.confirm persists the selection with a timestamp, while xc.item and
    # xc.selected_item return the original fields. No other extras are implied.
    if not isinstance(source,dict):
        raise SourceConflict('刀库来源无效，请重新确认装配')
    if 'confirmed_at' in source:
        stamp=source['confirmed_at']
        if type(stamp) not in (int,float) or not 0<stamp<math.inf:
            raise SourceConflict('刀库确认时间无效，请重新确认装配')
        source={k:v for k,v in source.items() if k!='confirmed_at'}
    if source!=current or any(type(source[k]) is not type(v) for k,v in current.items()):
        raise SourceConflict('刀库来源已变化，请在当前安装中重新确认装配')


def confirmed_source(c,state,recorded):
    """Join a plan reference to an explicit current choice. Never upgrade a saved approval."""
    saved=state.get('xc_selection',{}).get('tool_library')
    m.require(isinstance(saved,dict) and 'confirmed_at' in saved and
              isinstance(saved.get('selection_key'),str) and saved['selection_key'],
              '请在刀具管理中重新确认当前刀库')
    current=xc.item(c,'tool_library',saved['selection_key'])
    _check_source(saved,current)
    if isinstance(recorded,dict) and set(recorded)=={'path','sha256'}:
        _check_source(recorded,{k:current[k] for k in ('path','sha256')})
    else:
        _check_source(recorded,current)
    return current


_NO_PLAN=object()


def table(c,state,*,recorded=_NO_PLAN):
    import WorkbenchCsvTools as ct
    saved=state.get('xc_selection',{}).get('tool_library')
    if saved is not None:
        m.require(isinstance(saved,dict) and all(isinstance(saved.get(k),str) and saved[k]
                  for k in ('selection_key','name','sha256','path')),'刀库选择记录不完整，请在刀具管理中重新确认')
    if recorded is _NO_PLAN:
        ref=xc.selected_item(c,state,'tool_library')
        if saved is not None:
            # selected_item has already checked any relocation against the
            # installed manifest. All other fields must still match for browsing.
            _check_source(saved,dict(ref,path=saved['path']))
    else:
        ref=confirmed_source(c,state,recorded)
    return ref,ct.Library(ref)

def holder_tool(ref,row):
    d=dict(row['dimensions_mm'])
    if 'ball_radius_mm' in row:d['R']=row['ball_radius_mm']
    return dict(id=row['selected_id'],name=row['name'],index=row['index'],kind=cutter_type(row),source=ref,dimensions_mm=d)

def dedicated_use(t):
    """Validate the selected record, without picking a different cutter of the same size."""
    if t['kind']!='flat':return ''
    import xc_auto_tools as auto
    d=t['dimensions_mm']
    hint=auto.side_mill_issue(t['name'],d['D'])
    use={'FACE_CUTTER_ONLY':'face','PLUNGE_CUTTER_ONLY':'plunge'}.get(hint)
    if not use or not t.get('source') or not t.get('id'):return ''
    bounds={j+'_'+end+'_mm':d[k] for j,k in [('d','D'),('r','R'),('h','L')] for end in ('min','max')}
    q=auto.select('flat',bounds,d['FL'],source_path=t['source']['path'],flat_use=use,source_id=t['id'])
    v=q['selected']
    if q['ok'] and (v['sha256'],v['index'],v['name'],v['dimensions_mm'])==(
            t['source']['sha256'],t['index'],t['name'],d):
        return use
    return ''


def display(t):
    text=LABELS.get(t['kind'],'待核对')+' · #%d · '%(t['index']+1)+t['name']
    if t['kind']=='tap' and ':override:'in t['id']:text+=' · 已绑定孔参数'
    if t['kind']=='flat':
        from xc_auto_tools import side_mill_issue
        why=side_mill_issue(t['name'],t['dimensions_mm']['D'])
        if why:
            role={'FACE_CUTTER_ONLY':'面刀，按用途选用','PLUNGE_CUTTER_ONLY':'插刀，按用途选用',
                'FLAT_WITH_REAM_LABEL':'铰刀名称与平刀类型冲突','FLAT_WITH_THREAD_LABEL':'螺纹规格与平刀类型冲突',
                'FLAT_WITH_CORNER_LABEL':'圆角标记与平刀类型冲突','FLAT_WITH_DRILL_LABEL':'钻孔类名称，原库标为平刀',
                'FLAT_BD_ROLE_UNVERIFIED':'BD 用途待核对','MILL_LABEL_DIAMETER_CONFLICT':'刀名与直径冲突'}
            note=role[why]
            if why in ('FACE_CUTTER_ONLY','PLUNGE_CUTTER_ONLY') and not dedicated_use(t):
                note='面刀标记，用途待核对' if why=='FACE_CUTTER_ONLY' else '插刀标记，用途待核对'
            text+=' · '+note+'，不自动侧铣'
    if t['kind']=='drill':
        from WorkbenchCsv import check_drill_label
        from xc_hole_tools import spot_designation
        if spot_designation(t['name']):text+=' · 点孔专用，不自动深钻'
        mark=re.fullmatch(r'Z(\d+(?:\.\d+)?)合金钻',t['name'],re.I)
        if mark and abs(float(mark[1])-t['dimensions_mm']['D'])>.0001:
            text+=' · 名称与库内直径 Ø%g 不同，实物待核对'%t['dimensions_mm']['D']
        try:check_drill_label(t)
        except ValueError:text+=' · 刀名与直径不符，停用自动选刀'
    return text

def catalog_rows(c,state):
    """Every original record remains visible, including duplicate labels, conditional taps and conflicts."""
    ref,lib=table(c,state)
    counts={};result=[]
    requests={}
    for b in (state.get('xc_threads') or {}).get('bindings',[]):
        if b['source']['sha256']==ref['sha256']:
            requests.setdefault(b['request']['tap']['source_id'],{})[b['effective_tool_id']]=b
    for rec in lib.data['records']:
        idx=rec['index'];raw='%s:%d:%d'%(ref['sha256'],idx,rec['offset'])
        note=''
        try:
            t=lib._read(rec,browse=True)
            kind=cutter_type(t)
            spec=holder_tool(ref,t)
            counts[kind]=counts.get(kind,0)+1
            if kind=='tap':
                if raw in requests:
                    for ident,b in requests[raw].items():
                        import xc_tap_route as tap
                        q=b['request']['tap']
                        resolved=tap.select(q,dict(segments=[dict(diameter=q['nominal_diameter_mm'])]),
                            b['depth_mm'],source_path=ref['path'])['selected']
                        m.require(resolved['selected_id']==ident,'丝锥参数已变化')
                        result.append((holder_tool(ref,resolved),''))
                    continue
                note='先在螺纹孔中指定公称直径、螺距和旋向'
            elif 'SOURCE_CHAMFER_CROSSES_TOOL_CENTERLINE' in t['reasons']:
                note='原库 45° 倒角长度大于刀具半径，越过中心线'
            elif t['reasons']:
                note='原库刀型与圆角半径冲突' if 'RADIUS_SHAPE_MISMATCH' in t['reasons'] else ' / '.join(t['reasons'])
            elif kind=='unknown':note='刀型未确认'
            result.append((spec,note))
        except (KeyError,ValueError,TypeError,IndexError) as ex:
            f=rec['fields_by_memory_offset']
            spec=dict(id=raw,name=rec['name']['value'],index=idx,kind='unknown',source=ref,
                dimensions_mm={n:f[k]['value']for n,k in [('D','1B0'),('R','1D0'),('L','268'),('FL','2B0')]})
            result.append((spec,'未通过解析 '+str(ex)[:70]))
    m.require(xc.selected_item(c,state,'tool_library')==ref,'刀库在浏览时已变化，请重新确认')
    return result

def tools(c,state):
    return [t for t,reason in catalog_rows(c,state) if not reason]

def builder_for(tool,setup,bound):
    import WorkbenchCsvTools as ct
    spec=bound['tool']
    m.require(source_id(tool)==spec['id'],'刀具标识已变化')
    src=ct.Library(spec['source'])
    row=src.read_source(spec['id'].split(':override:')[0])
    m.require(cutter_type(row)==spec['kind'] and row['name']==spec['name'] and row['index']==spec['index'],
        '原刀具类型或索引已变化')
    if spec['kind']=='tap':
        import xc_thread_persistence as persistence,xc_tap_route as tap
        persisted=persistence.read(tool,persistence.TOOL_INTENT)
        m.require(persisted and persisted['selected_id']==spec['id'],'丝锥缺少有效螺纹参数')
        intent=persisted['thread_intent']
        depth=persisted['required_flute_mm']-intent['lead_length_mm']
        row=tap.select(intent,dict(segments=[dict(diameter=intent['nominal_diameter_mm'])]),depth,source_path=spec['source']['path'])['selected']
    m.require(not row['reasons'] and holder_tool(spec['source'],row)==spec,'刀具尺寸或身份已变化')
    return getattr(setup.CAMGroupCollection,row.get('builder') or 'CreateMillToolBuilder')(tool)


def selected_tool(c,state,ident):
    found=[x for x in tools(c,state) if x['id']==ident]
    m.require(len(found)==1,'刀具选择已失效，请重新选择当前刀库中的刀具')
    return found[0]


def catalog():
    return assembly.load_catalog(SOURCE)


def combinations():
    lib=catalog()['libraries']
    grippers=[x for x in lib['gripper']['records'] if x['supported']]
    extensions=[x for x in lib['extension']['records'] if x['supported']]
    rows=[]
    for gripper in grippers:
        for extension in [None]+extensions:
            rows.append(dict(label=gripper['name']+(' + 延长杆 '+extension['name'] if extension else ''),
                             selection=dict(gripper_id=gripper['id'],extension_id=extension['id'] if extension else None)))
    return rows


def identity(part):
    return [os.getpid(),int(part.Tag),str(part.FullPath)]


def start(c,state,part,ident):
    tool=selected_tool(c,state,ident)
    state['holder_draft']=dict(identity=identity(part),tool=tool)
    return combinations()


def draft(c,state,part):
    value=state.get('holder_draft')
    m.require(value and value['identity']==identity(part),'部件已变化，请重新选择刀具与刀柄')
    m.require(selected_tool(c,state,value['tool']['id'])==value['tool'],'刀具库已变化，请重新选择')
    return value


def can_prefer(t):
    if t.get('kind')!='drill':return False
    import xc_hole_tools as locks
    if locks.spot_designation(t['name']):return False
    try:locks.check_drill_label(t['name'],t['dimensions_mm']['D'])
    except ValueError:return False
    return True


def mill_modes(t):
    kind=t.get('kind')
    if kind=='flat':
        from xc_auto_tools import side_mill_issue
        if side_mill_issue(t['name'],t['dimensions_mm']['D']):return {}
        return {'1':'finish','2':'rough'}
    if kind=='ball':return {'1':'finish'}
    if kind=='bull_nose':return {'2':'rough'}
    return {}


def priority_modes(t):
    exact=mill_modes(t)
    return {**exact,**{'1'+k:mode+'_diameter' for k,mode in exact.items()}}


def priority_label(bound):
    source=(bound.get('tool') or {}).get('source')
    if not isinstance(source,dict) or not source.get('selection_key'):
        return '原刀库待重新确认'
    if bound.get('prefer_for_drilling'):return '独立通孔同径优先'
    mode=bound.get('prefer_matching_mill')
    if not mode:return '已绑定装配'
    scope='同径' if mode.endswith('_diameter') else '同规格'
    return '独立'+scope+('粗加工' if mode.startswith('rough') else '精加工')+'优先'


def matching_mill(a,t,diameter_only=False):
    return a['source']['sha256']==t['source']['sha256'] and a['kind']==t['kind'] and (a['dimensions_mm']['D']==t['dimensions_mm']['D'] if diameter_only else a['dimensions_mm']==t['dimensions_mm'])


def _editable_binding(c,state,tool,selection):
    """Offer old values only for the same verified cutter and holder combination."""
    previous=state.get('xc_tool_assemblies',{}).get(tool['id'])
    if previous is None:return {}
    try:
        validate_binding(previous,ident=tool['id'])
        _check_source(previous['tool']['source'],tool['source'])
    except (KeyError,TypeError,AttributeError,OSError,ValueError):
        # The old approval stays blocked. Only start a blank form after a
        # fresh read of the explicitly selected library. Never edit the task here.
        confirmed_source(c,state,tool['source'])
        return None
    if (dict(previous['tool'],source=tool['source'])!=tool or
            any(previous['request'].get(k)!=v for k,v in selection.items())):return None
    return previous


def fields(c,state,part,selected):
    value=draft(c,state,part)
    selection=json.loads(selected)
    found=[x for x in combinations() if x['selection']==selection]
    m.require(len(found)==1,'夹持器或延长杆已变化，请重新选择')
    bound=_editable_binding(c,state,value['tool'],selection)
    value['selection']=selection
    value['label']=display(value['tool'])+' / '+found[0]['label']
    old=(bound or {}).get('request',{})
    # Keep NX's existing shank. ProfileStartPosition did not persist in the live
    # NX 2412 test; exposing that field would promise a geometry we cannot verify.
    edit=[('刀具/夹持器',value['label']),
            ('伸出量记录 mm',str(old.get('stickout_mm',''))),
            ('NX刀柄偏置 mm',str(old.get('holder_offset_mm','' if bound is None else 0.))),
            ('延长杆长 mm',str(old.get('extension_length_mm') or '')),
            ('装配尺寸依据','')]
    if can_prefer(value['tool']):
        edit.append(('独立通孔同径优先 1是0否','1' if (bound or {}).get('prefer_for_drilling') else '0'))
    modes=priority_modes(value['tool'])
    if modes:
        current=(bound or {}).get('prefer_matching_mill')
        key=next((k for k,v in modes.items() if v==current),'0')
        labels=('1精' if '1' in modes else '')+('2粗' if '2' in modes else '')
        scoped=('11精' if '1' in modes else '')+('12粗' if '2' in modes else '')
        edit.append(('0关 同规格'+labels+' 同径'+scoped,key))
    return edit



def prepare(c,state,part,values):
    value=draft(c,state,part)
    allowed=can_prefer(value['tool'])
    modes=priority_modes(value['tool'])
    m.require(len(values)==(6 if allowed or modes else 5) and values[0]==value.get('label'),'装配字段不完整或对象已变化，请重新打开')
    if modes:m.require(values[5].strip() in ('0',*modes),'请按提示选择优先范围和适用工序')
    if allowed:m.require(values[5].strip() in ('0','1'),'同径优先请填 1 或 0')
    m.require(values[4].strip(),'请填写装配尺寸依据；软件测试请明确标为虚拟装配')
    m.require(values[1].strip() and values[2].strip(),'请按本次装配依据填写伸出量和刀柄偏置')
    numeric=lambda text:float(text.strip())
    request=dict(directory=str(SOURCE),stickout_mm=numeric(values[1]),holder_offset_mm=numeric(values[2]),
                 extension_length_mm=numeric(values[3]) if values[3].strip() else None,**value['selection'])
    plan=assembly.prepare_assembly(tool_dimensions_mm=value['tool']['dimensions_mm'],**request)
    bound=dict(schema='xcwb.holder_binding/1.0',tool=copy.deepcopy(value['tool']),request=request,plan=plan,
                reference=values[4].strip(),confirmed_at=time.time())
    if allowed and values[5].strip()=='1':
        t=bound['tool']
        for other in state.get('xc_tool_assemblies',{}).values():
            if not other.get('prefer_for_drilling'):continue
            a=other['tool']
            if (a['id']!=t['id'] and a['source']['sha256']==t['source']['sha256']
                    and abs(a['dimensions_mm']['D']-t['dimensions_mm']['D'])<=1.e-6):
                raise ValueError('请先把同径钻头 #%d %s 的优先设置改为 0'%(a['index']+1,a['name']))
        bound['prefer_for_drilling']=True
    if modes and values[5].strip()!='0':
        t=bound['tool']
        mode=modes[values[5].strip()]
        for other in state.get('xc_tool_assemblies',{}).values():
            old=other.get('prefer_matching_mill','')
            if old.removesuffix('_diameter')!=mode.removesuffix('_diameter'):continue
            a=other['tool']
            if a['id']!=t['id'] and matching_mill(a,t,old.endswith('_diameter') or mode.endswith('_diameter')):
                raise ValueError('请先把相同用途和规格的铣刀 #%d %s 的优先设置改为 0'%(a['index']+1,a['name']))
        bound['prefer_matching_mill']=mode
    return bound


class SourceConflict(ValueError):
    """A previously selected library does not match its current record."""


def validate_binding(bound,*,ident=None):
    """Recheck a selected approval against this installation before reading any saved path."""
    import WorkbenchCsvTools as ct
    import xc_part_process_config as cfg
    m.require(bound.get('schema')=='xcwb.holder_binding/1.0' and
              isinstance(bound.get('reference'),str) and bound['reference'].strip(),
              '刀柄装配缺少确认依据，请重新确认')
    t=bound['tool']
    m.require(t.get('id') and (ident is None or t['id']==ident),'装配审批与当前刀具标识不符，请重新确认')
    m.require(bound['request'].get('directory')==str(SOURCE),'夹持器目录已变化，请在当前安装中重新确认装配')
    source=t.get('source')
    m.require(isinstance(source,dict),'刀具来源缺少选择记录，请重新确认装配')
    key=source.get('selection_key')
    m.require(isinstance(key,str) and key,'刀具来源缺少选择记录，请重新确认装配')
    current=xc.item(cfg,'tool_library',key)
    _check_source(source,current)
    raw,override,suffix=t['id'].partition(':override:')
    record=ct.Library(current).read_source(raw)
    if override:
        # The effective tap dimensions come from the thread intent. builder_for
        # independently resolves that intent on the actual native tool.
        m.require(t['kind']==cutter_type(record)=='tap' and re.fullmatch('[0-9a-f]{64}',suffix)
                  and (t['index'],t['name'])==(record['index'],record['name']),'丝锥装配与原库记录不符')
    else:
        m.require(not record['reasons'] and t==holder_tool(source,record),'装配刀具与原库记录不符，请重新确认')
    if 'prefer_matching_mill'in bound:
        m.require(bound['prefer_matching_mill'] in priority_modes(t).values(),'请核对铣刀类型和优先工序')
    if 'prefer_for_drilling'in bound:
        m.require(bound['prefer_for_drilling'] is True and can_prefer(t),'同径优先只适用于已核对的普通钻头')
    plan=assembly.prepare_assembly(tool_dimensions_mm=t['dimensions_mm'],**bound['request'])
    m.require(plan==bound['plan'],'夹持器来源或装配请求已变化，请重新确认')
    return plan


def native_tools(setup,ops,nx):
    if not setup:return []
    used={int(o.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag) for o in ops}
    return [t for t in setup.CAMGroupCollection if isinstance(t,nx.CAM.Tool) and int(t.Tag) in used]


def check(setup,ops,nx,*,fixture_checks=None,profiles=None):
    import WorkbenchGouge
    from WorkbenchInterference import envelope_status, transitions
    from WorkbenchVerification import verdict
    rows=[]
    missing_profile=False
    for op in ops:
        profile=None
        if profiles is not None:
            profile=profiles[int(op.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag)]
            if profile.get('shank_extent_complete') is not True:
                missing_profile=True
        row=WorkbenchGouge.review_operation(setup,op,nx,fixture_checks=fixture_checks,profile=profile)
        m.require(row.get('status')!='SKIPPED_INVALID_PATH','刀柄检查要求有效刀路：'+op.Name)
        rows.append(row)
    status=verdict(rows,require_holder=True)
    finding=envelope_status(rows)
    if status=='CHECKED_NO_GOUGES':
        if finding in ('ENVELOPE_INTERFERENCE','INSUFFICIENT_CLEARANCE'):status='ISSUES'
        elif missing_profile or ((fixture_checks is not None or profiles is None) and finding!='CLEAR'):
            status='REVIEW_REQUIRED'
    return dict(status=status,operations=rows,fixture_envelope_status=finding,fixture_transitions=transitions(rows),
                scope='selected source holders against configured NX part/check geometry',
                fixture_verified=False,machine_verified=False,physical_assembly_verified=False)


def apply(c,state,part,nx,session,live,values):
    from xc_assembly_binding import profile_readback
    m.require(part.PartUnits==nx.BasePart.Units.Millimeters,'刀柄装配当前要求毫米工程')
    bound=prepare(c,state,part,values)
    setup=live.get_setup(session,part)
    entries=live.program(session,part,nx.CAM)[1] if setup else []
    ops=[e[-1] for e in entries]
    matches=[t for t in native_tools(setup,ops,nx) if source_id(t)==bound['tool']['id']]
    affected=[o for o in ops if int(o.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag) in {int(t.Tag) for t in matches}]
    evidence=[]
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCtool explicit holder assembly')
    try:
        for tool in matches:
            b=builder_for(tool,setup,bound)
            try:
                assembly.apply_native(b,bound['plan'],part_units='mm',replace=True,tolerance=.0001)
                b.Commit()
            finally:b.Destroy()
            b=builder_for(tool,setup,bound)
            try:record=profile_readback(b,bound['plan'])
            finally:b.Destroy()
            record.update(native_verified=True,committed=True)
            tool.SetUserAttribute(ATTRIBUTE,-1,bound['plan']['plan_sha256'],nx.Update.Option.Now)
            evidence.append(dict(tag=int(tool.Tag),name=tool.Name,readback=record))
        from WorkbenchCurrent import require_parametric
        require_parametric(affected,nx)
        if affected:setup.GenerateToolPath(affected)
        checked=check(setup,affected,nx,profiles={t['tag']:t['readback'] for t in evidence})
    except Exception:
        session.UndoToMark(mark,None)
        raise
    state.setdefault('xc_tool_assemblies',{})[bound['tool']['id']]=bound
    for key in ('post_binding','material_binding','native_verification','number_plan','holder_post_check'):state.pop(key,None)
    state.pop('holder_draft',None)
    result=dict(source_id=bound['tool']['id'],plan_sha256=bound['plan']['plan_sha256'],
                tools=evidence,check=checked,production_release=False)
    state.setdefault('events',[]).append(dict(action_id='holder.apply',actual_provider='XCTOOL',result=result,time=time.time()))
    return result


def requests_for_plan(bindings,plan):
    prefer={}
    for operation in plan.get('operations',[]):
        if (operation.get('cycle_policy')!='independent drill on freshly recognized single through cylinder'
                or operation.get('kind')!='hole_drilling' or operation.get('thread_chain')):continue
        tool=operation['auto_tool']
        if tool['family']!='drill':continue
        diameter=operation['hole']['diameter']
        same=[]
        for k,bound in bindings.items():
            if not bound.get('prefer_for_drilling'):continue
            t=bound['tool']
            if t['source']['sha256']!=tool['sha256'] or abs(t['dimensions_mm']['D']-diameter)>1.e-6:continue
            m.require(t['id']==k and can_prefer(t),'指定钻头与装配的来源不符')
            same.append(k)
        m.require(len(same)<2,'同径钻头优先设置重复，请先核对装配')
        if same:prefer[tool['selected_id']]=same[0]
    # Keep the original assembly if another operation (including a source row)
    # still selects the old id. Resolve each operation independently.
    mills={}
    selected=set()
    for op in plan.get('operations',[]):
        tool=op.get('auto_tool')
        if not tool:continue
        key=tool['selected_id']
        kind=op.get('kind')
        if kind not in ('rough','steep_finish','floor_finish','shallow_finish') or op.get('automatic_strategy'):
            selected.add(prefer.get(key,key))
            continue
        mode='rough' if kind=='rough' else 'finish'
        same=[]
        for k,b in bindings.items():
            mark=b.get('prefer_matching_mill')
            if mark not in (mode,mode+'_diameter'):continue
            t=b['tool']
            if t['source']['sha256']!=tool.get('sha256') or t['kind']!=tool.get('sourcekind'):continue
            if t['dimensions_mm']['D']!=tool['dimensions_mm']['D']:continue
            if mark==mode and t['dimensions_mm']!=tool['dimensions_mm']:continue
            m.require(k==t['id'] and mark in priority_modes(t).values(),'优先铣刀记录与装配不符')
            m.require(any(d.get('selected_id')==key and d.get('operation_kind')==kind and
                k in d.get('eligible_ids',[]) for d in plan.get('automatic_tool_decisions',[])),'优先铣刀未通过本次工序的选刀条件')
            same.append(k)
        m.require(len(same)<2,'同规格铣刀优先设置重复，请先核对装配')
        if same:
            key=same[0]
            mills[key]=bindings[key]['prefer_matching_mill']
        selected.add(key)
    result={}
    for ident in selected & set(bindings):
        bound=bindings[ident];validate_binding(bound,ident=ident)
        result[ident]=copy.deepcopy(bound['request'])
        if ident in mills:result[ident]['prefer_matching_mill']=mills[ident]
        if ident in prefer.values():result[ident]['prefer_for_drilling']=True
    return result


def _active_approval(tool,bindings):
    """An explicit native assembly marker remains an obligation even if its UID was lost."""
    attrs=[a for a in tool.GetUserAttributes() if a]
    markers=[a.StringValue for a in attrs if a.Title==ATTRIBUTE]
    ids=[a.StringValue for a in attrs if a.Title=='XC_TOOL_SOURCE_ID']
    present=[v for v in ids if v]
    m.require(len(present)<=1,'刀具来源标记不唯一：'+tool.Name)
    if not markers and (not present or present[0] not in bindings):return None
    m.require(len(ids)==1 and ids[0] and ids[0] in bindings,
              '刀柄装配标记缺少唯一有效的刀具来源或审批，请重新确认：'+tool.Name)
    bound=bindings[ids[0]]
    if markers:
        m.require(len(markers)==1 and markers[0] and markers[0]==bound['plan'].get('plan_sha256'),
                  '刀柄装配标记与审批不符，请重新确认：'+tool.Name)
    return bound,validate_binding(bound,ident=ids[0])


def requires_review(state,setup,ops,nx):
    # A native assembly stamp outlives the sidecar after moving the part.
    return bool(state.get('xc_tool_assemblies')) or any(
        attr and attr.Title==ATTRIBUTE for tool in native_tools(setup,ops,nx)
        for attr in tool.GetUserAttributes())


def verify_bound(state,part,setup,ops,nx,*,fixture_checks=None):
    from xc_assembly_binding import profile_readback
    ops=list(ops)
    m.require(part.PartUnits==nx.BasePart.Units.Millimeters,'刀柄装配复核要求毫米工程')
    bindings=state.get('xc_tool_assemblies',{})
    held={};records=[]
    for tool in native_tools(setup,ops,nx):
        approval=_active_approval(tool,bindings)
        if approval is None:continue
        bound,plan=approval
        b=builder_for(tool,setup,bound)
        try:record=profile_readback(b,plan)
        finally:b.Destroy()
        held[int(tool.Tag)]=record
        records.append(dict(name=tool.Name,readback=record))
    selected=[o for o in ops if int(o.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag) in held]
    result=check(setup,selected,nx,fixture_checks=fixture_checks,profiles=held)
    result.update(tools=records,applicable=bool(selected),production_release=False)
    return result
