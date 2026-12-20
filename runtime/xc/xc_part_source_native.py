"""Coordinated bounded shape/frame/hole generation in one CAM context.

Immediate calculation only. Preserves pre-existing CAM and records partial
results; original Apply recovery, cancellation and GUI parity remain open.
"""
from pathlib import Path
import copy,hashlib,json,importlib,math

_TEMPLATES={}

def need(ok,message):
 if not ok:raise ValueError('SOURCE_PART_'+message)

def digest(x):return hashlib.sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode('utf8')).hexdigest()

def tool_holder_plan(selected):
 """BA170/225770: bounded shipped D40-L35 record, with its original bytes.

 An isolated sibling resource wins; absent one, use the fixed shipped file.
 No hilt, extension or supplied offset override is qualified here.
 """
 rec=selected.get('effective_record') or selected.get('original_record')
 if rec is None or not rec['strings_b'][0]['value']:return None
 need(rec['strings_b'][0]['value']=='D40-L35' and rec['strings_b'][1]['value']=='' and
      rec['string_b']['value']=='' and [x['value'] for x in rec['integers_a']] in ([101,1,1],[103,1,1]),
      'HOLDER_RECORD_SCOPE')
 if [x['value'] for x in rec['integers_a']]==[103,1,1]:qualify_bullnose_record(rec)
 return qualified_holder_resource(selected['source'])


def qualified_holder_resource(library_source=None):
 """Read the qualified D40-L35 resource without inventing a cutter record."""
 fixed=Path(__file__).parent/'reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolGripper.ms'
 sibling=Path(library_source).parent.parent/'ToolGripper.ms' if library_source is not None else fixed
 p=sibling if sibling.exists() else fixed;data=p.read_bytes()
 need(hashlib.sha256(data).hexdigest()=='0fc25aeecf5015f6c276dfc8b7b95890cd228b97e64b1a65bf30362fe7511573','HOLDER_RESOURCE_CHANGED')
 import struct
 need(struct.unpack_from('<ii',data)==(1,32),'HOLDER_RESOURCE_VERSION')
 raw=data[8445:8505]
 need(hashlib.sha256(raw).hexdigest()=='f783d76dd2bdcbe75cef7aecaeda042e10815ea9bc583ab6f8fb743332d1d607' and raw[:8]==b'\x07D40-L35','HOLDER_RESOURCE_RECORD')
 offset,count=struct.unpack_from('<di',raw,8);ld,length,ud,angle,corner=struct.unpack_from('<5d',raw,20)
 need(count==1 and offset==0. and ld==ud and angle==corner==0. and ld>0 and length>0,'HOLDER_GEOMETRY_SCOPE')
 return dict(schema='xc.source_holder.v1',name='D40-L35',source=str(p),sha256=hashlib.sha256(data).hexdigest(),
  resolution='isolated sibling' if library_source is not None and p==sibling else 'fixed shipped resource',index=24,offset=8445,end_offset=8505,
  record_sha256=hashlib.sha256(raw).hexdigest(),raw_hex=raw.hex(),holder_offset=offset,
  sections=[dict(diameter=ld,length=length,taper=math.radians(angle),corner=corner)],
  description='D40-L35',libref='D40-L35',source_units=None,interpretation_units='mm',source_chain='B9E89 BA170 ->225770;B9EFD BF970 C0080..C01B5')


def capture_tool_holder(tool,session,uf):
 """Read through public C UF API omitted by the Python pointer-array wrapper."""
 import ctypes as c
 k=c.WinDLL('kernel32',use_last_error=True)
 k.GetModuleHandleW.argtypes=[c.c_wchar_p];k.GetModuleHandleW.restype=c.c_void_p
 k.GetProcAddress.argtypes=[c.c_void_p,c.c_char_p];k.GetProcAddress.restype=c.c_void_p
 k.GetModuleFileNameW.argtypes=[c.c_void_p,c.c_wchar_p,c.c_uint];k.GetModuleFileNameW.restype=c.c_uint
 root=Path(session.GetEnvironmentVariableValue('UGII_BASE_DIR'))/'NXBIN';modules={}
 for name in ['libufun_cam.dll','libufun.dll']:
  mod=k.GetModuleHandleW(name);need(bool(mod),'PUBLIC_HOLDER_API_NOT_LOADED')
  buf=c.create_unicode_buffer(32768);need(0<k.GetModuleFileNameW(mod,buf,len(buf))<len(buf) and Path(buf.value).resolve()==(root/name).resolve(),'PUBLIC_HOLDER_API_PATH')
  modules[name]=mod
 class Section(c.Structure):_fields_=[(n,c.c_double) for n in ['diameter','length','taper','corner']]
 pointer=c.POINTER(Section);array=c.POINTER(pointer)
 addr=k.GetProcAddress(modules['libufun_cam.dll'],b'UF_CUTTER_ask_holder_data');fa=k.GetProcAddress(modules['libufun.dll'],b'UF_free')
 need(bool(addr and fa) and c.sizeof(Section)==32,'PUBLIC_HOLDER_API_BINDING')
 ask=c.CFUNCTYPE(c.c_int,c.c_uint,c.POINTER(c.c_int),c.POINTER(array))(addr);free=c.CFUNCTYPE(None,c.c_void_p)(fa)
 count=c.c_int();data=array();status=ask(int(tool.Tag),c.byref(count),c.byref(data))
 need(status==0 and 0<=count.value<=64,'PUBLIC_HOLDER_READ')
 try:sections=[{n:float(getattr(data[i].contents,n)) for n,_ in Section._fields_} for i in range(count.value)]
 finally:
  if data:
   for i in range(count.value):free(c.cast(data[i],c.c_void_p))
   free(c.cast(data,c.c_void_p))
 n,tags=uf.Param.AskTagVla(tool.Tag,1062);need(n==count.value==len(tags),'PUBLIC_HOLDER_SECTION_COUNT')
 need(all(math.isfinite(v) for s in sections for v in s.values()),'PUBLIC_HOLDER_NONFINITE')
 return dict(count=count.value,sections=sections,section_tags=[int(t) for t in tags],holder_offset=uf.Param.AskDoubleValue(tool.Tag,1049),
  description=uf.Param.AskStrValue(tool.Tag,1064),libref=uf.Param.AskStrValue(tool.Tag,1063))


def materialize_tool_holder(tool,selected,nx,uf):
 """B9810 after BDA10: create actual gripper sections on a new tool only."""
 need('native_reuse' not in selected and tool.Name==selected['name'],'HOLDER_NEW_TOOL_OWNER')
 plan=tool_holder_plan(selected);need(selected.get('holder_plan')==plan,'HOLDER_PLAN_CHANGED')
 if plan is None:return dict(applied=False,scope='no qualified gripper selected')
 session=nx.Session.GetSession();before=capture_tool_holder(tool,session,uf)
 need(before['count']==0 and before['description']==before['libref']=='' and before['holder_offset']==0.,'HOLDER_INITIAL_STATE')
 for row in plan['sections']:
  section=uf.Cutter.HolderSection();section.Diameter=row['diameter'];section.Length=row['length'];section.Taper=row['taper'];section.Corner=row['corner']
  uf.Cutter.CreateHolderSection(tool.Tag,section)
 # C00EF..C0112 writes1049 only when abs(resourceoffset)>0; this record leaves0.
 tool.SetUserAttribute('MS_GripperName',-1,plan['name'],nx.Update.Option.Later)
 uf.Param.SetStrValue(tool.Tag,1064,plan['description']);uf.Param.SetStrValue(tool.Tag,1063,plan['libref'])
 after=capture_tool_holder(tool,session,uf)
 need(after['sections']==plan['sections'] and all(after[k]==plan[k] for k in ['holder_offset','description','libref']),'HOLDER_READBACK')
 return dict(applied=True,source=plan,before=before,after=after)


def classification_values(codes,system_name=''):
 return {'MS_TOOL_SUB_TYPE':str(codes[2]),'MS_TOOL_TYPE':str(codes[1]),'MS_TOOL_TYPE_ID':str(codes[0]),
  'MS_TOOL_MS_TYPE_DEF_SYS_TYPE_NAME':system_name,'MS_TOOL_MS_TYPE_DEF_SUB_TYPE':str(codes[2]),
  'MS_TOOL_MS_TYPE_DEF_TYPE':str(codes[1]),'MS_TOOL_MS_TYPE_DEF_MAIN_TYPE':str(codes[0])}

def qualify_bullnose_record(rec):
 """BDB02/BDB21:103/1/1 D/R records observed in original176/295.

 Preserve the source's main103 classification and native UF1/1 family.
 Original295 D35/D25 retain main103 with radius0. Other round-tool
 profiles or nonzero mill angles remain unqualified.
 """
 raw=rec['fields_by_memory_offset'];d=raw['1B0']['value'];r=raw['1D0']['value']
 need([v['value'] for v in rec['integers_a']]==[103,1,1] and
      all(type(v) in (int,float) and math.isfinite(v) for v in [d,r]) and 0<=r<d/2 and
      raw['248']['value']==raw['250']['value']==0. and rec['strings_a'][0]['value']=='',
      'BULLNOSE_RECORD_SCOPE')


def qualify_tap_record(rec):
 """Original192 TAP uses a2/0 template; four tap-only slots are absent.

 BDA10 attempts those writes without consuming UF errors. Only their observed
 zero-valued requests are qualified; preserve the template drill tip instead.
 """
 raw=rec['fields_by_memory_offset']
 need([x['value'] for x in rec['integers_a']]==[0,2,8] and rec['strings_a'][0]['value']=='TAP' and
      all(raw[k]['value']==0. for k in ('1B8','228','248','260','2A8','1D0')),'TAP_RECORD_SCOPE')


def qualify_bore_record(rec):
 """BE5AD..BE613 writes D/L/FL and requests UF1012=shank19/29.

 Source263/378 use the BORING_BAR template's native2/0 and flat tip. The
 unavailable shank request must not be silently treated as a measured zero.
 """
 raw=rec['fields_by_memory_offset']
 need([x['value'] for x in rec['integers_a']]==[0,2,5] and rec['strings_a'][0]['value']=='BORING_BAR' and
      (raw['1B0']['value'],raw['1B8']['value']) in ((20.,19.),(30.,29.)) and
      all(raw[k]['value']==v for k,v in {'268':50.,'2B0':1.,'1D0':0.}.items()),'BORE_RECORD_SCOPE')


def qualify_ream_record(rec):
 """Original201: three unavailable reamer requests, including1012=D6.

 BE62B..BE6E1 writes D/L/FL and1177=1; it does not write the drill tip.
 Limit unsupported writes to the exact observed JD6 values.
 """
 raw=rec['fields_by_memory_offset']
 need([x['value'] for x in rec['integers_a']]==[0,2,6] and rec['strings_a'][0]['value']=='REAMER' and
      raw['1B0']['value']==raw['1B8']['value']==6. and raw['228']['value']==1. and
      all(raw[k]['value']==0. for k in ('248','260','1D0')),'REAM_RECORD_SCOPE')


def qualify_thread_mill_record(rec):
 #BE37D..BE41C: original210 D14-2.5 native2/10, shank9, Metric pitch2.5.
 raw=rec['fields_by_memory_offset']
 need([x['value'] for x in rec['integers_a']]==[0,2,10] and rec['strings_a'][0]['value']=='' and rec['children']==[] and
      all(raw[k]['value']==v for k,v in {'1B0':14.,'1B8':9.,'268':50.,'2B0':20.,'2A8':2.5,'2F0':5,'1D0':0.}.items()),'THREAD_MILL_RECORD_SCOPE')


def new_tool_classification(selected):
 """B9810 -> BA8D0 definition attributes -> BDA10 record attributes.

 The observed library families and 143A30 ordinary-drill default share this
 creation path. 1BCF0 initializes the default's record+38 string to empty.
 """
 if selected.get('native_reuse'):return None
 if 'original_record' in selected:
  rec=selected.get('effective_record') or selected['original_record']
  codes=[x['value'] for x in rec['integers_a']]
  need(codes in ([101,1,1],[103,1,1],[0,1,1],[0,1,5],[0,2,0],[0,2,10]) and rec['strings_a'][0]['value']=='' or
        codes==[0,2,4] and rec['strings_a'][0]['value']=='SPOTDRILLING_TOOL' or
         codes==[0,2,8] and rec['strings_a'][0]['value']=='TAP' or
         codes==[0,2,6] and rec['strings_a'][0]['value']=='REAMER' or
         codes==[0,2,5] and rec['strings_a'][0]['value']=='BORING_BAR',
       'NEW_TOOL_CLASSIFICATION_SCOPE')
  if codes==[103,1,1]:qualify_bullnose_record(rec)
  if codes==[0,2,8]:qualify_tap_record(rec)
  if codes==[0,2,6]:qualify_ream_record(rec)
  if codes==[0,2,5]:qualify_bore_record(rec)
  if codes==[0,2,10]:qualify_thread_mill_record(rec)
 else:
  change=selected.get('runtime_adaptation',{})
  if change.get('kind')!='143A30_no_library_candidate':return None
  rec=selected['runtime_record'];codes=[x['value'] for x in rec['integers_a']]
  need(codes==[0,2,0] and rec['children']==[] and selected.get('no_encoded_library_record') is True and
       selected.get('record_origin')=='1BCF0/6CDE0/143A30 local default' and
       change['source_index'] is None and change['source_name'] is None and
       change['original_mutates_library_record'] is False,'NEW_DEFAULT_CLASSIFICATION_SCOPE')
 values=classification_values(codes,'SPOTDRILLING_TOOL' if codes==[0,2,4] else 'TAP' if codes==[0,2,8] else 'REAMER' if codes==[0,2,6] else 'BORING_BAR' if codes==[0,2,5] else '')
 return [dict(title=k,type='5',value=v,array=False,category='') for k,v in sorted(values.items())]

def write_new_tool_classification(tool,selected,nx,*,stage):
 """Two explicit stages on a newly created tool; never edit a reused cutter."""
 need('native_reuse' not in selected and tool.Name==selected['name'],'NEW_TOOL_CLASSIFICATION_OWNER')
 need(stage in ('definition','record'),'NEW_TOOL_CLASSIFICATION_STAGE')
 expected=new_tool_classification(selected)
 if expected is None:return dict(applied=False,scope='unqualified creation record')
 definition=[a for a in expected if a['title'].startswith('MS_TOOL_MS_TYPE_DEF_')]
 def read():
  return sorted([dict(title=a.Title,type=str(a.Type),value=a.StringValue,array=bool(a.Array),category=a.Category)
                 for a in tool.GetUserAttributes() if a is not None],key=lambda x:x['title'])
 need(read()==([] if stage=='definition' else definition),'NEW_TOOL_CLASSIFICATION_INITIAL_ATTRIBUTES')
 for a in (definition if stage=='definition' else [a for a in expected if a not in definition]):
  tool.SetUserAttribute(a['title'],-1,a['value'],nx.Update.Option.Later)
 actual=read();need(actual==(definition if stage=='definition' else expected),'NEW_TOOL_CLASSIFICATION_READBACK')
 return dict(applied=True,stage=stage,attributes=actual,source='B9C6D/BA8D0;B9C84/BDA10;184C80 UF_ATTR_assign type5')

def qualify_existing_classification(item,codes,holder=None,system_name=''):
 """Bound the observed seven string attributes; do not mutate the NX tool.

 CECE0 checks four MS_TYPE_DEF strings before its UF-family fallback. The
 accepted subset also requires the three public classification strings to
 agree. Partial, custom, numeric, or inconsistent classifications remain open.
 """
 attrs=item['attributes']
 if not attrs:return
 expected=classification_values(codes,system_name)
 extra=[a for a in attrs if a['title']=='MS_GripperName']
 if extra:
  need(holder is not None and extra==[dict(title='MS_GripperName',type='5',value=holder['name'],array=False,category='')],
       'EXISTING_HOLDER_ATTRIBUTE')
  actual=item.get('holder')
  need(actual is not None and actual['count']==len(actual['section_tags'])==len(holder['sections']) and
       actual['sections']==holder['sections'] and all(actual[k]==holder[k] for k in ['holder_offset','description','libref']),
       'EXISTING_HOLDER_GEOMETRY')
  attrs=[a for a in attrs if a['title']!='MS_GripperName']
 need(len(attrs)==len(expected) and len({a['title'] for a in attrs})==len(attrs) and
      all(a==dict(title=a['title'],type='5',value=expected.get(a['title']),array=False,category='') for a in attrs),
      'EXISTING_LIBRARY_ATTRIBUTES')


def qualify_existing_fallback_classification(item,codes):
 """CECE0/BBFB0 existing cutter: preserve its native holder and attributes.

 The observed classified101/1/1 fallback uses D40-L35. This is validation
 of an existing holder, not a creation plan or a synthetic library record.
 """
 holder=None
 if any(a['title']=='MS_GripperName' for a in item['attributes']):
  need(codes==[101,1,1],'EXISTING_FALLBACK_HOLDER_FAMILY')
  holder=qualified_holder_resource()
 qualify_existing_classification(item,codes,holder)

def bind_existing_library_tool(selected,item,*,source):
 """Keep a library selection while authenticating a distinct existing cutter.

 Bounded native families and the seven observed MS classification strings are
 accepted. This does not implement BBFB0 fallback or write any attributes.
 """
 rec=selected.get('original_record');need(rec is not None,'EXISTING_LIBRARY_RECORD')
 codes=[x['value'] for x in rec['integers_a'][:3]]
 spot=codes==[0,2,4];tap=codes==[0,2,8];ream=codes==[0,2,6];thread=codes==[0,2,10];bore=codes==[0,2,5]
 need(not spot or rec['strings_a'][0]['value']=='SPOTDRILLING_TOOL','EXISTING_SPOT_SYSTEM_TYPE')
 # Original150 stores MS0/2/4 but UF reports2/0, with an empty154 subtype.
 need(codes in ([101,1,1],[103,1,1],[0,1,1],[0,1,5],[0,2,0],[0,2,4],[0,2,5],[0,2,6],[0,2,8],[0,2,10]) and item['name']==selected['name'] and
      item['family']==([2,0] if spot or tap or ream or bore else codes[1:]) and type(item['tag']) is int and item['tag']>0,'EXISTING_LIBRARY_TOOL_SCOPE')
 if codes==[103,1,1]:qualify_bullnose_record(rec)
 if tap:qualify_tap_record(rec)
 if ream:qualify_ream_record(rec)
 if bore:qualify_bore_record(rec)
 if thread:qualify_thread_mill_record(rec)
 if spot or tap or ream or bore:need(item['subtype']=='' and bool(item['attributes']),'EXISTING_SPOT_OR_TAP_NATIVE_TYPE')
 d=item['doubles'];unavailable=item.get('unavailable_doubles',{});drill=codes[1:]==[2,0] or spot or tap or ream or bore
 indices=(1000,1001,1002,1005,1016,1034,1035,1049,1053) if drill else (1000,1001,1002,1003,1004,1005,1034,1035,1049)
 if thread:indices=(1000,1001,1002,1005,1012,1016,1034,1035,1049,1185)
 if tap:
  indices+=(1177,1003,1012,1184,1185)
  need(unavailable=={str(i):1345036 for i in (1003,1012,1184,1185)} and d.get('1177')==0.,'EXISTING_TAP_PARAMETERS')
 if ream:
  indices+=(1177,1003,1012,1184)
  need(unavailable=={str(i):1345036 for i in (1003,1012,1184)} and d.get('1177')==1.,'EXISTING_REAM_PARAMETERS')
 if bore:
  indices+=(1012,)
  need(unavailable=={'1012':1345036},'EXISTING_BORE_PARAMETERS')
 # Historical v2 snapshots omit7357. Keep pure archived replay compatible;
 # every live capture now includes it, so native equality rejects a stale
 # snapshot before any write. Preserve an existing valid cutter's own shape.
 if codes==[0,1,5] and '7357' in d:
  indices+=(7357,)
  need(type(d['7357']) in (int,float) and math.isfinite(d['7357']) and
       0<d['7357']<=d['1002'],'EXISTING_LIBRARY_CHAMFER_SHAPE')
 need(tap or ream or bore or unavailable=={} or not drill and unavailable=={'1035':1345036},'EXISTING_LIBRARY_PARAMETER_ERROR')
 need(set(d)=={str(i) for i in indices}-set(unavailable) and
      all(type(v) in (int,float) and math.isfinite(v) for v in d.values()) and
      all(d[str(i)]>0 for i in (1000,1001,1002)) and
      ((0<=d['1005']<d['1000']/2 if rec['fields_by_memory_offset']['1D0']['value']==0. else
        0<d['1005']<d['1000']/2) if codes==[103,1,1] else d['1005']==0.),'EXISTING_LIBRARY_DIMENSIONS')
 if drill:need(0<d['1016']<math.pi,'EXISTING_LIBRARY_DRILL_ANGLE')
 elif thread:
  need(item['subtype']=='' and d['1012']>0 and d['1185']>0 and d['1016']==0.,'EXISTING_THREAD_MILL_PROFILE')
 else:
  need(item['subtype']!='COUNTERSINKING_TOOL','EXISTING_LIBRARY_MILL_SUBTYPE')
  raw=rec['fields_by_memory_offset']
  need(all(abs(d[str(i)]-math.radians(raw[k]['value']))<1e-12 for i,k in [(1003,'248'),(1004,'250')]),
       'EXISTING_LIBRARY_MILL_ANGLES')
 ints=item['integers'];need(set(ints)==({'1017','1038','1040','1041','1187'} if thread else {'1017','1038','1040','1041'}) and all(type(v) is int for v in ints.values()),'EXISTING_LIBRARY_INTEGERS')
 if thread:need(ints['1187']==5,'EXISTING_THREAD_MILL_FORM')
 holder=tool_holder_plan(selected)
 qualify_existing_classification(item,codes,holder,'SPOTDRILLING_TOOL' if spot else 'TAP' if tap else 'REAMER' if ream else 'BORING_BAR' if bore else '')
 out=copy.deepcopy(selected);out['native_reuse']=copy.deepcopy(item)
 if holder is not None:out['holder_plan']=holder
 out['native_binding']=dict(kind='library_hit_existing_name',source=source,
  matching_record_preserved=True,native_parameters_written=False)
 return out

def bind_library_tools(tools,snapshot,*,part_tag,source):
 tools=copy.deepcopy(tools)
 for tool in tools.values():
  new_tool_classification(tool);holder=tool_holder_plan(tool)
  if holder is not None:tool['holder_plan']=holder
 if snapshot is None:return copy.deepcopy(tools)
 saved=copy.deepcopy(snapshot);seal=saved.pop('sha256',None)
 need(seal==digest(saved) and snapshot['schema']=='xc.existing_tools.v2','EXISTING_LIBRARY_SNAPSHOT_MODIFIED')
 need(snapshot['part_tag']==part_tag and snapshot['names']==sorted(set(snapshot['names'])) and
      set(tools)<=set(snapshot['names']) and set(snapshot['tools'])<=set(snapshot['names']) and
      all(t['part_tag']==part_tag for t in snapshot['tools'].values()),'EXISTING_LIBRARY_SNAPSHOT_OWNER')
 return {name:bind_existing_library_tool(t,snapshot['tools'][name],source=source) if name in snapshot['tools'] else copy.deepcopy(t)
         for name,t in tools.items()}

def context_snapshot(part,program_group,workpiece_group,nx,*,shared_workpiece=False):
 need(program_group.OwningPart==part and workpiece_group.OwningPart==part,'CONTEXT_OWNER')
 ops=list(program_group.GetMembers());view=nx.CAM.CAMSetup.View;records=[]
 for op in ops:
  need(op.OwningPart==part and hasattr(op,'AskPathExists') and not hasattr(op,'GetMembers') and op.GetParent(view.Geometry)==workpiece_group,'CONTEXT_FOREIGN_OPERATION')
  records.append(dict(tag=int(op.Tag),name=op.Name,kind=type(op).__name__,path=op.AskPathExists(),
   length=op.GetToolpathLength(),cutting=op.GetToolpathCuttingLength(),time=op.GetToolpathTime(),
   parents=[int(op.GetParent(v).Tag) for v in (view.ProgramOrder,view.Geometry,view.MachineTool,view.MachineMethod)]))
 members=list(workpiece_group.GetMembers());op_tags={int(o.Tag) for o in ops};empty=[];preserved=[]
 for member in members:
  if int(member.Tag) in op_tags:continue
  if shared_workpiece and hasattr(member,'AskPathExists') and not hasattr(member,'GetMembers'):
   need(member.OwningPart==part and member.GetParent(view.Geometry)==workpiece_group and
        member.GetParent(view.ProgramOrder)!=program_group,'CONTEXT_FOREIGN_OPERATION')
   preserved.append(dict(tag=int(member.Tag),name=member.Name,kind=type(member).__name__,path=member.AskPathExists(),
    length=member.GetToolpathLength(),cutting=member.GetToolpathCuttingLength(),time=member.GetToolpathTime(),
    parents=[int(member.GetParent(v).Tag) for v in (view.ProgramOrder,view.Geometry,view.MachineTool,view.MachineMethod)]))
   continue
  need(type(member).__name__=='OrientGeometry' and member.OwningPart==part and not list(member.GetMembers()),'CONTEXT_FOREIGN_MEMBER')
  empty.append(int(member.Tag))
 need({int(m.Tag) for m in members}-set(empty)-{x['tag'] for x in preserved}==op_tags,'CONTEXT_MEMBERS_DIFFER')
 data=dict(part=int(part.Tag),program=int(program_group.Tag),workpiece=int(workpiece_group.Tag),
  operations=records,empty_orient_groups=empty,workpiece_member_order=[int(m.Tag) for m in members])
 if shared_workpiece:data.update(shared_workpiece=True,preserved_other_program_operations=preserved)
 return dict(data=data,sha256=digest(data))

def validate_prior(part,program_group,workpiece_group,nx,prior_context):
 shared=isinstance(prior_context,dict) and prior_context.get('data',{}).get('shared_workpiece') is True
 current=context_snapshot(part,program_group,workpiece_group,nx,shared_workpiece=shared)
 if prior_context is None:need(not current['data']['operations'],'CONTEXT_NOT_EMPTY')
 else:
  need(isinstance(prior_context,dict) and prior_context.get('sha256')==digest(prior_context.get('data')),'PRIOR_CONTEXT_MODIFIED')
  need(current==prior_context,'PRIOR_CONTEXT_CHANGED')
 return current

def check_templates(session,paths):
 names={Path(str(x)).stem.lower() for x in session.CAMSession.GetTemplateTypes()}
 for item in paths:
  p=Path(item).resolve();key=p.stem.lower();entry=(str(p),hashlib.sha256(p.read_bytes()).hexdigest())
  if key in names:need(_TEMPLATES.get(key)==entry,'TEMPLATE_REGISTRATION_UNBOUND')
 return names

def register_templates(session,paths):
 """Reuse only a registration whose exact bytes/path this module introduced."""
 names=check_templates(session,paths)
 for item in paths:
  p=Path(item).resolve();key=p.stem.lower();entry=(str(p),hashlib.sha256(p.read_bytes()).hexdigest())
  if key not in names:session.CAMSession.AddTemplateType(str(p));_TEMPLATES[key]=entry;names.add(key)

def qualify_shared_existing_tools(named_batches):
 """Keep domain selections while sharing one authenticated existing mill.

 B997F and14400F look up the existing native name independently. The
 observed101/1/1 library record can be consumed by shape and hole without
 rewriting the cutter or replacing either domain's child parameters.
 Original147 also creates one library mill in shape and reuses it in hole.
 That deferred binding must be authenticated again after the producer runs.
 """
 occurrences={}
 for domain,batch in named_batches:
  for name,tool in batch['tools'].items():occurrences.setdefault(name,[]).append((domain,tool))
 shared=[]
 for name,uses in occurrences.items():
  if len(uses)==1:continue
  first=uses[0][1];reuse=first.get('native_reuse');rec=first.get('original_record')
  need(rec is not None and [x['value'] for x in rec['integers_a']]==[101,1,1],
       'CROSS_DOMAIN_SHARED_TOOL_UNQUALIFIED')
  if reuse is not None:
   need(reuse['name']==name and reuse['family']==[1,1] and type(reuse['tag']) is int and reuse['tag']>0,
        'CROSS_DOMAIN_SHARED_TOOL_OWNER')
  else:
   need([domain for domain,_ in uses]==['shape','hole'] and
        all(not t.get('native_binding') and not t.get('holder_plan') for _,t in uses),
        'CROSS_DOMAIN_SHARED_TOOL_UNQUALIFIED')
  record_hash=first.get('record_sha256');need(isinstance(record_hash,str) and len(record_hash)==64,'CROSS_DOMAIN_SHARED_RECORD')
  for _,tool in uses:
   need(tool.get('native_reuse')==reuse,'CROSS_DOMAIN_SHARED_TOOL_CHANGED')
   need(tool.get('original_record')==rec and tool.get('record_sha256')==record_hash and
        not tool.get('runtime_adaptation') and not tool.get('effective_record'),'CROSS_DOMAIN_SHARED_RECORD')
  shared.append(dict(name=name,domains=[domain for domain,_ in uses],native_tag=reuse['tag'] if reuse else None,record_sha256=record_hash,
   matching_records_preserved=True,native_parameters_written=False,source='B997F/14400F ->919F0;1440E1 accept_member'))
  if reuse is None:shared[-1].update(creation_pending=True,producer='shape',consumer='hole')
 return list(occurrences),shared


def qualify_created_tool_rebinding(prepared,fresh,shared,producer):
 """Admit only the producer's new cutter; preserve every matching decision.

 Snapshot additions, tag ownership and the entire fresh plan are checked.
 This cannot accept a concurrent edit to another tool, rule, child or field.
 """
 import xc_hole_source_program as source
 pending=[s for s in shared if s.get('creation_pending')]
 need(bool(pending) and all(s['producer']=='shape' and s['consumer']=='hole' for s in pending),
      'CREATED_TOOL_REBIND_SCOPE')
 names={s['name'] for s in pending};need(len(names)==len(pending),'CREATED_TOOL_REBIND_DUPLICATE')
 old=prepared['existing_automatic_drills'];new=fresh['existing_automatic_drills']
 for snapshot in (old,new):
  saved=copy.deepcopy(snapshot);seal=saved.pop('sha256',None)
  need(seal==digest(saved),'CREATED_TOOL_SNAPSHOT_MODIFIED')
 need(old['schema']==new['schema']=='xc.existing_tools.v2' and old['part_tag']==new['part_tag'] and
      old['names']==new['names'] and not names.intersection(old['tools']) and
      set(new['tools'])==set(old['tools'])|names,'CREATED_TOOL_SNAPSHOT_SCOPE')
 need(all(new['tools'][n]==t for n,t in old['tools'].items()),'CREATED_TOOL_PREEXISTING_CHANGED')
 need(producer.get('ok') is True,'CREATED_TOOL_PRODUCER_FAILED')
 for shared_tool in pending:
  name=shared_tool['name'];item=new['tools'][name]
  created=[t for t in producer['created_tools'] if t['name']==name]
  need(len(created)==1 and created[0]['tag']==item['tag'] and item['part_tag']==old['part_tag'],
       'CREATED_TOOL_PRODUCER_IDENTITY')
 expected=copy.deepcopy(prepared);expected['existing_automatic_drills']=copy.deepcopy(new)
 counts={n:0 for n in names}
 for h in expected['holes']:
  for step in h['steps']:
   selected=step['selected_tool'];name=selected['name']
   if name not in names:continue
   shared_tool=next(s for s in pending if s['name']==name)
   need(step['process_type'] in (13,22) and selected['record_sha256']==shared_tool['record_sha256'] and
        not selected.get('native_reuse') and not selected.get('runtime_adaptation') and
        not selected.get('effective_record'),'CREATED_TOOL_MATCHING_SCOPE')
   step['selected_tool']=source.bind_existing_library_tool(selected,new,step['process_type'])
   step['tool_decision']['existing_NX_execution_reuse']=True;counts[name]+=1
 need(all(counts.values()),'CREATED_TOOL_CONSUMER_MISSING')
 expected.pop('sha256');expected['sha256']=source._digest(expected)
 need(fresh==expected,'CREATED_TOOL_MATCHING_CHANGED')
 return dict(names=sorted(names),native_tags={n:new['tools'][n]['tag'] for n in sorted(names)},
  previous_matching_sha256=prepared['sha256'],matching_sha256=fresh['sha256'],
  matching_records_preserved=True,only_native_binding_added=True,native_parameters_written=False)


def rebind_created_hole_tools(part,plan,producer):
 import xc_hole_source_native as holes,xc_hole_source_order as order
 pending=[s for s in plan['shared_existing_tools'] if s.get('creation_pending')]
 if not pending:return plan,None
 hp=holes.matching_plan(part,plan['context']['analysis'],plan['selection'])
 receipt=qualify_created_tool_rebinding(plan['hole_plan'],hp,pending,producer)
 ordered=order.plan(hp,plan['context']['analysis'],merge_enabled=plan['hole_order']['merge_enabled'])
 old_order=copy.deepcopy(plan['hole_order']);old_order['matching_sha256']=hp['sha256']
 old_order.pop('sha256');old_order['sha256']=holes.source._digest(old_order)
 need(ordered==old_order,'CREATED_TOOL_ORDER_CHANGED')
 batch=holes.compile_batch(hp,ordered,plan['context'],name_prefix=plan['name_prefix'])
 out=copy.deepcopy(plan);out.update(hole_plan=hp,hole_order=ordered,hole_batch=batch)
 out.pop('sha256');out['sha256']=digest(out)
 return out,receipt


def matching_preview(part,selection_contract,*,blank_distance,name_prefix):
 """Retain supported automatic matching when a hole generator is unqualified."""
 return matching_plan(part,selection_contract,blank_distance=blank_distance,name_prefix=name_prefix,allow_unqualified_holes=True)

def matching_plan(part,selection_contract,*,blank_distance,name_prefix,allow_unqualified_holes=False):
 import complex_cam as core,xc_part_process_config as config,xc_frame_source_native as frame
 import xc_shape_source_program as shapes,xc_shape_source_native as shape_native
 import xc_hole_source_program as holes,xc_hole_source_order as order,xc_hole_source_native as hole_native
 config.assert_current(selection_contract)
 need(set(selection_contract['domains'])=={'shape','frame','hole'},'THREE_DOMAINS_REQUIRED')
 cfg=dict(automatic=True,operations=['rough'],stock_top=0.,template_profile='ms_frame_v1',frame_strategy_profile=frame.PROFILE,
  frame_source=dict(selection_contract=selection_contract),name_prefix=name_prefix)
 cp=core.plan(part,cfg);sp=shapes.plan(selection_contract);sb=shape_native.compile_batch(sp,cp,blank_distance=blank_distance,name_prefix=name_prefix)
 fb=frame.compile_group_batch(cp);hp=hole_native.matching_plan(part,cp['analysis'],selection_contract)
 outer=hole_native.capture_existing_tools(part,sorted(set(sb['tools'])|set(fb['tools'])))
 sb=shape_native.compile_batch(sp,cp,blank_distance=blank_distance,name_prefix=name_prefix,existing_snapshot=outer)
 fb=frame.compile_group_batch(cp,existing_snapshot=outer)
 root=config._root(selection_contract['request']['reference_root']);ref,raw=config._read(root,'Config/ms_hole_auto_cam.txt')
 merge=config._field(config._entries(raw),'MS_HOLE_IS_MERGE_TOOL',1,boolean=True)
 policy=dict(source=ref,field=merge,live_original_owner_observed=False)
 ordered=order.plan(hp,cp['analysis'],merge_enabled=bool(merge['effective']));gaps=[]
 try:hb=hole_native.compile_batch(hp,ordered,cp,name_prefix=name_prefix)
 except ValueError as exc:
  code=str(exc)
  if not allow_unqualified_holes or code not in {'SOURCE_HOLE_NATIVE_ROW_NOT_QUALIFIED','SOURCE_HOLE_NATIVE_GROUP_GEOMETRY_UNQUALIFIED','SOURCE_HOLE_NATIVE_BLIND_REQUIRED'}:raise
  # Keep the matched groups visible; never pass this preview to a generator.
  # This is the first blocking capability check, not an exhaustive gap list.
  gaps.append(dict(domain='hole',code=code,message='部分孔工序暂不支持生成',exhaustive=False))
  steps={str(h['hole_index'])+':'+s['id']:s for h in hp['holes'] for s in h['steps']}
  operations=[];tools={}
  for group in ordered['groups']:
   step=steps[group['representative']];tool=step['selected_tool'];name=tool['name'] if tool else None
   if tool:
    need(name not in tools or tools[name]==tool,'PREVIEW_TOOL_CONFLICT');tools[name]=copy.deepcopy(tool)
   operations.append(dict(name=name_prefix+'_HO%03d'%(len(operations)+1),process_type=group['process_type'],
    step=copy.deepcopy(step),fields=order.values(step['source_row']['fields']),tool_name=name,members=copy.deepcopy(group['members']),no_candidate=tool is None))
  hb=dict(preview_only=True,operations=operations,tools=tools)
 qualify_resize_cross_domain(hp,list(sb['tools'])+list(fb['tools']))
 tool_names,shared=qualify_shared_existing_tools([('shape',sb),('frame',fb),('hole',hb)])
 names=[x['name'] for x in sb['operations']]+[x['name'] for x in fb['groups']]+[x['name'] for x in hb['operations'] if not x.get('source_geometry_rejected')]
 need(len(names)==len(set(names)),'CROSS_DOMAIN_NAME_COLLISION')
 out=dict(schema='xc.part_source.matching.v1',selection=copy.deepcopy(selection_contract),context=cp,shape_plan=sp,shape_batch=sb,
  frame_batch=fb,hole_plan=hp,hole_order=ordered,hole_batch=hb,hole_merge_policy=policy,
  operation_names=names,operation_count=len(names),tool_names=tool_names,shared_existing_tools=shared,blank_distance=blank_distance,name_prefix=name_prefix,
  existing_outer_tools=outer,generation_ready=not gaps,generation_gaps=gaps,
  tool_selection_complete=hp['matching_ready'],missing_tool_operations=[s['name'] for s in hb['operations'] if s.get('no_candidate')],
  skipped_geometry_operations=[s['name'] for s in hb['operations'] if s.get('source_geometry_rejected')],
  whole_R1_complete=False,all_recognition_families_supported=False)
 out['sha256']=digest(out);return out

def qualify_resize_cross_domain(hole_plan,other_tool_names):
 for h in hole_plan['holes']:
  for step in h['steps']:
   change=step['tool_decision'].get('adaptation')
   if change:
    need(not ({change['source_name'],change['name']}&set(other_tool_names)),
         'RESIZE_CROSS_DOMAIN_LIBRARY_DEPENDENCY_UNQUALIFIED')


def generate(part,selection_contract,*,mcs,blank_offsets,blank_distance,name_prefix,frame_template,hole_template,tool_template,record,cavity_template=None):
 """Fresh all-domain preflight, one context, ordered batches; no implicit save."""
 import NXOpen as nx
 import NXOpen.CAM
 import complex_cam as core,xc_frame_source_native as frame,xc_shape_source_native as shapes,xc_hole_source_native as holes
 import xc_frame_source_program as source_frame
 session=nx.Session.GetSession();need(callable(record),'RECORDER');need(session.Parts.Work==part,'WORK_PART')
 first=matching_plan(part,selection_contract,blank_distance=blank_distance,name_prefix=name_prefix)
 all_tools={n:t for b in (first['shape_batch'],first['frame_batch'],first['hole_batch']) for n,t in b['tools'].items()}
 holes.validate_tool_names(part,all_tools)
 paths=[Path(frame_template),Path(hole_template),Path(tool_template)]
 for p,h in zip(paths,['7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce',holes.HOLE_TEMPLATE_SHA,holes.TOOL_TEMPLATE_SHA]):need(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==h,'TEMPLATE_BYTES')
 if any(s['process_type']==23 for s in first['hole_batch']['operations']):
  need(cavity_template is not None,'CAVITY23_TEMPLATE_REQUIRED');p=Path(cavity_template)
  need(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==holes.CAVITY_TEMPLATE_SHA,'CAVITY23_TEMPLATE_BYTES');paths.append(p)
 check_templates(session,paths)
 out=dict(schema='xc.part_source.execution.v1',ok=False,events=[],stages={},source_failure_semantics_verified=False,whole_R1_complete=False)
 def event(kind,**data):out['events'].append(dict(kind=kind,**data));record(copy.deepcopy(out))
 event('all_domains_preflight',plan=first)
 try:
  context=frame.create_group_context(part,first['context'],mcs=mcs,blank_offsets=blank_offsets,existing_snapshot=first['existing_outer_tools'],record=lambda r:event('context',receipt=r))
  out['context']=context;need(context['ok'],'CONTEXT_FAILED')
  plan=matching_plan(part,selection_contract,blank_distance=blank_distance,name_prefix=name_prefix)
  before=first['context']['analysis'];after=copy.deepcopy(plan['context']['analysis'])
  if context['blank_created']:
   added=[b for b in after['bodies'] if b['tag']==context['blank_body_tag']]
   need(len(added)==1 and added[0]['solid'] and added[0]['blanked'],'NEW_BLANK_SCOPE')
   after['bodies']=[b for b in after['bodies'] if b['tag']!=context['blank_body_tag']]
  else:need(context['workpiece_reused'] and context['blank_body_tag'] is None,'REUSED_BLANK_SCOPE')
  need(source_frame.analysis_digest(before)==source_frame.analysis_digest(after),'GEOMETRY_CHANGED_DURING_CONTEXT')
  need(plan['operation_names']==first['operation_names'] and plan['tool_names']==first['tool_names'],'MATCHING_CHANGED_DURING_CONTEXT')
  out['prepared_plan']=plan;event('context_replanned')
  pg=nx.TaggedObjectManager.GetTaggedObject(context['program_tag']);wp=nx.TaggedObjectManager.GetTaggedObject(context['workpiece_tag'])
  shared_workpiece=context['workpiece_reused']
  prior=context_snapshot(part,pg,wp,nx,shared_workpiece=True) if shared_workpiece else None
  for stage in ('shape','frame','hole'):
   if stage=='hole':
    plan,rebound=rebind_created_hole_tools(part,plan,out['stages']['shape'])
    if rebound is not None:
     out['rebound_plan']=plan;out['created_tool_rebinding']=rebound;event('created_tool_rebound',receipt=rebound)
   def save_stage(r):out['stages'][stage]=copy.deepcopy(r);event('stage',stage=stage,receipt=r)
   common=dict(program_group=pg,workpiece_group=wp,tool_template=paths[2],record=save_stage,prior_context=prior)
   if stage=='shape':r=shapes.execute_batch(part,plan['shape_plan'],plan['context'],plan['shape_batch'],frame_template=paths[0],**common)
   elif stage=='frame':r=frame.execute_group_batch(part,plan['context'],plan['frame_batch'],frame_template=paths[0],**common)
   else:r=holes.execute_batch(part,plan['hole_plan'],plan['hole_order'],plan['context'],plan['hole_batch'],hole_template=paths[1],cavity_template=paths[3] if len(paths)==4 else None,**common)
   out['stages'][stage]=r;need(r['ok'],'STAGE_FAILED:'+stage)
   current=context_snapshot(part,pg,wp,nx,shared_workpiece=shared_workpiece)
   if shared_workpiece:
    need(current['data']['preserved_other_program_operations']==prior['data']['preserved_other_program_operations'] and
         current['data']['empty_orient_groups']==prior['data']['empty_orient_groups'],'SHARED_WORKPIECE_CHANGED')
   prior=current;event('stage_completed',stage=stage,context=prior)
  need([x.Name for x in pg.GetMembers()]==plan['operation_names'],'PROGRAM_ORDER')
  out['incomplete_operations']=[x for r in out['stages'].values() for x in r.get('incomplete_operations',[])]
  out['skipped_geometry_operations']=[x for r in out['stages'].values() for x in r.get('skipped_geometry_operations',[])]
  out['toolpaths_complete']=not out['incomplete_operations'];out['workflow_completed']=True
  out['ok']=True;out['program_tag']=int(pg.Tag);out['workpiece_tag']=int(wp.Tag)
  event('all_domains_complete' if out['toolpaths_complete'] else 'all_domains_finished_with_missing_toolpaths')
 except Exception as exc:
  import traceback
  out['error']=dict(type=type(exc).__name__,message=str(exc),traceback=traceback.format_exc());event('failed_with_residuals')
 return out
