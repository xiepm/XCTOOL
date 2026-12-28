"""Explicit per-face thread intent bound to the native PRT and confirmed V9."""
import copy
import json
import os
import time
from pathlib import Path
import MosmNative as m
import xc_thread_persistence as store

SCHEMA='xcwb.thread_bindings/1.0'

def load(part):
    data=store.read(part,store.PART_BINDINGS)
    if data is None:return dict(schema=SCHEMA,bindings=[])
    m.require(type(data) is dict and set(data)=={'schema','bindings'} and data['schema']==SCHEMA and type(data['bindings']) is list,
              '工程螺纹绑定格式不完整')
    m.require(len(data['bindings'])<=128,'螺纹绑定超过当前工程存储数量限制')
    ids=[x['face_id'] for x in data['bindings']]
    m.require(len(ids)==len(set(ids)),'工程内有重复螺纹绑定')
    return data

def signature(face):
    import NXOpen.UF
    uf=NXOpen.UF.UFSession.GetUFSession()
    data=uf.Modeling.AskFaceData(face.Tag)
    def normalize(x):
        return [normalize(v) for v in x] if isinstance(x,(tuple,list)) else round(float(x),7)
    return normalize(data)

def find_face(part,ident):
    hits=[f for b in part.Bodies for f in b.GetFaces() if store.face_id(f)==ident]
    m.require(len(hits)==1,'螺纹孔身份丢失或重复，请重新选择孔面：'+str(ident))
    return hits[0]

def source(c,state):
    import WorkbenchXctool as xc
    m.require('tool_library' in state.get('xc_selection',{}),'请先确认 XCTOOL 使用的刀库')
    return xc.selected_item(c,state,'tool_library')

def tools(c,state):
    import xc_hole_tools
    ref=source(c,state)
    return [t for t in xc_hole_tools.catalog(ref['path'])['tools'] if t['family']=='tap']

def display_tool(t):
    d=t['dimensions_mm'];p=t.get('fields',{}).get('2A8',{}).get('value')
    pitch='原库 P%g'%p if p else '螺距待填'
    return '#%d · %s · 原库直径 %g / L%g / FL%g · %s'%(t['index']+1,t['name'],d['D'],d['L'],d['FL'],pitch)

def check_model(part,face,diameter,row=None):
    """Explicit tap route uses nominal geometry. Never treat a symbolic pilot as nominal."""
    import xc_nx_features as features
    from WorkbenchTapFit import nominal,close
    m.require(not store.present(face,'XC_HOLE_FINISH'),'孔面已标注精孔或仅准备底孔，不能同时指定攻丝')
    if not any(f.FeatureType=='SYMBOLIC_THREAD' and not f.Suppressed for f in part.Features):
        m.require(not store.present(face,'XCWB_THREAD'),'孔面有原表螺纹属性，缺少 NX 标注，请核对原表工艺')
        return None
    symbols=features.symbolic_threads(part,face.GetBody())
    m.require(not any(t.get('error')for t in symbols),'无法核对当前实体的 NX 螺纹标注')
    hits=[t for t in symbols if t['face_tag']==int(face.Tag)]
    m.require(len(hits)<=1,'同一圆柱面有多个螺纹标注')
    if not hits:
        m.require(not store.present(face,'XCWB_THREAD'),'螺纹属性与 NX 标注未对应')
        return None
    t=hits[0];major=nominal(t)
    m.require(close(major,diameter),'所选孔面为 Ø%g，NX 标注为 M%g×%g。逐孔攻丝要求公称直径孔面，请在自动编程核对底孔原表'%(
        diameter,major,t['pitch_mm']))
    m.require(not store.present(face,'XCWB_THREAD'),'当前孔有原表螺纹属性，请在自动编程核对')
    if row is not None:
        tap=row['tap']
        m.require(close(major,tap['nominal_diameter_mm']) and close(t['minor_mm'],tap['minor_diameter_mm'])
            and close(t['pilot_mm'],row['pilot']['diameter_mm']) and close(t['pitch_mm'],tap['pitch_mm'])
            and tap['hand']==t['hand'],'逐孔设置与 NX 螺纹标注不符')
        depth=row['blind']['thread_length_mm'] if 'blind'in row else signature(face)[3][5]-signature(face)[3][2]
        m.require(close(t['thread_depth_mm'],depth),'有效牙深与 NX 标注不符')
    return t

def resolved(part,nx,library):
    data=load(part);rows=[]
    for binding in data['bindings']:
        m.require(binding['source']['sha256']==library['sha256'],'螺纹孔绑定的刀库已变化，请重新确认：'+binding['tool_name'])
        face=find_face(part,binding['face_id'])
        m.require(signature(face)==binding['signature'],'螺纹孔几何已变化，请重新选择并确认：'+binding['tool_name'])
        row=copy.deepcopy(binding['request']);row['face_tag']=int(face.Tag)
        if part is not None:check_model(part,face,2*signature(face)[4],row)
        import xc_tap_route
        chosen=xc_tap_route.select(row['tap'],dict(segments=[dict(diameter=row['tap']['nominal_diameter_mm'])]),
                                   binding['depth_mm'],source_path=library['path'])['selected']
        m.require(chosen['selected_id']==binding['effective_tool_id'],'丝锥补充参数或原刀库记录已变化')
        rows.append(row)
    return rows

def geometry(part,nx):
    import api_entry
    import WorkbenchAutoCam as auto
    core=api_entry._local_module('complex_cam')
    setup=auto.setup_values(part,nx)
    binding=setup.get('setup_binding')
    # IPW display blanks the selected solid. Inspect that exact validated target
    # temporarily; preserve visibility and retain the analyzer's extra-body gate.
    target=next((b for b in part.Bodies if binding and int(b.Tag)==binding['body']['tag']),None)
    was_blanked=bool(target and target.IsBlanked)
    try:
        if was_blanked:target.Unblank()
        analysis=core.analyze(part,setup_binding=binding)
    finally:
        if was_blanked:target.Blank()
    m.require(analysis['ok'],'当前实体无法确认孔几何：'+str(analysis.get('errors')))
    a=analysis['analysis'];body=next(b for b in part.Bodies if int(b.Tag)==a['body_tag'])
    core._automatic.native_features.enrich(body,a)
    return core,core._automatic.features.recognize_extended(a),setup

def hole_for_face(part,nx,face):
    core,graph,setup=geometry(part,nx)
    hits=[f for f in graph['features'] if f['id'].startswith('H_') and int(face.Tag) in f['hole']['face_tags']]
    m.require(len(hits)==1,'所选面不是当前目标实体中可确认的完整孔')
    h=hits[0]['hole']
    m.require(h['termination'] in ('through','blind') and len(h['segments'])==1,'逐孔攻丝需要完整单圆柱孔')
    if h['termination']=='blind':m.require(len(h.get('bottom_face_tags',[]))==1,'盲螺纹需要一个已确认平底面；复杂孔底暂不支持')
    return h,setup

def start(c,state,part,nx,face):
    state.pop('thread_draft',None)
    h,setup=hole_for_face(part,nx,face)
    check_model(part,face,h['segments'][0]['diameter'])
    state['thread_draft']=dict(session=[os.getpid(),int(part.Tag),part.FullPath],face_tag=int(face.Tag),
        signature=signature(face),hole=h,source=source(c,state),setup=setup)
    return tools(c,state)

def pick(c,state,part,nx):
    ui=nx.UI.GetUI()
    ui.SelectionManager.ClearGlobalSelectionList()
    response,face,_=ui.SelectionManager.SelectTaggedObject(
        '选择需要攻丝的圆柱孔面','XCTOOL 螺纹孔',nx.Selection.SelectionScope.WorkPart,False,
        [nx.Selection.SelectionType.Faces])
    if face is None:return None
    m.require(isinstance(face,nx.Face),'请选择孔的圆柱面')
    return start(c,state,part,nx,face)

def draft(c,state,part,nx):
    value=state.get('thread_draft')
    m.require(value and value['session']==[os.getpid(),int(part.Tag),part.FullPath],'工程已变化，请重新选择螺纹孔')
    faces=[f for b in part.Bodies for f in b.GetFaces() if int(f.Tag)==value['face_tag']]
    m.require(len(faces)==1 and signature(faces[0])==value['signature'],'孔面已变化，请重新选择')
    m.require(source(c,state)==value['source'],'刀库已变化，请重新选择丝锥')
    return value,faces[0]

def fields(c,state,part,nx,selected):
    value,face=draft(c,state,part,nx)
    found=[t for t in tools(c,state) if t['id']==selected]
    m.require(len(found)==1,'请选择当前刀库中的一条丝锥记录')
    value['tool']=found[0]
    major=value['hole']['segments'][0]['diameter']
    old=next((b['request'] for b in load(part)['bindings'] if b['face_id']==store.face_id(face)),{})
    if old.get('tap',{}).get('source_id')!=selected:old={}
    tap=old.get('tap',{});pilot=old.get('pilot',{})
    label=display_tool(found[0])
    value['label']=label
    pitch=found[0].get('fields',{}).get('2A8',{}).get('value')
    symbol=check_model(part,face,major)or{}
    fields=[('丝锥原记录',label),('公称直径 mm',str(major)),('螺纹底径 mm',str(tap.get('minor_diameter_mm',symbol.get('minor_mm','')))),
        ('螺距 mm',str(tap.get('pitch_mm',symbol.get('pitch_mm',pitch or '')))),('旋向（right）',tap.get('hand','right')),
        ('丝锥导入长 mm',str(tap.get('lead_length_mm',''))),('丝锥夹角 °',str(tap.get('included_angle_degrees',''))),
        ('底孔钻头直径 mm',str(pilot.get('diameter_mm',symbol.get('pilot_mm','')))),('钻孔转速 rpm',str(pilot.get('spindle_rpm',''))),
        ('钻孔进给 mm/min',str(pilot.get('feed_mm_min',''))),('最大啄深 mm',str(pilot.get('peck_mm',''))),
        ('攻丝转速 rpm',str(old.get('tap_spindle_rpm',''))),('尺寸与参数依据',tap.get('reference',''))]
    if value['hole']['termination']=='blind':
        blind=old.get('blind',{})
        fields.extend([('有效牙深 mm',str(blind.get('thread_length_mm',symbol.get('thread_depth_mm','')))),
                       ('底孔全径深 mm',str(blind.get('pilot_depth_mm',''))),
                       ('最小底隙 mm',str(blind.get('bottom_clearance_mm','')))])
    return fields

def prepare(c,state,part,nx,values):
    value,face=draft(c,state,part,nx)
    is_blind=value['hole']['termination']=='blind'
    m.require(len(values)==(16 if is_blind else 13) and values[0]==value.get('label'),'螺纹字段不完整或对象已变化')
    numeric=lambda i:float(values[i].strip())
    tap=dict(source_id=value['tool']['id'],nominal_diameter_mm=numeric(1),minor_diameter_mm=numeric(2),
        pitch_mm=numeric(3),hand=values[4].strip(),lead_length_mm=numeric(5),included_angle_degrees=numeric(6),reference=values[12].strip())
    row=dict(face_tag=int(face.Tag),method='tap',tap=tap,
        pilot=dict(diameter_mm=numeric(7),spindle_rpm=numeric(8),feed_mm_min=numeric(9),peck_mm=numeric(10)),
        tap_spindle_rpm=numeric(11))
    if is_blind:row['blind']=dict(thread_length_mm=numeric(13),pilot_depth_mm=numeric(14),bottom_clearance_mm=numeric(15))
    check_model(part,face,value['hole']['segments'][0]['diameter'],row)
    core,graph,setup=geometry(part,nx)
    m.require(setup==value['setup'],'加工设置已变化，请重新选择孔并确认')
    cfg=core._config(dict(automatic=True,hole_intents=[row],automatic_hole_method='mixed'))
    bound=core._hole_intents.bind([row],graph)
    reach=value['hole']['depth']
    source_ref=value['source']
    cfg['automatic_sources']={'tool_library':{'path':source_ref['path'],'sha256':source_ref['sha256']}}
    # Source selection + exact pilot reach are checked without generating CAM.
    feature=next(f for f in graph['features'] if f['id'] in bound)
    try:
        plan=core._hole_intents.plan(feature,row,cfg,1,reach)
    except ValueError as e:
        if str(e)=='No exact pilot drill in the confirmed library':
            raise ValueError('未找到直径 Ø%g 且刃长足够的同库底孔钻，请核对已确认刀库和底孔尺寸'%(
                row['pilot']['diameter_mm']))from e
        raise
    selected=plan['operations'][1]['auto_tool']
    row.pop('face_tag')
    return face,dict(face_id=None,signature=signature(face),depth_mm=reach,
        source=dict(path=source_ref['path'],sha256=source_ref['sha256']),tool_name=selected['name'],
        effective_tool_id=selected['selected_id'],request=row,confirmed_at=time.time())

def invalidate(state):
    for key in ('post_binding','material_binding','native_verification','number_plan','thread_post_check'):state.pop(key,None)
    state.pop('thread_draft',None)

def apply(c,state,part,nx,session,values):
    face,binding=prepare(c,state,part,nx,values)
    data=load(part);mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCtool confirm thread hole')
    try:
        binding['face_id']=store.face_id(face,nx)
        data['bindings']=[b for b in data['bindings'] if b['face_id']!=binding['face_id']]+[binding]
        store.write(part,store.PART_BINDINGS,data,nx)
        resolved(part,nx,binding['source'])
    except Exception:
        session.UndoToMark(mark,None);raise
    invalidate(state);state['xc_threads']=copy.deepcopy(data)
    state.setdefault('events',[]).append(dict(action_id='thread.apply',actual_provider='XCTOOL',face_id=binding['face_id'],time=time.time()))
    return binding

def remove(state,part,nx,session,ident):
    data=load(part);old=len(data['bindings'])
    data['bindings']=[b for b in data['bindings'] if b['face_id']!=ident]
    m.require(len(data['bindings'])==old-1,'请选择一个已确认的螺纹孔')
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCtool remove thread intent')
    try:store.write(part,store.PART_BINDINGS,data,nx)
    except Exception:session.UndoToMark(mark,None);raise
    invalidate(state);state['xc_threads']=data

def _chain_label_matches(key,stage,name):
    """Allow the publisher's numbered native role or the older key-based title."""
    import re
    import WorkbenchProcess as process
    subtype={'pilot':'DRILLING','tap':'TAPPING'}.get(stage)
    if not subtype:return False
    entries=[{'subtype':subtype}]
    if re.search('_'+stage.upper()+r'_\d+$',key):entries.append({})
    for entry in entries:
        title=process.titles([key],{key:entry},{})[key]
        if name==title:return True
        en,_,zh=title.partition('（')
        match=re.fullmatch(r'([A-Z]+)_([0-9]{2,})（'+re.escape(zh),name)
        if not match:continue
        seq=match[2]
        budget=31-len(('_'+seq+'（'+zh).encode('utf8'))
        if budget>0 and int(seq)>0 and '%02d'%int(seq)==seq and match[1]==en[:budget]:return True
    return False


def verify_program(part,ops,nx,library):
    from collections import Counter
    import WorkbenchProcess as process
    resolved(part,nx,library)
    bindings=load(part)['bindings']
    expected={b['face_id']:store.request_digest(b['request']) for b in bindings}
    ops=tuple(ops)
    ids=[process.attr(op,process.ID) for op in ops]
    count=Counter(raw or op.Name for raw,op in zip(ids,ops))
    names=Counter(op.Name.strip().upper() for op in ops)
    chains={}
    for i,op in enumerate(ops):
        item=store.read(op,store.OP_CHAIN)
        if not item:continue
        m.require(item['face_id'] in expected and item['request_sha256']==expected[item['face_id']],
                  '螺纹工序与当前确认参数不一致，请重新编程：'+op.Name)
        # OP_CHAIN.order is sealed before NX names are translated. Only accept
        # a translated alias with both publisher attributes; never join by label.
        raw=ids[i]
        trial=process.attr(op,process.TRIAL)
        key=raw or op.Name
        m.require(count[key]==1 and names[op.Name.strip().upper()]==1 and
                  ((not raw and not trial) or (raw and trial=='REVIEW' and
                    _chain_label_matches(key,item['stage'],op.Name))),
                  '螺纹工序标识、双语名或试算标记不一致：'+op.Name)
        chains.setdefault((item['face_id'],tuple(item['order'])),[]).append((i,key,item['stage'],bool(raw)))
    for (ident,order),items in chains.items():
        m.require(len(items)==2 and items[0][3]==items[1][3] and [x[1] for x in items]==list(order) and [x[2] for x in items]==['pilot','tap'] and items[1][0]==items[0][0]+1,
                  '底孔和攻丝必须成对、按顺序输出')
    m.require(len(chains)==len(expected) and set(expected)=={k[0] for k in chains},'当前程序未覆盖所有已确认螺纹孔，请重新编程')
    return dict(status='BOUND_CHAIN_MATCHED',holes=len(expected),chains=len(chains),physical_thread_fit_verified=False,production_release=False)


def verify_native(part,ops,nx,library):
    """Rebuild expected cycles from current confirmed intent, then read real builders."""
    summary=verify_program(part,ops,nx,library)
    rows=resolved(part,nx,library)
    if not rows:return dict(summary,native_cycles=[])
    core,graph,setup=geometry(part,nx)
    binding=setup['setup_binding']
    m.require(binding and binding.get('blank') and binding.get('clearance'),
              '螺纹后处理需要明确的 MCS 毛坯与安全平面；请先设置安全平面并重新核对刀路')
    body=next(b for b in part.Bodies if int(b.Tag)==binding['body']['tag'])
    cfg=core._config(dict(automatic=True,automatic_hole_method='mixed',hole_intents=rows,
        stock_top=binding['blank']['bounds'][5]-binding['body']['bounds'][5]))
    cfg['automatic_sources']={'tool_library':library}
    mapped=core._hole_intents.bind(rows,graph)
    checked=[]
    for feature in graph['features']:
        if feature['id'] not in mapped:continue
        row=mapped[feature['id']]
        face=next(f for f in body.GetFaces() if int(f.Tag)==row['face_tag'])
        ident=store.face_id(face)
        reach=binding['body']['bounds'][5]-binding['body']['bounds'][2]+cfg['stock_top']
        planned=core._hole_intents.plan(feature,row,cfg,1,reach)
        for spec,stage in zip(planned['operations'],('pilot','tap')):
            matches=[o for o in ops if (store.read(o,store.OP_CHAIN) or {}).get('face_id')==ident and
                     (store.read(o,store.OP_CHAIN) or {}).get('stage')==stage]
            m.require(len(matches)==1,'螺纹工序丢失或重复')
            op=matches[0];spec['name']=op.Name
            tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
            m.require(tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)==spec['auto_tool']['selected_id'],
                      '底孔或丝锥的原库绑定已变化：'+op.Name)
            b=core._operation_factory(part.CAMSetup.CAMOperationCollection,'hole_drilling')(op)
            try:
                # Approach/retract may be edited independently of the explicit thread intent.
                c=spec['auto_config']
                c['approach_feed']=float(b.FeedsBuilder.FeedApproachBuilder.Value)
                c['retract_feed']=float(b.FeedsBuilder.FeedRetractBuilder.Value)
                # A horizontal clearance plane is unchanged by its X/Y origin.
                actual_plane=b.NonCuttingBuilder.TransferClearance.PlaneXform.Origin
                clearance=[actual_plane.X,actual_plane.Y,binding['clearance']['origin'][2]]
                record=core._cycles.readback(b,spec,body,nx,c,clearance,core)
            finally:b.Destroy()
            path=core._cycles.verify_clsf(part,op,spec,core)
            record['clsf_cycle_verified']=bool(path['ok'])
            checked.append(dict(name=op.Name,stage=stage,parameters=record,clsf=path))
    return dict(summary,native_cycles=checked,
        scope='current selected face, source tools, S/F, units, geometry, depth, pitch, peck, clearance and exported CLSF; approach/retract feed intent not certified')
