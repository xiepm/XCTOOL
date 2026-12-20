"""Bounded original-template hole execution for the qualified demo rows.

Consumes fresh automatic matching and scheduling. Uses NX2412 hash-qualified
legacy exports only where the installed public API lacks the old 450 geometry
and cycle interfaces. Never saves or deletes failure residuals. The qualified
source27 no-cone branch deletes only its own newly created temporary operation.
Near-diameter through-hole clusters and qualified equal-D cross-family drill/chamfer
pairs bind actual top edges. Other multi-member geometry remains unqualified.
PTP geometry is reordered by the hash-qualified NX optimizer used by1279D0.
"""
import copy,csv,hashlib,importlib,json,math
from pathlib import Path
import xc_hole_source_order as order
import xc_hole_source_program as source
import xc_frame_source_native as frame

ROOT=Path(__file__).parent
SCHEMA='xc.hole_source.native_batch.v1'
CSV_SHA='247809abf39c920d96fe4c0baeb7c708bcc330606ea79af328b99ea31c542cc2'
HOLE_TEMPLATE_SHA='9778a7d6cf016e32447a08af707443636c9da5444286225bcb52ff54bed6bb00'
CAVITY_TEMPLATE_SHA='a701e34f91ceadee5c9d093f4ed80b82a598579906cc12c07021fef7dfe92f19'
TOOL_TEMPLATE_SHA='51031fd615542857f799d41f1dbc4be284083376a278538404b9a3784e63ffb7'
QUALIFIED_ROWS={(36,44):11,(36,45):12,(36,46):13,(36,47):22,(36,48):18,(36,49):19,
 (18,26):11,(18,27):12,(18,28):13,(18,29):22,(18,30):18,(18,31):19,
 (54,62):11,(54,63):12,(54,64):13,(54,65):22,(54,66):18,(54,67):19,
 (72,80):11,(72,81):12,(72,82):13,(72,83):22,(72,84):18,(72,85):19,
 (126,134):11,(126,135):12,(126,136):17,(126,137):15,
 (142,150):11,(142,151):12,(142,152):17,(142,153):15,
 (158,166):11,(158,167):12,(158,168):17,(158,169):15,
 (174,182):11,(174,183):12,(174,184):17,(174,185):15,
 (190,198):11,(190,199):12,(190,200):17,(190,201):15,
 (206,214):11,(206,215):12,(206,216):17,(206,217):15,
 (222,230):11,(222,231):12,(222,232):17,(222,233):15,
 (238,246):11,(238,247):12,(238,248):17,(238,249):15,
 (254,262):11,(254,263):12,(254,264):17,(254,265):15,
 (270,278):11,(270,279):12,(270,280):17,(270,281):15,
 (286,294):11,(286,295):12,(286,296):17,(286,297):15,
 (317,325):11,(317,326):12,(317,327):17,(317,328):15,
 (333,341):11,(333,342):12,(333,343):17,(333,344):15,
 (349,357):11,(349,358):12,(349,359):17,(349,360):15,
 (365,373):11,(365,374):12,(365,375):17,(365,376):15,
 (381,389):11,(381,390):12,(381,391):17,(381,392):15,
 (397,405):11,(397,406):12,(397,407):17,(397,408):15,
 (413,421):11,(413,422):12,(413,423):17,(413,424):15,
 (429,437):11,(429,438):12,(429,439):17,(429,440):15,
 (445,453):11,(445,454):12,(445,455):17,(445,456):15,
 (461,469):11,(461,470):12,(461,471):17,(461,472):15,
 (477,485):11,(477,486):12,(477,487):17,(477,488):15,
 (508,516):11,(508,517):12,(508,518):17,
 (523,531):11,(523,532):12,(523,533):17,
 (538,546):11,(538,547):12,(538,548):17,
 (553,561):11,(553,562):12,(553,563):17,
 (568,576):11,(568,577):12,(568,578):18,
 (583,591):11,(583,592):12,(583,593):18,
 (598,606):11,(598,607):12,(598,608):13,(598,609):22,(598,610):18,
 (615,623):11,(615,624):12,(615,625):13,(615,626):22,(615,627):18,
 (632,640):11,(632,641):12,(632,642):13,(632,643):22,(632,644):18,
 (649,657):11,(649,658):12,(649,659):13,(649,660):22,(649,661):18,
 (828,836):11,(828,837):12,(828,838):17,
 (843,851):11,(843,852):12,(843,853):17,
 (858,866):11,(858,867):12,(858,868):17,(1071,1079):11,
 (873,881):11,(873,882):12,(873,883):17,
 (888,896):11,(888,897):12,(888,898):18,
 (903,911):11,(903,912):12,(903,913):18,
 (1071,1080):12,(1071,1081):13,(1071,1082):22,(1071,1083):18,
 (986,994):11,(986,995):12,(986,996):13,(986,997):22,(986,998):17,
 (1003,1011):11,(1003,1012):12,(1003,1013):13,(1003,1014):22,(1003,1015):17,
 (1020,1028):11,(1020,1029):12,(1020,1030):13,(1020,1031):22,(1020,1032):17,
 (1037,1045):11,(1037,1046):12,(1037,1047):13,(1037,1048):22,(1037,1049):18,
 (1054,1062):11,(1054,1063):12,(1054,1064):13,(1054,1065):22,(1054,1066):18,
 (1088,1096):11,(1088,1097):12,(1088,1098):13,(1088,1099):22,(1088,1100):18,
 (1105,1113):11,(1105,1114):12,(1105,1115):13,(1105,1116):22,(1105,1117):20,(1105,1118):18,
 (1123,1131):11,(1123,1132):12,(1123,1133):13,(1123,1134):22,(1123,1135):20,(1123,1136):18,
 (918,926):11,(918,927):12,(918,928):13,(918,929):22,(918,930):18,
 (935,943):11,(935,944):12,(935,945):13,(935,946):22,(935,947):18,
 (952,960):11,(952,961):12,(952,962):13,(952,963):22,(952,964):18,
 (969,977):11,(969,978):12,(969,979):13,(969,980):22,(969,981):18,
 (666,675):11,(666,676):12,(666,677):13,(666,678):21,(666,679):18,
 (684,693):11,(684,694):12,(684,695):13,(684,696):21,(684,697):18,
 (702,711):11,(702,712):12,(702,713):13,(702,714):21,(702,715):18,
 (720,729):11,(720,730):12,(720,731):13,(720,732):21,(720,733):18,
 (738,747):11,(738,748):12,(738,749):13,(738,750):21,(738,751):18,
 (756,765):11,(756,766):12,(756,767):13,(756,768):21,(756,769):18,
 (774,783):11,(774,784):12,(774,785):13,(774,786):21,(774,787):18,
 (792,801):11,(792,802):12,(792,803):13,(792,804):21,(792,805):18,
 (810,819):11,(810,820):12,(810,821):13,(810,822):21,(810,823):18,
 (1159,1168):23,(1159,1169):20,(1159,1170):21,(1159,1171):21,(1159,1172):18}
_NAMES=set(frame.SOURCE_MODULES)|set(source._NAMES)|{'xc_hole_source_order.py',Path(__file__).name}
_LOADED={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in sorted(_NAMES)}

def need(ok,message):
 if not ok:raise ValueError('SOURCE_HOLE_NATIVE_'+message)

def digest(x):return hashlib.sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode('utf8')).hexdigest()

def validate_chamfer_readback(contract,actual):
 """NX2412 canonicalizes UF1003 radians; retain the measured delta.

 Case162 wrote pi/4 and read0.7853981633974478, also read from source161.
 Only this angular slot permits1e-12 radians; lengths remain exact.
 """
 checks=[]
 for w in contract['writes']:
  if w.get('kind')=='uf_int':continue
  p=w['parameter'];value=actual[p];tolerance=1e-12 if p==1003 else 0.
  need(type(value) in (int,float) and math.isfinite(value) and
       abs(value-w['value'])<=tolerance,'CHAMFER_TOOL_READBACK')
  checks.append(dict(parameter=p,expected=w['value'],actual=value,
                     delta=value-w['value'],absolute_tolerance=tolerance))
 return checks


def source_drill_angle(degrees):
 """BDA10/BE578 uses the stored12606A0 double, including flat180 degrees.

 Keep its bits:180 maps just below pi, matching original138 UF1016 readback.
 """
 need(type(degrees) in (float,int) and math.isfinite(degrees) and 0<degrees<=180,'DRILL_ANGLE_SCOPE')
 return degrees*float.fromhex('0x1.1df46a2529d35p-6')


def capture_existing_tools(part,names):
 """Read qualified drills/flat endmills through public UF; no modification.

 Exact-name lookup uses the current work part's machine-tool root, as919F0.
 Unqualified existing names fail preflight rather than creating a duplicate.
 """
 import NXOpen as nx
 import NXOpen.CAM,NXOpen.UF
 session=nx.Session.GetSession();uf=nx.UF.UFSession.GetUFSession()
 import xc_part_source_native as coordinator
 need(session.Parts.Work==part and part.PartUnits==nx.BasePart.Units.Millimeters,'EXISTING_WORK_PART')
 names=sorted(set(names));groups=list(part.CAMSetup.CAMGroupCollection)
 root=part.CAMSetup.GetRoot(nx.CAM.CAMSetup.View.MachineTool);found={}
 for name in names:
  matches=[g for g in groups if g.Name==name]
  need(len(matches)<=1,'EXISTING_NAME_AMBIGUOUS')
  if not matches:continue
  tool=matches[0];tag=int(tool.Tag)
  need(type(tool).__name__=='Tool' and tool.OwningPart==part and
       int(uf.Ncgroup.AskObjectOfName(root.Tag,name))==tag and uf.Ncgroup.IsGroup(tool.Tag),'EXISTING_NAME_LOOKUP')
  family=list(uf.Cutter.AskTypeAndSubtype(tool.Tag));subtype=uf.Param.AskStrValue(tool.Tag,154)
  attributes=sorted([dict(title=a.Title,type=str(a.Type),value=a.StringValue,array=bool(a.Array),category=a.Category)
                     for a in tool.GetUserAttributes() if a is not None],key=lambda a:a['title'])
  need(family in ([2,0],[2,10],[1,1],[1,5]),'EXISTING_TOOL_CLASSIFICATION_UNQUALIFIED')
  indices=(1000,1001,1002,1005,1016,1034,1035,1049,1053) if family==[2,0] else (1000,1001,1002,1003,1004,1005,1034,1035,1049)
  if family==[2,10]:indices=(1000,1001,1002,1005,1012,1016,1034,1035,1049,1185)
  # Both C3 frame and C4 hole reuse must detect an intervening shape edit.
  if family==[1,5]:indices+=(7357,)
  tap=family==[2,0] and any(a['title']=='MS_TOOL_MS_TYPE_DEF_SYS_TYPE_NAME' and a['value']=='TAP' for a in attributes)
  ream=family==[2,0] and any(a['title']=='MS_TOOL_MS_TYPE_DEF_SYS_TYPE_NAME' and a['value']=='REAMER' for a in attributes)
  bore=family==[2,0] and any(a['title']=='MS_TOOL_MS_TYPE_DEF_SYS_TYPE_NAME' and a['value']=='BORING_BAR' for a in attributes)
  if tap:indices+=(1177,1003,1012,1184,1185)
  if ream:indices+=(1177,1003,1012,1184)
  if bore:indices+=(1012,)
  values={};unavailable={}
  for i in indices:
   try:values[str(i)]=uf.Param.AskDoubleValue(tool.Tag,i)
   except nx.NXException as exc:
    #6D06D initializes2C8 to0;BD406 ignoresUF failure. On qualified NX2412
    #flat mills1035 (X offset) can be invalid. Keep its error provenance,
    #rather than describing the initialization default as a measured value.
    if exc.ErrorCode!=1345036 or not (tap and i in (1003,1012,1184,1185) or ream and i in (1003,1012,1184) or bore and i==1012 or family in ([1,1],[1,5]) and i==1035):raise
    unavailable[str(i)]=exc.ErrorCode
  # Matching fallback and library-hit execution binding qualify these reads
  # separately: the latter also preserves known classification attributes.
  found[name]=dict(name=name,part_tag=int(part.Tag),tag=tag,family=family,subtype=subtype,attributes=attributes,
   doubles=values,
   integers={str(i):uf.Param.AskIntValue(tool.Tag,i) for i in ((1017,1038,1040,1041,1187) if family==[2,10] else (1017,1038,1040,1041))})
  found[name]['holder']=coordinator.capture_tool_holder(tool,session,uf)
  if unavailable:found[name]['unavailable_doubles']=unavailable
 out=dict(schema='xc.existing_tools.v2',part_tag=int(part.Tag),names=names,tools=found)
 out['sha256']=digest(out);return out


def matching_plan(part,analysis,selection_contract):
 preliminary=source.plan(analysis,selection_contract)
 names=source.existing_names(preliminary)
 if not names:return preliminary
 snapshot=capture_existing_tools(part,names)
 return source.plan(analysis,selection_contract,existing_snapshot=snapshot)


def validate_tool_names(part,tools):
 """Every permitted collision must be an authenticated existing tool."""
 reused={name:t['native_reuse'] for name,t in tools.items() if t.get('native_reuse')}
 fresh=capture_existing_tools(part,list(reused)) if reused else None
 need(not reused or fresh['tools']==reused,'EXISTING_TOOL_CHANGED')
 need(not any(g.Name in tools and g.Name not in reused for g in part.CAMSetup.CAMGroupCollection),
      'EXISTING_TOOL_POLICY_UNBOUND')
 return reused

def qualify_reused_template_subtypes(tools,specs):
 """Reject incompatible consumers during compilation, before native writes."""
 for name,tool in tools.items():
  reuse=tool.get('native_reuse')
  if not reuse:continue
  expected={(2,10):'THREAD_MILL',(2,0):'DRILLING_TOOL',(1,1):'MILL',(1,5):'CHAMFER_MILL'}.get(tuple(reuse['family']))
  if reuse['family']==[2,0] and any(a['title']=='MS_TOOL_MS_TYPE_DEF_SYS_TYPE_NAME' and a['value']=='TAP' for a in reuse.get('attributes',[])):expected='TAP'
  if reuse['family']==[2,0] and any(a['title']=='MS_TOOL_MS_TYPE_DEF_SYS_TYPE_NAME' and a['value']=='REAMER' for a in reuse.get('attributes',[])):expected='REAMER'
  if reuse['family']==[2,0] and any(a['title']=='MS_TOOL_MS_TYPE_DEF_SYS_TYPE_NAME' and a['value']=='BORING_BAR' for a in reuse.get('attributes',[])):expected='BORING_BAR'
  consumers=[s['tool_template_subtype'] for s in specs if s['tool_name']==name]
  need(expected is not None and bool(consumers) and all(x==expected for x in consumers),
       'EXISTING_TOOL_SUBTYPE')

def qualify_source_bytes(data):
 """Keep the fixed table, permitting bounded drill rules or12/13/22 names.

 All rows, block geometry, headers and other fields must equal the pinned
 baseline. A rule edit gives a new source identity sealed by the normal fresh
 selection/plan contract; it never adopts the baseline SHA for edited bytes.
 """
 sha=hashlib.sha256(data).hexdigest()
 if sha==CSV_SHA:return sha
 base=source.adapter.strategy.SOURCE.read_bytes()
 need(hashlib.sha256(base).hexdigest()==CSV_SHA,'REFERENCE_TABLE_CHANGED')
 a=base.splitlines();b=data.splitlines();need(len(a)==len(b),'TABLE_VARIANT_UNQUALIFIED')
 allowed={line:kind for (_,line),kind in QUALIFIED_ROWS.items() if kind in (12,13,22) or kind==19 and line==49 or kind==21 and line==732 or kind==11 and line in (44,711,729,866,1079) or kind in (17,18) and line in (715,733,868,1083)}
 for line,(before,after) in enumerate(zip(a,b),1):
  if before==after:continue
  if line==40:
   need(before==b'19.95,20,0,0,36,,' and after==b'19.95,20,0,0,0,,','BORE_COLOR_VARIANT_UNQUALIFIED')
   continue
  need(line in allowed,'TABLE_VARIANT_UNQUALIFIED')
  x=next(csv.reader([before.decode('gb18030')],strict=True));y=next(csv.reader([after.decode('gb18030')],strict=True))
  if line==1081 and len(y)==19 and y[3]=='23':
   #Source284 uses shipped1168;289 only changes its early length filter.
   cavity=next(csv.reader([a[1167].decode('gb18030')],strict=True))
   need(y[7] in ('','[H:1000]'),'CAVITY23_TABLE_VARIANT_UNQUALIFIED');cavity[7]=y[7]
   need(y==cavity,'CAVITY23_TABLE_VARIANT_UNQUALIFIED');continue
  if line==1082 and len(y)==19 and y[3]=='20':
   #Source272 substitutes the shipped face-floor definition1117 unchanged,
   #apart from its automatic tool name and source279's early length rejection.
   face_floor=next(csv.reader([a[1116].decode('gb18030')],strict=True));face_floor[5]='{自动}'
   need(y[7] in ('','[H:1000]'),'FACE20_TABLE_VARIANT_UNQUALIFIED');face_floor[7]=y[7]
   need(y==face_floor,'FACE20_TABLE_VARIANT_UNQUALIFIED');continue
  if line==868 and len(y)==19 and y[3]=='27':
   need(y[5]=='{自动}' and y[4]=='0','COUNTERSINK_TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7]);x[0]='钻埋头';x[3]='27';x[5]=y[5];x[7]=y[7]
   need(y==x,'COUNTERSINK_TABLE_VARIANT_UNQUALIFIED');continue
  if line==1080 and len(y)==19 and y[3]=='16':
   thread=next(csv.reader([a[102].decode('gb18030')],strict=True))
   need(y[5]=='{自动}' and y[4]=='0','THREAD_TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7]);thread[5]=y[5];thread[7]=y[7]
   need(y==thread,'THREAD_TABLE_VARIANT_UNQUALIFIED');continue
  if line==867 and len(y)==19 and y[3]=='14':
   ream=next(csv.reader([a[216].decode('gb18030')],strict=True))
   need(y[5]=='{自动}' and y[4]=='0','REAM_TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7]);ream[0]='铰孔';ream[2]='REAMING';ream[3]='14';ream[4]='0';ream[5]=y[5];ream[7]=y[7]
   need(y==ream,'REAM_TABLE_VARIANT_UNQUALIFIED');continue
  if line==867 and len(y)==19 and y[3]=='15':
   # Source192 substitutes shipped tap row217; retain its other fields.
   tap=next(csv.reader([a[216].decode('gb18030')],strict=True))
   need(y[5]=='{自动}' and y[4]=='0','TAP_TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7]);tap[4]='0';tap[5]=y[5];tap[7]=y[7]
   need(y==tap,'TAP_TABLE_VARIANT_UNQUALIFIED');continue
  need(len(x)==len(y)==19 and (allowed[line] in (11,13,17,18,19,21,22) or x[5] in ('{自动}','{自动平钻}')),'TABLE_VARIANT_UNQUALIFIED')
  if allowed[line]==11:
   need(x[5]=='ZXZ' and y[5]=='{自动}','POINT_TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7]);y[5]=x[5];y[7]=x[7]
  elif allowed[line] in (17,18):
   need(x[5]=='D10-90' and y[5]=='{自动}','CHAMFER_TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7]);y[5]=x[5];y[7]=x[7]
  elif allowed[line] in (13,21,22) and y[5]=='{自动}':
   need(line in (46,47,713,731,732,1081,1082),'MILL_TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7],keys=('D','R','H'));y[5]=x[5];y[7]=x[7]
  elif allowed[line]==19:
   need(x[5]=='TD-20' and y[5]=='{自动}' and y[4]=='0','BORE_TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7]);y[5]=x[5];y[7]=x[7]
  elif allowed[line]==12 and x[5] in ('{自动}','{自动平钻}') and y[5] in ('{自动}','{自动平钻}'):
   #1423C0 exact automatic markers; source138 proves flat default creation.
   source.auto_tool.rule_bounds(y[7]);y[5]=x[5];y[7]=x[7]
  elif y[5]!=x[5]:
   #14251C..1425E3 exact-name library lookup followed by current-NX fallback.
   #Bound names and retain original rules; tool family and native reuse are
   #independently qualified by matching/capture.
   need(bool(y[5]) and len(y[5].encode('gb18030'))<=128 and
        not any(ord(c)<32 or c in '{}\\/' for c in y[5]) and
        y[5].lower()!='none' and y[7]==x[7],'NAMED_TABLE_VARIANT_UNQUALIFIED')
   y[5]=x[5]
  else:
   need(allowed[line]==12,'TABLE_VARIANT_UNQUALIFIED')
   source.auto_tool.rule_bounds(y[7]);y[7]=x[7]
  need(x==y,'TABLE_VARIANT_UNQUALIFIED')
 return sha

def _append_floor_face_boundary(op,face,session):
 """Source92920's documented NX2412 planar-face boundary, qualified by278."""
 import ctypes as C
 class Boundary(C.Structure):
  _fields_=[('boundary_type',C.c_int),('plane_type',C.c_int),('origin',C.c_double*3),
   ('matrix',C.c_double*9),('material_side',C.c_int),('ignore_holes',C.c_int),
   ('ignore_islands',C.c_int),('ignore_chamfers',C.c_int),('app_data',C.c_void_p)]
 need(C.sizeof(Boundary)==128 and Boundary.app_data.offset==120,'FACE_BOUNDARY_ABI')
 path=Path(session.GetEnvironmentVariableValue('UGII_BASE_DIR'))/'NXBIN/libufun_cam.dll'
 need(hashlib.sha256(path.read_bytes()).hexdigest()=='8d83e0f99c7e16edcaa6c9028dcf7ad1b896c396eb00a835feef598d4e513cd8','FACE_BOUNDARY_LIBRARY')
 dll=C.CDLL(str(path));fn=dll.UF_CAMBND_append_bnd_from_face
 fn.argtypes=[C.c_uint32,C.c_int,C.c_uint32,C.POINTER(Boundary)];fn.restype=C.c_int
 b=Boundary();b.boundary_type=0;b.plane_type=1;b.origin[:]=[0.]*3
 b.matrix[:]=[1.,0.,0.,0.,1.,0.,0.,0.,1.];b.material_side=1;b.ignore_holes=1
 status=fn(int(op.Tag),1,int(face.Tag),C.byref(b))
 need(status==0,'FACE_BOUNDARY_API_'+str(status))


def top_edge(analysis,index,*,segment_index=0,bottom_edge=False):
 """Reuse analytic-cylinder qualification and require its unique circular top."""
 source.adapter.matching.feature_from_analysis(analysis,index)
 h=source.adapter.matching.normalized_hole(analysis,index);s=h['segments'][segment_index];tag=s['face_tag'];face=next(f for f in analysis['faces'] if f['tag']==tag)
 z=s['bottom_z'] if bottom_edge else s['top_z']
 candidates=[]
 for e in analysis['edges']:
  if e['tag'] not in face['edge_tags']:continue
  need(e['body_tag']==analysis['body_tag'] and tag in e['face_tags'],'EDGE_OWNER')
  if e.get('circular') and all(abs(v[2]-z)<1e-7 for v in e['vertices']):
   # A complete circular edge may have one coincident endpoint pair.
   need(bool(e['vertices']) and len(e['face_tags'])==2,'TOP_EDGE_TOPOLOGY')
   candidates.append(e['tag'])
 need(len(candidates)==1,'TOP_EDGE_UNIQUE')
 return dict(hole_index=index,face_tag=tag,edge_tag=candidates[0],body_tag=analysis['body_tag'],
  center=[h['center'][0],h['center'][1],s['top_z']],entry_z=s['top_z'],bottom_z=s['bottom_z'],
  diameter=s['diameter'],termination=h['termination'],**(dict(segment_index=segment_index+1,edge_z=z,start_surface_z=h['entry_z']) if len(h['segments'])>1 else {}))

def row_geometry(analysis,index,fields):
 h=source.adapter.matching.normalized_hole(analysis,index)
 if h.get('conical_bottom'):
  #Source373's named segment1 taps use the single cylinder top circle.
  #The compiler separately restricts their source profile and118-degree tip.
  named_tap=(fields['process_type']==15 and fields['hole_segment']==1 and
       fields.get('tool_name') in ('M2','M2.5','M3','M4','M5','M6','M8','M10','M12','M14','M16'))
  need(fields['process_type'] in (11,12,13,17,18,22) and fields['hole_segment']==0 or named_tap,'CONICAL_BOTTOM_ROW_UNQUALIFIED')
  #351 proves13/22 only for the delivered large-hole profiles. Keep the
  #older small conical geometry rejection even before row qualification.
  if fields['process_type'] in (13,22):
   need(any(lo<=h['segments'][0]['diameter']<=hi for lo,hi in [(14.1,16.05),(16.1,20.),(20.05,30.),(30.05,50.)]),
        'CONICAL_BOTTOM_MILL_DIAMETER_UNQUALIFIED')
  g=top_edge(analysis,index);g['conical_bottom']=copy.deepcopy(h['conical_bottom']);return g
 if h.get('conical_entry'):
  need(fields['process_type'] in (11,14,27) and fields['hole_segment']==0,'CONICAL_ROW_UNQUALIFIED')
  g=top_edge(analysis,index);cone=h['conical_entry'];g['conical_entry']=copy.deepcopy(cone)
  # Source220 saved PTP entities bind the large cone edge for11/14/27.
  #144240 start14 independently projects to the cylinder segment's top.
  # Conflating that plane with the bound edge gave the retained221 counterexample.
  g.update(cylinder_face_tag=g['face_tag'],face_tag=cone['face_tag'],edge_tag=cone['large_edge_tag'],
      center=copy.deepcopy(cone['large_center']),entry_z=cone['large_center'][2],
      start_surface_z=h['segments'][0]['top_z'])
  if fields['process_type']==27:g['countersink_diameter']=cone['large_diameter']
  return g
 if fields['process_type']==27:
  need(h['kind']=='through' and len(h['segments'])==1,'COUNTERSINK_NO_CONE_SCOPE')
  g=top_edge(analysis,index)
  need(g['diameter']==6. and g['entry_z']==8. and g['bottom_z']==0.,'COUNTERSINK_NO_CONE_SCOPE')
  g['source_geometry_rejected']='137b88_A0_zero';return g
 if len(h['segments'])==1:
  g=top_edge(analysis,index,bottom_edge=fields['process_type'] in (20,23))
  if fields['process_type'] in (20,23):
   g['binding_edge_z']=g['bottom_z']
   edge=next(e for e in analysis['edges'] if e['tag']==g['edge_tag'])
   faces=[f for f in analysis['faces'] if f['tag'] in edge['face_tags'] and f['uf_type']==22]
   need(len(faces)==1,'FACE20_FLOOR_FACE')
   floor=faces[0]
   need(floor['edge_tags']==[g['edge_tag']] and all(abs(floor['bounds'][i]-g['bottom_z'])<1e-7 for i in (2,5)) and
        all(abs(floor['normal'][i]-[0.,0.,1.][i])<1e-7 for i in range(3)),'FACE20_FLOOR_FACE')
   g['floor_face_tag']=floor['tag']
   if fields['process_type']==23:g['cut_area_face_tags']=[g['face_tag'],floor['tag']]
  return g
 kind=fields['process_type'];segment=fields['hole_segment']
 need(h['kind']=='stepped_through' and len(h['segments'])==2,'MULTISEG_GEOMETRY_UNQUALIFIED')
 need((kind,segment) in ((11,0),(12,0),(13,1),(20,1),(21,1),(21,2),(23,1),(18,0)),'MULTISEG_ROW_UNQUALIFIED')
 g=top_edge(analysis,index,segment_index=1 if kind==12 or kind==21 and segment==2 else 0,bottom_edge=kind in (20,21,23))
 if kind in (20,23):
  # Source295 selects the annular shoulder with its outer lower circle.
  # The inner upper circle belongs to the same floor, not a flat blind disk.
  outer=next(e for e in analysis['edges'] if e['tag']==g['edge_tag'])
  inner=top_edge(analysis,index,segment_index=1)
  floors=[f for f in analysis['faces'] if f['tag'] in outer['face_tags'] and f['uf_type']==22]
  need(len(floors)==1,'MULTISEG_FLOOR_FACE');floor=floors[0]
  need(set(floor['edge_tags'])=={g['edge_tag'],inner['edge_tag']} and
       all(abs(floor['bounds'][i]-g['bottom_z'])<1e-7 for i in (2,5)) and
       all(abs(floor['normal'][i]-[0.,0.,1.][i])<1e-7 for i in range(3)),'MULTISEG_FLOOR_FACE')
  g.update(floor_face_tag=floor['tag'],floor_edge_tags=list(floor['edge_tags']),binding_edge_z=g['bottom_z'])
  if kind==23:g['cut_area_face_tags']=[g['face_tag'],floor['tag']]
 if kind==12:
  # Saved original88/234/236 PTP geometry uses the upper entry circle.
  # Retain the lower segment's diameter/depth and the independent start plane;
  # selecting the lower circle produced identical CLSF but different saved refs.
  entry=top_edge(analysis,index)
  g.update(cylinder_face_tag=g['face_tag'],face_tag=entry['face_tag'],edge_tag=entry['edge_tag'],
           edge_z=entry['edge_z'],binding_segment_index=1)
 return g

def equal_stepped_geometry(members):
 """Selected segment of identical qualified through counterbores only."""
 keys=('segment_index','diameter','entry_z','bottom_z','edge_z','start_surface_z')
 return (bool(members) and all(g['termination']=='through' and 'segment_index' in g for g in members) and
         all(all(g[k]==members[0][k] for k in keys) for g in members) and
         len({g['hole_index'] for g in members})==len({g['face_tag'] for g in members})==len({g['edge_tag'] for g in members})==len(members))

def common_flat_floor_geometry(members):
 """139AD0 owner+52D=1 collects source356's two planar floor faces."""
 return (bool(members) and all(g.get('termination')=='blind' and 'segment_index' not in g and
     not g.get('conical_bottom') and all(type(g.get(k)) in (int,float) and math.isfinite(g[k])
     for k in ('diameter','entry_z','bottom_z','binding_edge_z')) and g['diameter']>0 and
     g['entry_z']>g['bottom_z']==g['binding_edge_z'] and
     type(g.get('floor_face_tag')) is int and g['floor_face_tag']>0 for g in members) and
     len({g['entry_z'] for g in members})==len({g['bottom_z'] for g in members})==1 and
     all(len({g[k] for g in members})==len(members) for k in
         ('hole_index','face_tag','edge_tag','floor_face_tag')))

def shipped_precision_geometry(members):
 """Source378: D20/D30 top8, flat floor4 or through bottom0.

 The caller must additionally prove the shipped profile. No cone, selected
 segment, duplicate member or unobserved depth is admitted by this predicate.
 """
 return (bool(members) and len(members)<=4 and
  all('segment_index' not in g and not g.get('conical_bottom') and not g.get('conical_entry') and
      all(type(g.get(k)) in (int,float) and math.isfinite(g[k]) for k in ('diameter','entry_z','bottom_z')) and
      g['entry_z']==8. and g['diameter'] in (20.,30.) and
      (g['termination'],g['bottom_z']) in (('through',0.),('blind',4.)) for g in members) and
  all(len({g[k] for g in members})==len(members) for k in ('hole_index','face_tag','edge_tag')))


def qualify_group_geometry(kind,members,*,shared_drill_diameter=None,allow_shipped_conical_tap=False,allow_shipped_precision=False):
 need(1<=len(members)<=32,'GROUP_GEOMETRY_UNQUALIFIED')
 conical=False
 if any(g.get('conical_bottom') for g in members):
  # Source317 binds all three equal conical blinds to one11/12/17 operation.
  # Source346 also merges five different diameters for11, with a common
  # cylindrical top/bottom and118-degree tips.17/18 still partition by D.
  first=members[0];c=first.get('conical_bottom')
  conical=(bool(c) and all(g.get('conical_bottom') and g['termination']=='blind' and
       all(g[k]==first[k] for k in ('diameter','entry_z','bottom_z')) and
       all(g['conical_bottom'][k]==c[k] for k in ('depth','junction_z','included_angle_degrees')) and
       g['conical_bottom']['apex'][2]==c['apex'][2] for g in members) and
       len({g['hole_index'] for g in members})==len({g['face_tag'] for g in members})==
       len({g['edge_tag'] for g in members})==len({g['conical_bottom']['face_tag'] for g in members})==len(members))
  mixed_conical=(bool(c) and len({g['diameter'] for g in members})==len(members) and
       all(abs(g['diameter']-other['diameter'])>.01 for i,g in enumerate(members) for other in members[i+1:]) and
       all(g.get('conical_bottom') and g['termination']=='blind' and
           all(g[k]==first[k] for k in ('entry_z','bottom_z')) and
           abs(g['conical_bottom']['included_angle_degrees']-118.)<1e-8 and
           g['conical_bottom']['junction_z']==g['bottom_z'] and
           abs(g['conical_bottom']['depth']-g['diameter']/2/math.tan(math.radians(59.)))<1e-8 and
           abs(g['conical_bottom']['apex'][2]+g['conical_bottom']['depth']-g['bottom_z'])<1e-8 for g in members) and
       len({g['hole_index'] for g in members})==len({g['face_tag'] for g in members})==
       len({g['edge_tag'] for g in members})==len({g['conical_bottom']['face_tag'] for g in members})==len(members))
  # Source351: named DR14.0 also collects all four distinct conical bores,
  # with common cylindrical limits. The drill cannot exceed any bore D.
  shared_conical=(kind==12 and mixed_conical and type(shared_drill_diameter) in (int,float) and
       math.isfinite(shared_drill_diameter) and shared_drill_diameter>0 and
       all(g['diameter']>=shared_drill_diameter for g in members))
  conical=conical or kind==11 and mixed_conical or shared_conical
  need(conical and (kind in (11,12,17) or kind in (13,18,22) and len(members)==1 or kind==15 and allow_shipped_conical_tap and mixed_conical and len(members)==1),'CONICAL_BOTTOM_GROUP_UNQUALIFIED')
 if kind==27:need(len(members)==1 and (members[0].get('conical_entry') or members[0].get('source_geometry_rejected')) and members[0]['termination']=='through','COUNTERSINK_GROUP_UNQUALIFIED')
 if kind in (14,15):need(len(members)==1 and (members[0]['termination']=='through' or kind==15 and allow_shipped_conical_tap and conical and members[0]['termination']=='blind') and 'segment_index' not in members[0],'TAP_GEOMETRY_UNQUALIFIED')
 precision=allow_shipped_precision and shipped_precision_geometry(members)
 if kind==19:need(len(members)==1 and members[0]['termination']=='through' and 'segment_index' not in members[0] or
       precision and len(members)<=2 and len({g['diameter'] for g in members})==1,'BORE_GEOMETRY_UNQUALIFIED')
 flat_floors=kind==20 and common_flat_floor_geometry(members)
 if kind in (20,23):need(flat_floors or len(members)==1 and (members[0]['termination']=='blind' and 'segment_index' not in members[0] or
       members[0]['termination']=='through' and members[0].get('segment_index')==1 and len(members[0].get('floor_edge_tags',[]))==2),
       'FACE20_GEOMETRY_UNQUALIFIED' if kind==20 else 'CAVITY23_GEOMETRY_UNQUALIFIED')
 near_through=({g['termination'] for g in members}=={'through'} and
                    all(type(g.get('bottom_z')) in (int,float) and math.isfinite(g['bottom_z']) for g in members) and
                    len({g['bottom_z'] for g in members})==1 and
                    all(type(g['diameter']) in (int,float) and math.isfinite(g['diameter']) and
                        0<=g['diameter']-members[0]['diameter']<=.01 for g in members) and
                    len({g['entry_z'] for g in members})==1)
 point_group=(kind==11 and {g['termination'] for g in members}<={'through','blind'} and
                all(type(g['diameter']) in (int,float) and math.isfinite(g['diameter']) and g['diameter']>0 for g in members) and
                all(type(g.get('bottom_z')) in (int,float) and math.isfinite(g['bottom_z']) for g in members) and
                len({g['entry_z'] for g in members})==1)
 near_blind=({g['termination'] for g in members}=={'blind'} and
                  all(type(g.get('bottom_z')) in (int,float) and math.isfinite(g['bottom_z']) for g in members) and
                  all(type(g['diameter']) in (int,float) and math.isfinite(g['diameter']) and g['diameter']>0 and math.isfinite(g['entry_z']) for g in members) and
                  all(0<=g['diameter']-members[0]['diameter']<=.01 for g in members) and
                  len({g['entry_z'] for g in members})==len({g['bottom_z'] for g in members})==1)
 blind_common_top=({g['termination'] for g in members}=={'blind'} and
                  all(type(g.get('bottom_z')) in (int,float) and math.isfinite(g['bottom_z']) and math.isfinite(g['diameter']) and g['diameter']>0 for g in members) and
                  len({g['diameter'] for g in members})==len({g['entry_z'] for g in members})==1)
 stepped=equal_stepped_geometry(members)
 #12E890 creates one450 operation for the compatible row group. With the
 #observed normal R1 owner+52D=1,12F190 collects every physical member,
 #without re-partitioning by bore diameter. Admit the proven shared-auto
 #case and source337's shared named DR14.0: single through cylinders,
 #common planar limits, and one
 #identical derived drill no wider than any selected bore. Source356 also
 #binds four distinct flat-bottom bores to the named DR14.0.
 shared_cylinders=(kind==12 and type(shared_drill_diameter) in (int,float) and
                 math.isfinite(shared_drill_diameter) and shared_drill_diameter>0 and
                 len({g['termination'] for g in members})==1 and
                 all((g['termination']=='through' or g['termination']=='blind' and not g.get('conical_bottom')) and 'segment_index' not in g and
                     type(g['diameter']) in (int,float) and math.isfinite(g['diameter']) and
                     g['diameter']>=shared_drill_diameter and
                     all(type(g.get(k)) in (int,float) and math.isfinite(g[k]) for k in ('entry_z','bottom_z')) for g in members) and
                 len({g['entry_z'] for g in members})==len({g['bottom_z'] for g in members})==1 and
                 all(len({g[k] for g in members})==len(members) for k in ('hole_index','face_tag','edge_tag')))
 precision_drill=precision and kind==12 and shared_drill_diameter==14.
 if len(members)>2:need(conical and kind in (11,12,17) or near_through and kind in (11,12,17) or point_group or shared_cylinders or precision_drill or near_blind and kind in (12,13,18,22) or blind_common_top and kind in (12,18) or stepped and kind in (12,13,18,21) or flat_floors,'GROUP_GEOMETRY_UNQUALIFIED')
 if len(members)>1 and kind in (13,22):need(near_blind or kind==13 and stepped,'GROUP_GEOMETRY_UNQUALIFIED')
 if len(members)>1 and kind in (12,17,18):
  through_pair=kind in (12,17) and near_through
  blind_group=kind in (12,18) and (blind_common_top or near_blind)
  cross_family=(kind in (12,18) and {g['termination'] for g in members}=={'through','blind'} and
                len({g['diameter'] for g in members})==1 and len({g['entry_z'] for g in members})==1)
  need(conical and kind in (12,17) or through_pair or shared_cylinders or precision_drill or blind_group or cross_family or kind==18 and stepped,
       'MERGED_GROUP_REQUIRES_EQUAL_D_AND_TOP_CROSS_FAMILY')

def compile_batch(prepared,ordered,context_plan,*,name_prefix):
 for n,h in _LOADED.items():need(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h,'MODULE_CHANGED_RELOAD:'+n)
 a=context_plan['analysis'];frame._assert_contract(context_plan);order.assert_current(ordered,prepared,a)
 table_sha=qualify_source_bytes(source.adapter.sources(prepared['selection_contract'])['source_bytes'])
 need(ordered['tree_order'] is not None,'AUTOMATIC_TREE_REQUIRED')
 need(isinstance(name_prefix,str) and name_prefix.isascii() and 0<len(name_prefix)<=40 and all(x.isalnum() or x=='_' for x in name_prefix),'NAME_PREFIX')
 byid={str(h['hole_index'])+':'+s['id']:s for h in prepared['holes'] for s in h['steps']}
 rows={r['id']:r for r in ordered['rows']}
 cluster_members={h['hole_index']:h['geometry_hole_indices'] for h in prepared['holes']}
 geometries={i:top_edge(a,i) for indices in cluster_members.values() for i in indices}
 def precision_group(group):
  return all(int(byid[key]['id'].split(':')[1]) in (18,36,54,72) for key in group['members'])
 tools={};specs=[];execution_groups=[]
 for group in ordered['groups']:
  if group['process_type'] in (13,21) and len(group['members'])>1:
   selected=[geometries[cluster_members[rows[key]['hole_index']][0]] for key in group['members']]
   if all('segment_index' in g for g in selected):
    lower=[a['holes'][g['hole_index']-1]['segments'][1]['diameter'] for g in selected]
    equal_upper=equal_stepped_geometry(selected) and all(abs(x-y)>.01 for i,x in enumerate(lower) for y in lower[i+1:])
    distinct_upper=(all(g['termination']=='through' and g['segment_index']==1 for g in selected) and
       len({g['entry_z'] for g in selected})==1 and
       len({g['hole_index'] for g in selected})==len({g['face_tag'] for g in selected})==len({g['edge_tag'] for g in selected})==len(selected) and
       all(abs(x['diameter']-y['diameter'])>.01 for i,x in enumerate(selected) for y in selected[i+1:]))
    need(equal_upper or distinct_upper,
         'STEPPED_MILL_SECONDARY_GEOMETRY_UNQUALIFIED')
    #Normal R1 initializes owner+4D9=0 (7679A->73240+91). After the
    #1301C0 compatibility grouping,1305C5 therefore selects130D1B: create
    #one13 operation per source feature, retaining all physical members.
    #21 independently collects one selected-segment list per source feature
    #(13AE80..13B241). Different lower bores establish feature identity;
    #they are not a secondary13 comparison of the equal upper segments.
    #Source332 also keeps separate upper cylinders of different D/depth when
    #CM10,PD16 orEM10 is shared across feature rows. Same entry plane and
    #unambiguously distinct upper diameters are qualified; nondefault4D9,
    #near diameters and other mixed comparisons remain open.
    for key in group['members']:
     sub=copy.deepcopy(group);sub.update(representative=key,members=[key],native_regroup_source='1305C5/130D1B..130F8C owner+4D9=0' if group['process_type']==13 else '13AE80..13B241 per-source-feature selected segments')
     execution_groups.append(sub)
    continue
  if group['process_type'] in (13,22) and len(group['members'])>1:
   #Normal R1 owner+4D9=0 keeps13 per source feature even if the earlier
   #1301E1..1302BD geometric compatibility test would merge these features.
   #13BC50..13C023 builds one segment-list per source feature for side milling.
   #The bounded admitted case has identical D and common planar entry but
   #distinct flat floors: preserve each source feature and its own depth.
   reps=[geometries[cluster_members[rows[key]['hole_index']][0]] for key in group['members']]
   entries=[tuple(a['holes'][g['hole_index']-1]['entry_face_tags']) for g in reps]
   faces={f['tag']:f for f in a['faces']}
   blind_split=({g['termination'] for g in reps}=={'blind'} and
        len({g['diameter'] for g in reps})==len({g['entry_z'] for g in reps})==1 and
        len(set(entries))==1 and len(entries[0])==1 and faces[entries[0][0]]['uf_type']==22 and
        all(abs(x['bottom_z']-y['bottom_z'])>.01 for i,x in enumerate(reps) for y in reps[i+1:]))
   #Source337: shared EM10 keeps D25 and D40 as separate side-milling
   #operations. 13BC50..13C023 builds one list for each source feature.
   #Source351 shares EM10 across distinct conical bores with the same limits;
   #the per-source-feature loop still creates one22 operation for each bore.
   #Source356 proves distinct flat bores sharing13 and22 tools as well.
   common_cylinder_split=((group['process_type']==22 or all(g['termination']=='blind' and not source.adapter.matching.normalized_hole(a,g['hole_index']).get('conical_bottom') for g in reps)) and
        all('segment_index' not in g and g['termination'] in ('through','blind') for g in reps) and
        len({g['termination'] for g in reps})==1 and
        len({g['entry_z'] for g in reps})==len({g['bottom_z'] for g in reps})==1 and
        len(set(entries))==1 and len(entries[0])==1 and faces[entries[0][0]]['uf_type']==22 and
        len({g['hole_index'] for g in reps})==len({g['face_tag'] for g in reps})==len(reps) and
        all(abs(x['diameter']-y['diameter'])>.01 for i,x in enumerate(reps) for y in reps[i+1:]))
   #Source378 retains four feature operations across mixed family11/15.
   precision_split=precision_group(group) and shipped_precision_geometry(reps)
   need(blind_split or common_cylinder_split or precision_split,
        'BLIND_MILL_SECONDARY_GEOMETRY_UNQUALIFIED')
   for key in group['members']:
    sub=copy.deepcopy(group);sub.update(representative=key,members=[key],native_regroup_source='1305C5/130D1B..130F8C owner+4D9=0' if group['process_type']==13 else '13BC50..13C023 per-source-feature segments')
    execution_groups.append(sub)
   continue
  chamfer_multiseg=(group['process_type']==18 and any(len(a['holes'][rows[key]['hole_index']-1]['segments'])>1 for key in group['members']))
  chamfer_through=(group['process_type']==18 and all(a['holes'][rows[key]['hole_index']-1]['kind']=='through' and
       len(a['holes'][rows[key]['hole_index']-1]['segments'])==1 for key in group['members']))
  chamfer_flat=(group['process_type'] in (17,18) and
       len({a['holes'][rows[key]['hole_index']-1]['segments'][0]['bottom_z'] for key in group['members']})==1 and all(a['holes'][rows[key]['hole_index']-1]['kind']=='blind' and
       len(a['holes'][rows[key]['hole_index']-1]['segments'])==1 and not source.adapter.matching.normalized_hole(a,rows[key]['hole_index']).get('conical_bottom') for key in group['members']))
  chamfer_conical=(group['process_type'] in (17,18) and all(
       source.adapter.matching.normalized_hole(a,rows[key]['hole_index']).get('conical_bottom') for key in group['members']))
  chamfer_precision=(group['process_type']==18 and precision_group(group) and
       shipped_precision_geometry([geometries[cluster_members[rows[key]['hole_index']][0]] for key in group['members']]))
  if (group['process_type']!=17 and not (chamfer_multiseg or chamfer_through or chamfer_conical or chamfer_flat or chamfer_precision)) or len(group['members'])==1:
   execution_groups.append(group);continue
  #134DF0 re-groups the146420-compatible rows by selected segment geometry.
  # Source346 extends the same D/d0/a4 partition to118-degree conical blinds.
  # These bounded cases have common planar cylindrical top/bottom;
  # other d0/a4 contact-plane cases remain unqualified. D comparison is <.01.
  reps={key:geometries[cluster_members[rows[key]['hole_index']][0]] for key in group['members']}
  entry_sets=[tuple(a['holes'][g['hole_index']-1]['entry_face_tags']) for g in reps.values()]
  faces_by_tag={face['tag']:face for face in a['faces']}
  need((chamfer_multiseg or chamfer_conical or chamfer_flat or chamfer_precision or {g['termination'] for g in reps.values()}=={'through'}) and
       len({g['entry_z'] for g in reps.values()})==1 and (chamfer_multiseg or chamfer_precision or len({g['bottom_z'] for g in reps.values()})==1) and
       len(set(entry_sets))==1 and len(entry_sets[0])==1 and
       faces_by_tag[entry_sets[0][0]]['uf_type']==22,
       'CHAMFER_SECONDARY_GEOMETRY_UNQUALIFIED')
  subgroups=[]
  for key in group['members']:
   sub=next((g for g in subgroups if abs(reps[g['representative']]['diameter']-reps[key]['diameter'])<.01),None)
   if sub is None:
    sub=copy.deepcopy(group);sub.update(representative=key,members=[],native_regroup_source='136220/1364B0..13652E' if group['process_type']==18 else '134DF0/1350A0..13513D');subgroups.append(sub)
   sub['members'].append(key)
  execution_groups.extend(subgroups)
 for group in execution_groups:
  step=byid[group['representative']];kind=step['process_type'];f=order.values(source.effective_row_fields(step));tool=step['selected_tool']
  for key in group['members']:
   member=byid[key];bits=member['id'].split(':')
   need(len(bits)==3 and bits[0]==table_sha and (QUALIFIED_ROWS.get(tuple(map(int,bits[1:])))==kind or kind in (14,15) and tuple(map(int,bits[1:]))==(858,867) or kind==16 and tuple(map(int,bits[1:]))==(1071,1080) or kind==20 and tuple(map(int,bits[1:]))==(1071,1082) or kind==23 and tuple(map(int,bits[1:]))==(1071,1081) or kind==27 and tuple(map(int,bits[1:]))==(858,868)),'ROW_NOT_QUALIFIED')
   need(member['selected_tool']==tool,'GROUP_TOOL_CONFLICT')
  automatic_mill=kind in (13,20,21,22,23) and step['tool_decision'].get('mode')=='143195_first_eligible_after1467B0_flat_mill'
  shipped_multi=step['id'].split(':')[1]=='1159'
  if shipped_multi:
   need(f['template']=='ms_cam_hole' and tool is not None,'SHIPPED_MULTI_TEMPLATE_TOOL')
   for key,value in step['source_fields']['fields'].items():
    if value['action']=='write':f[key]=value['value']
  need((f['hole_segment']==0 or (kind in (13,15,21) or automatic_mill) and f['hole_segment']==1 or
        shipped_multi and kind==21 and f['hole_segment']==2) and f['template']==('ms_cam_hole' if kind==23 or shipped_multi else 'ms_cam_hole9'),'SEGMENT_OR_TEMPLATE')
  need((f['spindle_rpm']>0 or (kind==16 or shipped_multi and kind==18) and f['spindle_rpm']==0.) and
       (f['cut_feed']>0 or shipped_multi and kind==18 and f['cut_feed']==0.),'LITERAL_FEEDS_REQUIRED')
  if kind==12 and '{自动' not in f['tool_name']:
   rec=tool.get('runtime_record') or tool.get('effective_record') or tool.get('original_record')
   need(rec is not None and [x['value'] for x in rec['integers_a'][:3]]==[0,2,0],
        'NAMED_DRILL_FAMILY_UNQUALIFIED')
  if tool and tool.get('native_reuse') and kind in (13,20,21,22,23):
   rec=tool.get('runtime_record') or tool.get('effective_record') or tool.get('original_record')
   need([x['value'] for x in rec['integers_a'][:3]] in ([101,1,1],[103,1,1]),
        'NAMED_MILL_FAMILY_UNQUALIFIED')
  members=[row_geometry(a,i,f) for key in group['members'] for i in cluster_members[rows[key]['hole_index']]]
  if kind==21:need(equal_stepped_geometry(members),'PLANAR21_SCOPE')
  shared_auto=(kind==12 and f['hole_segment']==0 and len(group['members'])>1 and
               all(byid[key]['tool_decision'].get('adaptation') for key in group['members']))
  shared_named=(kind==12 and f['hole_segment']==0 and len(group['members'])>1 and tool is not None and
       '{自动' not in f['tool_name'] and f['tool_name']==tool['name'] and
       all(byid[key]['source_row']['fields']['tool_name']==tool['name'] for key in group['members']))
  #Source373: shipped named taps bind one118-degree conical blind each.
  #Keep14, flat blinds, automatic/unproven15 and multi-member taps closed.
  shipped_conical_tap=(kind==15 and int(step['id'].split(':')[1]) in
       (317,333,349,365,381,397,413,429,445,461,477) and f['hole_segment']==1 and
       f['tool_name'] in ('M2','M2.5','M3','M4','M5','M6','M8','M10','M12','M14','M16') and
       tool is not None and tool['name']==f['tool_name'] and len(members)==1 and
       members[0]['termination']=='blind' and bool(members[0].get('conical_bottom')) and
       'segment_index' not in members[0])
  qualify_group_geometry(kind,members,shared_drill_diameter=tool['dimensions_mm']['D'] if shared_auto or shared_named else None,
       allow_shipped_conical_tap=shipped_conical_tap,allow_shipped_precision=precision_group(group))
  if shipped_multi:
   need(len(members)==1 and members[0]['termination']=='through' and 'segment_index' in members[0] and
        f['start_type']==14 and f['depth_type']==12 and f['top_offset']==f['bottom_offset']==0.,'SHIPPED_MULTI_GEOMETRY')
  if kind==23 and not shipped_multi:
   need(automatic_mill and (tool is not None and f['hole_segment']==1 or tool is None and
        step['tool_decision'].get('no_candidate') and f['hole_segment']==0 and step['source_row']['fields']['auto_tool_rule']=='[H:1000]') and f['subtype']=='CAVITY_ROUGH' and
        f['start_type']==14 and f['depth_type']==12 and f['specified_depth']==2. and f['spindle_rpm']==100. and f['cut_feed']==200. and
        f['depth_per_cut']==.5 and f['side_stock']==.15 and f['floor_stock']==.1 and f['top_offset']==f['bottom_offset']==0. and
        members[0]['diameter']==16. and members[0]['entry_z']==8. and members[0]['bottom_z']==members[0]['binding_edge_z']==3.,'CAVITY23_REFERENCE_SCOPE')
  if kind==16:
   need(len(members)==1 and members[0]['termination']=='blind' and members[0]['diameter']==16. and members[0]['entry_z']-members[0]['bottom_z']==5. and
        f['start_type']==14 and f['depth_type']==6 and f['spindle_rpm']==0. and f['cut_feed']==2. and
        all(f[k]==0. for k in ('top_offset','specified_depth','bottom_offset','depth_per_cut','side_stock','floor_stock')),'THREAD_REFERENCE_SCOPE')
  if kind in (14,15):
   shipped_tap=(kind==15 and int(step['id'].split(':')[1]) in (126,142,158,174,190,206,222,238,254,270,286) and
        f['hole_segment']==1 and f['tool_name'] in ('M2','M2.5','M3','M4','M5','M6','M8','M10','M12','M14','M16') and
        tool is not None and tool['name']==f['tool_name'] and len(members)==1 and
        members[0]['termination']=='through' and 'segment_index' not in members[0])
   need(f['start_type']==14 and f['depth_type']==11 and all(f[k]==0. for k in ('top_offset','specified_depth','bottom_offset','depth_per_cut')) and
        f['floor_stock']==1. and f['side_stock']==.1 and len(members)==1 and
        (shipped_tap or shipped_conical_tap or members[0]['diameter']==6. and f['hole_segment']==0),'TAP_REFERENCE_SCOPE')
  if kind==19:
   precision_bore=(precision_group(group) and shipped_precision_geometry(members) and len(members)<=2 and
        len({g['diameter'] for g in members})==1 and tool is not None and
        f['tool_name']==tool['name']==('TD-20' if members[0]['diameter']==20. else 'TD-30') and
        tool['dimensions_mm']['D']==members[0]['diameter'])
   need(f['start_type']==14 and f['depth_type']==11 and f['hole_segment']==0 and
        all(f[k]==0. for k in ('top_offset','specified_depth','bottom_offset','side_stock','floor_stock')) and f['depth_per_cut']==.5 and
        (precision_bore or len(members)==1 and members[0]['diameter']==20. and members[0]['entry_z']==8. and members[0]['bottom_z']==0.),'BORE_REFERENCE_SCOPE')
  shipped_flat_floor=(kind==20 and all(tuple(map(int,byid[key]['id'].split(':')[1:])) in ((1105,1117),(1123,1135)) for key in group['members']) and common_flat_floor_geometry(members))
  if shipped_flat_floor:
   need(f['hole_segment']==0 and f['subtype']=='FACEMILL_FLOOR' and f['start_type']==14 and f['depth_type']==6 and
        f['spindle_rpm']==4500. and f['cut_feed']==800. and f['side_stock']==.1 and
        all(f[k]==0. for k in ('top_offset','specified_depth','bottom_offset','floor_stock','depth_per_cut')),'SHIPPED_FLAT_FLOOR_FIELDS')
  if kind==20 and not shipped_multi and not shipped_flat_floor:
   need(automatic_mill and (tool is not None and f['hole_segment']==1 or tool is None and
        step['tool_decision'].get('no_candidate') and f['hole_segment']==0 and step['source_row']['fields']['auto_tool_rule']=='[H:1000]') and f['subtype']=='FACEMILL_FLOOR' and
        f['start_type']==14 and f['depth_type']==6 and f['spindle_rpm']==4500. and f['cut_feed']==800. and
        f['side_stock']==.1 and all(f[k]==0. for k in ('top_offset','specified_depth','bottom_offset','floor_stock','depth_per_cut')) and
        members[0]['diameter']==16. and members[0]['entry_z']==8. and members[0]['bottom_z']==members[0]['binding_edge_z']==3.,'FACE20_REFERENCE_SCOPE')
  if kind==27:
   need(len(members)==1 and (members[0].get('conical_entry') or members[0].get('source_geometry_rejected')) and f['start_type']==14 and f['depth_type']==11 and
        all(f[k]==0. for k in ('top_offset','specified_depth','bottom_offset','depth_per_cut','side_stock','floor_stock')),
        'COUNTERSINK_REFERENCE_SCOPE')
   if members[0].get('source_geometry_rejected'):
    need(tool is not None and tool['name']=='Z1.6' and tool['dimensions_mm']['D']==1.6 and f['hole_segment']==0 and
         step['source_row']['fields']['auto_tool_rule']=='[D:1]','COUNTERSINK_NO_CONE_TOOL_SCOPE')
  missing=tool is None
  if missing:
   #Source267: the row49 length filter rejects every boring-bar candidate.
   #Keep its through-hole geometry and untouched legacy450 feed template.
   known_bore=kind==19 and step['source_row']['source']['line']==49 and step['source_row']['fields']['auto_tool_rule']=='[H:1000]'
   #Source279 and independent280 preserve3800/800, stock and planar floor.
   known_face=kind==20 and f['hole_segment']==0 and step['source_row']['source']['line']==1082 and step['source_row']['fields']['auto_tool_rule']=='[H:1000]'
   #Source289 retains CUT_AREA cylinder/floor and stock/depth, but2500/3500
   #template feeds survive143D00's invalid-tool return; later22 continues.
   known_cavity=kind==23 and f['hole_segment']==0 and step['source_row']['source']['line']==1081 and step['source_row']['fields']['auto_tool_rule']=='[H:1000]'
   known_single=(kind,members[0]['termination'],members[0]['diameter']) in ((14,'through',6.),(15,'through',6.),(16,'blind',16.),(17,'through',6.),(18,'blind',16.),(27,'through',6.)) and f['hole_segment']==0
   #Source240 retains both missing shoulder finish operations and their lower
   #shoulder boundaries; independent241 generation returns normally, no path.
   known_shoulder=kind==21 and f['hole_segment']==1 and step['source_row']['source']['line']==732 and step['source_row']['fields']['auto_tool_rule']=='[D:0.1]' and all(g['diameter']==11. and g['termination']=='through' and g['entry_z']==8. and g['bottom_z']==g['edge_z']==5. for g in members)
   #Source247/independent248 retain stock and cylinder geometry, preserving
   #template4000/2000 feed values after143D00 returns without a tool.
   known_cylinder=kind==13 and f['hole_segment']==1 and step['source_row']['source']['line']==731 and step['source_row']['fields']['auto_tool_rule']=='[D:0.1]' and all(g['diameter']==11. and g['termination']=='through' and g['entry_z']==g['edge_z']==8. and g['bottom_z']==5. for g in members) and f['side_stock']==f['floor_stock']==.1 and f['depth_per_cut']==f['top_offset']==.5 and f['bottom_offset']==0.
   #Source252 early D rejection keeps segment0. Source257 D16 candidates
   #reach1432C7 before the0.8 ceiling rejects them, leaving segment1/NONE.
   #Both retain the same geometry and distinct original template feed values.
   known_blind_mill=(kind in (13,22) and step['source_row']['source']['line']=={13:1081,22:1082}[kind] and
        (step['source_row']['fields']['auto_tool_rule'],f['hole_segment']) in (('[D:0.1]',0),('[D:16]',1)) and
        all('segment_index' not in g and g['diameter']==16. and g['termination']=='blind' and g['entry_z']==8. and g['bottom_z']==3. for g in members) and
       f['depth_type']==11 and f['bottom_offset']==0. and
       (kind==13 and f['start_type']==13 and f['side_stock']==f['floor_stock']==.1 and f['depth_per_cut']==f['top_offset']==.5 or
        kind==22 and f['start_type']==11 and f['side_stock']==f['floor_stock']==f['top_offset']==0. and f['depth_per_cut']==15.))
   need(step['tool_decision'].get('no_candidate') and len(members)==1 and (known_cavity or known_face or known_bore or known_single or known_shoulder or known_cylinder or known_blind_mill) and
        (kind in (14,15) or known_cavity or known_face or known_cylinder or known_blind_mill or f['side_stock']==0),'NO_CANDIDATE_RESIDUAL_SCOPE')
   specs.append(dict(name=name_prefix+'_HO%03d'%(len(specs)+1),process_type=kind,step=copy.deepcopy(step),fields=f,
    tool_name=None,tool_template_subtype=None,geometry=members,no_candidate=True))
   continue
  if kind==17:
   shipped_thread_chamfer=(f['side_stock']==.2 and all(int(byid[key]['id'].split(':')[1]) in
        (126,142,158,174,190,206,222,238,254,270,286,317,333,349,365,381,397,413,429,445,461,477) for key in group['members']))
   #Source368/373 generate positive legacy450 paths with the shipped D10-90
   #for these larger colored bores.134DF0 writes D/2+abs(stock); the smaller
   #cutter does not suppress its cycle. This is source fidelity, not proof
   #of material removal or machining suitability; retain the normal fit gate
   #for every other profile, tool and geometry.
   source_large_chamfer=(shipped_thread_chamfer and len(members)==1 and
        int(step['id'].split(':')[1]) in (254,270,286,445,461,477) and tool['name']=='D10-90' and
        tool['dimensions_mm']['D']==10. and members[0]['diameter'] in (10.3,12.,14.) and
        (members[0]['termination']=='through' or members[0]['termination']=='blind' and bool(members[0].get('conical_bottom'))) and 'segment_index' not in members[0])
   need((tool['dimensions_mm']['D']>members[0]['diameter']+2*abs(f['side_stock']) or source_large_chamfer) and
        (f['side_stock']==0 or shipped_thread_chamfer),'CHAMFER_PROFILE')
  name=tool['name'];need(name not in tools or tools[name]==tool,'TOOL_CONFLICT');tools[name]=copy.deepcopy(tool)
  need(all(type(w['value']) is int for w in tool['integer_metadata']['writes']),'TOOL_METADATA')
  codes=[v['value'] for v in tool.get('original_record',{}).get('integers_a',[])]
  automatic_chamfer=step['tool_decision'].get('mode')=='142B3E_142DED_automatic_chamfer'
  if automatic_chamfer:need(codes==[0,1,5] or kind==17 and codes==[0,2,0],'CHAMFER_CANDIDATE_NATIVE_FAMILY_UNQUALIFIED')
  tc=None
  if kind in (17,18) and codes==[0,1,5]:
   need(frame.chamfer() is not None,'CHAMFER_TOOL_DEPENDENCY');tc=frame.chamfer().tool_contract(tool)
  specs.append(dict(name=name_prefix+'_HO%03d'%(len(specs)+1),process_type=kind,step=copy.deepcopy(step),fields=f,
   tool_name=name,tool_template_subtype='BORING_BAR' if kind==19 else 'THREAD_MILL' if kind==16 else 'REAMER' if kind==14 else 'TAP' if kind==15 else 'CHAMFER_MILL' if tc else 'DRILLING_TOOL' if kind in (11,12,27) or kind==17 and codes==[0,2,0] else 'MILL',geometry=members,
   **({'source_geometry_rejected':True} if members[0].get('source_geometry_rejected') else {})))
 for name in tools:
  need(len({s['tool_template_subtype'] for s in specs if s['tool_name']==name})==1,'MIXED_TOOL_TYPE')
 qualify_reused_template_subtypes(tools,specs)
 import xc_part_source_native as coordinator
 for tool in tools.values():
  coordinator.new_tool_classification(tool);holder=coordinator.tool_holder_plan(tool)
  if holder is not None:tool['holder_plan']=holder
 out=dict(schema=SCHEMA,matching_sha256=prepared['sha256'],order_sha256=ordered['sha256'],
  context_sha256=context_plan['frame_source_contract_sha256'],part_tag=a['part_tag'],body_tag=a['body_tag'],
  source_modules=copy.deepcopy(_LOADED),tools=tools,operations=specs,name_prefix=name_prefix,
  source_partition_policy=dict(scope='normal R1 initialization; qualified geometries only',
   cylinder_merge_features=False,origin='BBB010/76710 ->73240 writes owner+4D9=0;1305C5 ->130D1B..130F8C',
   planar21='13AE80..13B241 one segment list per source feature',
   shared_automatic_drill='12B8A5 groups after all choices;12E9E3 creates once;owner+52D=1 ->12F190 physical members ->12F591/12F5A5',
   shared_named_drill='source337 through and351 conical DR14.0 use12E890/12F190 for distinct bores with common cylindrical limits',
   alternate_owner_state_qualified=False,call_time_trace_captured=False),
  original_general_PTP_optimization_verified=False,whole_part_complete=False,source_failure_semantics_verified=False)
 out['sha256']=digest(out);return out

class Legacy450:
 """Reviewed exported signatures; no DLL loading, raw memory writes or MS calls."""
 LIBS={'libsyss.dll':('c6516ed52518f49e8331956a68d36759f8082e0d5f064c282dd5474771b05bb8',{
  '?TAG_ask_pointer_of_tag@@YAPEAXI@Z':1214000,'?OM_valid_pointer@@YA_NPEBX@Z':183088}),
  'libcams.dll':('f4852c91c3efbc1fcbe221622147f86a9961047fba33daec8eb22f8b3e109496',{
  '?PTPOP_load_geom@@YAXIPEAURING_header_s@@@Z':9900064,
  '?PTP_ask_current_geom_ring@@YAPEAURING_header_s@@XZ':9916624,
  '?PTP_ask_num_pts@@YAHXZ':9916640,
  '?PTP_set_current_geom_ring@@YAXPEAURING_header_s@@@Z':9917264,
  '?PtpOptimize@@YAHPEAURING_header_s@@W4BASEDON@@W4OPLEVEL@@W4DIST_method_t@@PEAN444P6ANPEAURING_node_s@@5@Z@Z':9908144,
  '?ptpgetentity@@YAXPEAHPEAI@Z':9919440,
  '?NCGEOM_set_camgeom@@YAIPEAVPARAM@UGS@@HPEAIH@Z':6825408,'?et0136@@YAXPEAIPEAH01@Z':5130144,
  '?et0746@@YAXPEAIPEAH1111PEAN1@Z':5141680,'?et0776@@YAXPEAIPEAH111PEAN1@Z':5143888}),
  'libugutils.dll':('c409d2eadf541f402b986039fd13efdc168b42b2cefa0ce5759a9a2bb8eda26b',{
  '?CMEM_private_create_pool@@YAPEAUCMEM_pool_s@@HPEBDH0@Z':438096,
  '?CMEM_private_delete_pool@@YAXPEAUCMEM_pool_s@@HPEBD@Z':439136,
  '?RING_create_in_pool_private@@YAPEAURING_header_s@@PEAXW4RING_type_t@@PEAUCMEM_pool_s@@PEBDH@Z':1698512,
  '?RING_delete@@YAHPEAX@Z':1699776}),
  'libcamsja.dll':('7b0020f5456e32531a15dd3ff403cff5d765768ecc7a19a32421f009be102e15',{
  'XJA_POINT_TO_POINT_BUILDER_set_depth_offset_thru_hole':4920704,
  'XJA_POINT_TO_POINT_BUILDER_set_depth_offset_blind_hole':4920640})}
 def __init__(self,session):
  import ctypes as c
  self.c=c;k=c.WinDLL('kernel32',use_last_error=True);self.k=k
  k.GetModuleHandleW.argtypes=[c.c_wchar_p];k.GetModuleHandleW.restype=c.c_void_p
  k.GetProcAddress.argtypes=[c.c_void_p,c.c_char_p];k.GetProcAddress.restype=c.c_void_p
  k.GetModuleFileNameW.argtypes=[c.c_void_p,c.c_wchar_p,c.c_uint];k.GetModuleFileNameW.restype=c.c_uint
  root=Path(session.GetEnvironmentVariableValue('UGII_BASE_DIR'))/'NXBIN';self.modules={};self.evidence=[]
  for lib,(sha,exports) in self.LIBS.items():
   p=root/lib;need(hashlib.sha256(p.read_bytes()).hexdigest()==sha,'DLL_SHA:'+lib)
   mod=k.GetModuleHandleW(lib);need(bool(mod),'DLL_NOT_LOADED:'+lib);buf=c.create_unicode_buffer(32768)
   need(0<k.GetModuleFileNameW(mod,buf,len(buf))<len(buf) and Path(buf.value).resolve()==p.resolve(),'LOADED_DLL_PATH:'+lib)
   self.modules[lib]=mod
  I=c.POINTER(c.c_int);U=c.POINTER(c.c_uint);D=c.POINTER(c.c_double)
  self.ptr=self.bind('libsyss.dll','?TAG_ask_pointer_of_tag@@YAPEAXI@Z',c.c_void_p,[c.c_uint])
  self.valid=self.bind('libsyss.dll','?OM_valid_pointer@@YA_NPEBX@Z',c.c_bool,[c.c_void_p])
  self.geom=self.bind('libcams.dll','?NCGEOM_set_camgeom@@YAIPEAVPARAM@UGS@@HPEAIH@Z',c.c_uint,[c.c_void_p,c.c_int,U,c.c_int])
  self.member=self.bind('libcams.dll','?et0136@@YAXPEAIPEAH01@Z',None,[U,I,U,I])
  self.reader=self.bind('libcams.dll','?et0746@@YAXPEAIPEAH1111PEAN1@Z',None,[U,I,I,I,I,I,D,I])
  self.writer=self.bind('libcams.dll','?et0776@@YAXPEAIPEAH111PEAN1@Z',None,[U,I,I,I,I,D,I])
  self.offsets={suffix:self.bind('libcamsja.dll','XJA_POINT_TO_POINT_BUILDER_set_depth_offset_'+suffix,c.c_int,[c.c_uint,c.c_double]) for suffix in ('thru_hole','blind_hole')}
  self.pool_create=self.bind('libugutils.dll','?CMEM_private_create_pool@@YAPEAUCMEM_pool_s@@HPEBDH0@Z',c.c_void_p,[c.c_int,c.c_char_p,c.c_int,c.c_char_p])
  self.pool_delete=self.bind('libugutils.dll','?CMEM_private_delete_pool@@YAXPEAUCMEM_pool_s@@HPEBD@Z',None,[c.c_void_p,c.c_int,c.c_char_p])
  self.ring_create=self.bind('libugutils.dll','?RING_create_in_pool_private@@YAPEAURING_header_s@@PEAXW4RING_type_t@@PEAUCMEM_pool_s@@PEBDH@Z',c.c_void_p,[c.c_void_p,c.c_int,c.c_void_p,c.c_char_p,c.c_int])
  self.ring_delete=self.bind('libugutils.dll','?RING_delete@@YAHPEAX@Z',c.c_int,[c.c_void_p])
  self.ring_get=self.bind('libcams.dll','?PTP_ask_current_geom_ring@@YAPEAURING_header_s@@XZ',c.c_void_p,[])
  self.ring_set=self.bind('libcams.dll','?PTP_set_current_geom_ring@@YAXPEAURING_header_s@@@Z',None,[c.c_void_p])
  self.ptp_load=self.bind('libcams.dll','?PTPOP_load_geom@@YAXIPEAURING_header_s@@@Z',None,[c.c_uint,c.c_void_p])
  self.ptp_count=self.bind('libcams.dll','?PTP_ask_num_pts@@YAHXZ',c.c_int,[])
  self.ptp_optimize=self.bind('libcams.dll','?PtpOptimize@@YAHPEAURING_header_s@@W4BASEDON@@W4OPLEVEL@@W4DIST_method_t@@PEAN444P6ANPEAURING_node_s@@5@Z@Z',c.c_int,[c.c_void_p,c.c_int,c.c_int,c.c_int]+[c.c_void_p]*5)
  self.ptp_entity=self.bind('libcams.dll','?ptpgetentity@@YAXPEAHPEAI@Z',None,[I,U])
 def bind(self,lib,name,ret,args):
  sha,exports=self.LIBS[lib];mod=self.modules[lib];addr=self.k.GetProcAddress(mod,name.encode())
  need(addr==mod+exports[name],'EXPORT_RVA:'+name);self.evidence.append(dict(module=lib,sha256=sha,name=name,rva=exports[name]))
  return self.c.CFUNCTYPE(ret,*args)(addr)
 def read(self,tag):
  c=self.c;op=c.c_uint(tag);idx=c.c_int(1);rec=c.c_uint();err=c.c_int(-1)
  self.member(c.byref(op),c.byref(idx),c.byref(rec),c.byref(err));need(err.value==0 and rec.value,'CYCLE_RECORD')
  size=c.c_int(440);n=c.c_int();opaque=(c.c_int*112)();ints=(c.c_int*85)();doubles=(c.c_double*90)();err.value=-1
  self.reader(c.byref(rec),c.byref(idx),c.byref(size),c.byref(n),opaque,ints,doubles,c.byref(err));need(err.value==0 and size.value==440,'CYCLE_READ')
  return dict(record_tag=rec.value,opaque=list(opaque),ints=list(ints),doubles=list(doubles))
 def write(self,record):
  c=self.c;tag=c.c_uint(record['record_tag']);idx=c.c_int(1);size=c.c_int(440);err=c.c_int(-1)
  self.writer(c.byref(tag),c.byref(idx),c.byref(size),(c.c_int*112)(*record['opaque']),
   (c.c_int*85)(*record['ints']),(c.c_double*90)(*record['doubles']),c.byref(err));need(err.value==0,'CYCLE_WRITE')
 def bind_edges(self,op,edges,part,nx,uf):
  need(int(uf.Oper.AskOperType(op.Tag))==450 and uf.Param.AskTagValue(op.Tag,3010)==0,'LEGACY_GEOMETRY_NOT_EMPTY')
  need(bool(edges) and all(type(e).__name__=='Edge' and e.OwningPart==part and str(e.SolidEdgeType)=='2' for e in edges),'CIRCULAR_EDGES_REQUIRED')
  c=self.c;ptr=self.ptr(int(op.Tag));need(ptr and self.valid(ptr),'OP_POINTER')
  tags=(c.c_uint*len(edges))(*(int(e.Tag) for e in edges));gt=self.geom(ptr,3010,tags,len(edges))
  need(gt!=0 and uf.Param.AskTagValue(op.Tag,3010)==gt,'GEOMETRY_READBACK')
  return self.optimize_edges(op,edges,ptr,int(gt),uf)
 def optimize_edges(self,op,edges,ptr,geometry_tag,uf):
  """1279D0 ->4CA810: private ring, optimizer0/1/0, reverse entity readback.

  Calls installed NX functions, not the original plugin. No ring memory is read
  or written directly. Restore the previous ring on every Python exit path.
  """
  c=self.c;source=b'xc_hole_source_native.py';pool=None;ring=None;previous=self.ring_get()
  expected=[int(e.Tag) for e in edges];need(1<=len(expected)<=32 and len(set(expected))==len(expected),'PTP_INPUT')
  try:
   try:
    pool=self.pool_create(8,b'XC_R1_PTP',1,source);need(bool(pool),'PTP_POOL')
    ring=self.ring_create(None,1,pool,source,1);need(bool(ring),'PTP_RING')
    self.ptp_load(geometry_tag,ring);self.ring_set(ring)
    count=self.ptp_count();need(count==len(expected),'PTP_COUNT')
    if count>1:
     need(self.ptp_optimize(ring,0,1,0,None,None,None,None,None)==1,'PTP_OPTIMIZE')
     ordered=[]
     for i in range(count,0,-1):
      index=c.c_int(i);entity=c.c_uint();self.ptp_entity(c.byref(index),c.byref(entity));ordered.append(entity.value)
     need(len(set(ordered))==count and set(ordered)==set(expected),'PTP_ENTITY_MEMBERSHIP')
    else:ordered=expected
   finally:
    self.ring_set(None)
    try:
     if ring:self.ring_delete(ring)
    finally:
     if pool:self.pool_delete(pool,1,source)
   #4CACAF..4CACD1 releases the temporary objects before4CAD12 rebinds.
   #Keep the global ring empty until replacement finishes, then restore it.
   if count>1:
    geometry_tag=int(self.geom(ptr,3010,(c.c_uint*count)(*ordered),count))
    need(geometry_tag!=0 and uf.Param.AskTagValue(op.Tag,3010)==geometry_tag,'PTP_GEOMETRY_READBACK')
   self.evidence.append(dict(source='1279D0/4CA810',input_edges=expected,optimized_edges=ordered,optimizer=[0,1,0],count=count))
   return geometry_tag
  finally:self.ring_set(previous)

def execute_batch(part,prepared,ordered,context_plan,batch,*,program_group,workpiece_group,hole_template,tool_template,record,prior_context=None,cavity_template=None):
 """Create ordered operations in a fresh context; record failures, never save."""
 import NXOpen as nx
 import NXOpen.CAM,NXOpen.UF
 import xc_part_source_native as coordinator
 core=importlib.import_module('complex_cam');session=nx.Session.GetSession();uf=nx.UF.UFSession.GetUFSession()
 need(callable(record),'RECORDER');need(session.Parts.Work==part and part.PartUnits==nx.BasePart.Units.Millimeters,'WORK_PART')
 need(compile_batch(prepared,ordered,context_plan,name_prefix=batch['name_prefix'])==batch,'BATCH_CHANGED')
 fresh=core.plan(part,context_plan['config'])
 hp=(matching_plan(part,fresh['analysis'],prepared['selection_contract']) if 'existing_automatic_drills' in prepared
     else source.plan(fresh['analysis'],prepared['selection_contract']))
 oporder=order.plan(hp,fresh['analysis'],merge_enabled=ordered['merge_enabled'])
 need(compile_batch(hp,oporder,fresh,name_prefix=batch['name_prefix'])==batch,'FRESH_PLAN_CHANGED')
 need(all(g.OwningPart==part for g in (program_group,workpiece_group)),'CONTEXT_OWNER')
 children=list(workpiece_group.GetMembers())
 if prior_context is None:need(not list(program_group.GetMembers()) and all(type(g).__name__=='OrientGeometry' and not list(g.GetMembers()) for g in children),'CONTEXT_NOT_EMPTY')
 previous=coordinator.validate_prior(part,program_group,workpiece_group,nx,prior_context)
 binding=frame._group_mcs_binding(part,workpiece_group.GetParent(),nx,uf,core)
 bt,offsets=uf.Cam.AskAutoBlank(workpiece_group.Tag);blank_readback=frame.validate_zero_auto_blank(bt,offsets)
 _,items=uf.Camgeom.AskItems(workpiece_group.Tag,nx.UF.Cam.GeomType.PART)
 need([int(t) for item in items for t in uf.Camgeom.AskCollectorItems(item)[1]]==[batch['body_tag']],'CONTEXT_BODY')
 reused=validate_tool_names(part,batch['tools'])
 need(not any(o.Name in [s['name'] for s in batch['operations']] for o in part.CAMSetup.CAMOperationCollection),'NAME_COLLISION')
 paths=[Path(hole_template),Path(tool_template)]
 for p,h in zip(paths,[HOLE_TEMPLATE_SHA,TOOL_TEMPLATE_SHA]):need(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==h,'TEMPLATE_BYTES')
 if any(s['fields']['template']=='ms_cam_hole' for s in batch['operations']):
  need(cavity_template is not None,'CAVITY23_TEMPLATE_REQUIRED');p=Path(cavity_template)
  need(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==CAVITY_TEMPLATE_SHA,'CAVITY23_TEMPLATE_BYTES');paths.append(p)
 coordinator.check_templates(session,paths)
 legacy=Legacy450(session);setup=part.CAMSetup
 for spec in batch['operations']:
  for g in spec['geometry']:
   face=nx.TaggedObjectManager.GetTaggedObject(g['face_tag']);edge=nx.TaggedObjectManager.GetTaggedObject(g['edge_tag'])
   need(face.OwningPart==part and edge.OwningPart==part and edge in list(face.GetEdges()),'NATIVE_EDGE_ADJACENCY')
   bb=list(uf.ModlGeneral.AskBoundingBox(edge.Tag));z=g.get('binding_edge_z',g.get('edge_z',g['entry_z']));need(str(edge.SolidEdgeType)=='2' and abs(bb[2]-z)<1e-7 and abs(bb[5]-z)<1e-7,'NATIVE_TOP_EDGE')
   if spec['process_type'] in (20,23):
    floor=nx.TaggedObjectManager.GetTaggedObject(g['floor_face_tag']);data=uf.Modeling.AskFaceData(floor.Tag)
    need(floor.OwningPart==part and {int(e.Tag) for e in floor.GetEdges()}==set(g.get('floor_edge_tags',[int(edge.Tag)])) and data[0]==22 and
         all(abs(data[3][i]-g['bottom_z'])<1e-7 for i in (2,5)),'NATIVE_FLOOR_FACE')
 out=dict(schema='xc.hole_source.execution.v1',ok=False,batch_sha256=batch['sha256'],auto_blank=blank_readback,events=[],created_tools=[],reused_tools=[],created_operations=[],whole_part_complete=False,source_failure_semantics_verified=False)
 def event(kind,**data):out['events'].append(dict(kind=kind,**data));record(copy.deepcopy(out))
 event('preflight',mcs=binding,legacy_bindings=legacy.evidence)
 try:
  session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XC source hole matching batch')
  coordinator.register_templates(session,paths)
  tools={}
  for name,t in batch['tools'].items():
   subtype=next(s['tool_template_subtype'] for s in batch['operations'] if s['tool_name']==name)
   if name in reused:
    tool=nx.TaggedObjectManager.GetTaggedObject(reused[name]['tag']);tools[name]=tool
    out['reused_tools'].append(copy.deepcopy(reused[name]));event('tool_reused_unchanged',name=name)
    continue
   tool=setup.CAMGroupCollection.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),paths[1].stem,subtype,nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
   tools[name]=tool;out['created_tools'].append(dict(name=name,tag=int(tool.Tag)));event('tool_created',name=name)
   event('tool_definition_attributes',name=name,receipt=coordinator.write_new_tool_classification(tool,t,nx,stage='definition'))
   raw=(t.get('effective_record') or t.get('runtime_record') or t['original_record'])['fields_by_memory_offset'];dims=t['dimensions_mm']
   for i,k in [(1000,'D'),(1001,'L'),(1002,'FL')]:uf.Param.SetDoubleValue(tool.Tag,i,dims[k])
   if subtype=='CHAMFER_MILL':
    tc=frame.chamfer().tool_contract(t)
    for w in tc['writes']:
     if w.get('kind')=='uf_int':uf.Param.SetIntValue(tool.Tag,w['parameter'],w['value'])
     else:uf.Param.SetDoubleValue(tool.Tag,w['parameter'],w['value'])
    actual={w['parameter']:uf.Param.AskDoubleValue(tool.Tag,w['parameter']) for w in tc['writes'] if w.get('kind')!='uf_int'}
    event('chamfer_tool_parameters',name=name,contract=tc,readback=validate_chamfer_readback(tc,actual))
   elif subtype=='THREAD_MILL':
    coordinator.qualify_thread_mill_record(t['original_record'])
    need(list(uf.Cutter.AskTypeAndSubtype(tool.Tag))==[2,10] and uf.Param.AskStrValue(tool.Tag,154)=='','THREAD_TEMPLATE_NATIVE_TYPE')
    for i,k in [(1012,'1B8'),(1185,'2A8')]:uf.Param.SetDoubleValue(tool.Tag,i,float(raw[k]['value']))
    uf.Param.SetIntValue(tool.Tag,1187,int(raw['2F0']['value']))
    need(uf.Param.AskDoubleValue(tool.Tag,1012)==9. and uf.Param.AskDoubleValue(tool.Tag,1185)==2.5 and uf.Param.AskIntValue(tool.Tag,1187)==5,'THREAD_TOOL_READBACK')
    event('thread_tool_parameters',name=name,native_family=[2,10],shank=9.,pitch=2.5,form=5)
   elif subtype=='BORING_BAR':
    coordinator.qualify_bore_record(t['original_record'])
    need(list(uf.Cutter.AskTypeAndSubtype(tool.Tag))==[2,0] and uf.Param.AskStrValue(tool.Tag,154)=='','BORE_TEMPLATE_NATIVE_TYPE')
    try:uf.Param.AskDoubleValue(tool.Tag,1012)
    except nx.NXException as exc:need(exc.ErrorCode==1345036,'BORE_UNAVAILABLE_PARAMETER')
    else:need(False,'BORE_TEMPLATE_PARAMETER_CHANGED')
    need(uf.Param.AskDoubleValue(tool.Tag,1016)==3.141592653589791 and
         uf.Param.AskDoubleValue(tool.Tag,1053)==7.028732187495145e-15,'BORE_TEMPLATE_TIP_READBACK')
    event('bore_template_parameters',name=name,native_family=[2,0],preserved=[1016,1053],unavailable_requests={1012:float(raw['1B8']['value'])})
   elif subtype=='REAMER':
    coordinator.qualify_ream_record(t['original_record'])
    need(list(uf.Cutter.AskTypeAndSubtype(tool.Tag))==[2,0] and uf.Param.AskStrValue(tool.Tag,154)=='','REAM_TEMPLATE_NATIVE_TYPE')
    for i in (1003,1012,1184):
     try:uf.Param.AskDoubleValue(tool.Tag,i)
     except nx.NXException as exc:need(exc.ErrorCode==1345036,'REAM_UNAVAILABLE_PARAMETER')
     else:need(False,'REAM_TEMPLATE_PARAMETER_CHANGED')
    uf.Param.SetDoubleValue(tool.Tag,1177,float(raw['228']['value']))
    need(uf.Param.AskDoubleValue(tool.Tag,1177)==1. and uf.Param.AskDoubleValue(tool.Tag,1016)==3.141592653589791 and
         uf.Param.AskDoubleValue(tool.Tag,1053)==7.028732187495145e-15,'REAM_TEMPLATE_TIP_READBACK')
    event('ream_template_parameters',name=name,native_family=[2,0],preserved=[1016,1053],unavailable_requests={1003:0.,1012:6.,1184:0.})
   elif subtype=='TAP':
    coordinator.qualify_tap_record(t['original_record'])
    need(list(uf.Cutter.AskTypeAndSubtype(tool.Tag))==[2,0] and uf.Param.AskStrValue(tool.Tag,154)=='','TAP_TEMPLATE_NATIVE_TYPE')
    for i in (1003,1012,1184,1185):
     try:uf.Param.AskDoubleValue(tool.Tag,i)
     except nx.NXException as exc:need(exc.ErrorCode==1345036,'TAP_UNAVAILABLE_PARAMETER')
     else:need(False,'TAP_TEMPLATE_PARAMETER_CHANGED')
    uf.Param.SetDoubleValue(tool.Tag,1177,float(raw['228']['value']))
    need(uf.Param.AskDoubleValue(tool.Tag,1177)==0. and uf.Param.AskDoubleValue(tool.Tag,1016)==2.094395102393194 and
         uf.Param.AskDoubleValue(tool.Tag,1053)==1.7320508075688805,'TAP_TEMPLATE_TIP_READBACK')
    event('tap_template_parameters',name=name,native_family=[2,0],preserved=[1016,1053],unavailable_zero_requests=[1003,1012,1184,1185])
   elif subtype=='MILL':
    for i,k in [(1003,'248'),(1004,'250')]:uf.Param.SetDoubleValue(tool.Tag,i,math.radians(float(raw[k]['value'])))
    uf.Param.SetDoubleValue(tool.Tag,1005,dims['R'])
   else:
    uf.Param.SetDoubleValue(tool.Tag,1016,source_drill_angle(float(raw['230']['value'])))
    tool_record=t.get('original_record')
    if tool_record is not None and [v['value'] for v in tool_record['integers_a']]==[0,2,4]:
     # BE485/BE500/BE9A3 spot drill tip length is explicitly written.
     uf.Param.SetDoubleValue(tool.Tag,1053,float(raw['240']['value']))
     need(uf.Param.AskDoubleValue(tool.Tag,1053)==float(raw['240']['value']),'SPOT_TIP_READBACK')
   for w in t['integer_metadata']['writes']:uf.Param.SetIntValue(tool.Tag,w['parameter'],w['value'])
   event('tool_record_attributes',name=name,receipt=coordinator.write_new_tool_classification(tool,t,nx,stage='record'))
   event('tool_holder',name=name,receipt=coordinator.materialize_tool_holder(tool,t,nx,uf))
   setup.SetTemplateStatus([tool],False,False)
   need(all(uf.Param.AskDoubleValue(tool.Tag,i)==dims[k] for i,k in [(1000,'D'),(1001,'L'),(1002,'FL')]),'TOOL_READBACK')
   need(all(uf.Param.AskIntValue(tool.Tag,w['parameter'])==w['value'] for w in t['integer_metadata']['writes']),'TOOL_INTEGER_READBACK')
  for spec in batch['operations']:
   f=spec['fields'];kind=spec['process_type'];geo=spec['geometry'][0]
   op=nx.TaggedObjectManager.GetTaggedObject(uf.Oper.Create(paths[2 if f['template']=='ms_cam_hole' else 0].stem,f['subtype']));op.SetName(spec['name'])
   out['created_operations'].append(dict(name=op.Name,tag=int(op.Tag)));event('operation_created',process_type=kind,name=op.Name)
   need(int(uf.Oper.AskOperType(op.Tag))==450 if kind in (11,12,14,15,17,19,27) else type(op).__name__==('CavityMilling' if kind==23 else 'FaceMilling' if kind==20 else 'ThreadMilling' if kind==16 else 'CylinderMilling' if kind==13 else 'PlanarMilling'),'OPERATION_TYPE')
   missing=spec.get('no_candidate',False)
   parents=[program_group,workpiece_group]+([] if missing else [tools[spec['tool_name']]])
   for parent in parents:uf.Ncgroup.AcceptMember(parent.Tag,op.Tag)
   if missing:need(op.GetParent(nx.CAM.CAMSetup.View.MachineTool).Name=='NONE','NO_CANDIDATE_TOOL_PARENT')
   setup.SetTemplateStatus([op],False,False)
   if spec.get('source_geometry_rejected'):
    #137b88/137b95 ->137f8d UF_OBJ_delete_object. Source230 keeps Z1.6,
    #but neither a countersink operation nor a missing-path residual.
    #Only this just-created, owned operation is eligible; never old objects.
    need(kind==27 and not missing and op.OwningPart==part and
         out['created_operations'][-1]['tag']==int(op.Tag),'NO_CONE_CLEANUP_OWNER')
    tag=int(op.Tag);name=op.Name
    uf.Obj.DeleteObject(tag)
    need(not any(int(o.Tag)==tag for o in setup.CAMOperationCollection),'NO_CONE_CLEANUP_FAILED')
    out.setdefault('skipped_geometry_operations',[]).append(dict(name=name,deleted_tag=tag,tool_name=spec['tool_name'],
         tool_tag=int(tools[spec['tool_name']].Tag),reason='NO_CONICAL_ENTRY_SOURCE_CLEANUP'))
    event('source_no_cone_operation_removed',name=name,tool_retained=spec['tool_name'])
    continue
   if kind in (12,14,15,19) and not missing:
    # Source143D00 calls C66A0/C6950 before the point-to-point builder.
    # That builder snapshots legacy cycle feeds at creation; writing feeds
    # during/after its commit leaves template double[13] stale (case47/48).
    # Restrict this extra commit order to qualified drilling. Source17 keeps
    # its template cycle feed100 while the operation feed is120 (case18).
    for attribute,value in [('SpindleRpmBuilder',f['spindle_rpm']),('FeedCutBuilder',f['cut_feed'])]:
     feeds=setup.CreateFeedsBuilder([op])
     try:
      fb=feeds.FeedsBuilder;fb.SpindleRpmToggle=1
      getattr(fb,attribute).Value=value
      fb.RecalculateData(nx.CAM.FeedsBuilder.RecalculateBasedOn.SpindleSpeed)
      feeds.Commit()
     finally:feeds.Destroy()
   factory='CreateCavityMillingBuilder' if kind==23 else 'CreateFaceMillingBuilder' if kind==20 else 'CreateThreadMillingBuilder' if kind==16 else 'CreatePointToPointBuilder' if kind in (11,12,14,15,17,19,27) else 'CreateCylinderMillingBuilder' if kind==13 else 'CreatePlanarMillingBuilder'
   b=getattr(setup.CAMOperationCollection,factory)(op)
   try:
    if not missing:
     b.FeedsBuilder.SpindleRpmToggle=1;b.FeedsBuilder.SpindleRpmBuilder.Value=f['spindle_rpm']
     if f['cut_feed']>0:
      b.FeedsBuilder.FeedCutBuilder.Unit=nx.CAM.FeedRateUnit.PerMinute;b.FeedsBuilder.FeedCutBuilder.Value=f['cut_feed']
    if kind in (12,14,15,19,27):
     plane=part.Planes.CreatePlane(nx.Point3d(geo['center'][0],geo['center'][1],geo.get('start_surface_z',geo['entry_z'])),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
     b.TopSurface.SurfaceOption=nx.CAM.DrillSurfaceBuilder.SurfaceType.Plane;b.TopSurface.Surface=plane
     if kind in (12,14,15,19):
      for suffix,value in [('thru_hole',f['bottom_offset']),('blind_hole',f['floor_stock'])]:need(legacy.offsets[suffix](int(b.Tag),value)==0,'DEPTH_OFFSET')
    if kind==16:
     b.CuttingParameters.PartStock.Value=f['side_stock']
     b.CuttingParameters.TopOffset.Distance=f['top_offset'];b.CuttingParameters.BottomOffset.Distance=f['bottom_offset']
     fg=b.GetFeatureGeometry();fg.InitializeData(False);fg.GeometryList.Clear(nx.ObjectList.DeleteOption.Delete);fg.UseModelDepth=False
     fs=list(fg.CreateFeatures([nx.TaggedObjectManager.GetTaggedObject(geo['face_tag'])],op.GetInProcessFeatureType()))
     need(len(fs)==1 and len(fg.GeometryList.GetContents())==1,'THREAD_FEATURE')
     fg.GeometryList.GetContents()[0].GetFeature().SetCoordinateSystem(nx.Point3d(geo['center'][0],geo['center'][1],geo['entry_z']),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
    if kind==13:
     b.CuttingParameters.PartStock.Value=f['side_stock'];b.CuttingParameters.BottomStock.Value=f['floor_stock'];b.AxialDistance.Value=f['depth_per_cut']
     b.CuttingParameters.TopOffset.Distance=f['top_offset'];b.CuttingParameters.BottomOffset.Distance=f['bottom_offset']
     fg=b.GetFeatureGeometry();fg.InitializeData(False);fg.GeometryList.Clear(nx.ObjectList.DeleteOption.Delete)
     fg.UseModelDepth=False;created_features=[];feature_bindings=[]
     for member_geo in spec['geometry']:
      fs=list(fg.CreateFeatures([nx.TaggedObjectManager.GetTaggedObject(member_geo['face_tag'])],op.GetInProcessFeatureType()));need(len(fs)==1,'CYLINDER_FEATURE')
      need(int(fs[0].Tag) not in created_features,'DUPLICATE_CYLINDER_FEATURE');created_features.append(int(fs[0].Tag))
      sets=[item for item in fg.GeometryList.GetContents() if int(item.GetFeature().Tag)==int(fs[0].Tag)]
      need(len(sets)==1,'FEATURE_SET')
      feature=sets[0].GetFeature();face=nx.TaggedObjectManager.GetTaggedObject(member_geo['face_tag'])
      area=feature.GetMachiningArea(face);need(bool(area),'CYLINDER_SELECTED_FACE_HAS_NO_AREA')
      feature_bindings.append((feature,member_geo,area))
     need(len(list(fg.GeometryList.GetContents()))==len(spec['geometry']),'FEATURE_SET_COUNT')
     # NX can recognize both connected segments from one selected face and
     # default to the opposite segment. Source302 uses FACES_CYLINDER_2;
     # source D01B0 selects the machining area containing the supplied face.
     need(len({item[2] for item in feature_bindings})==1,'CYLINDER_MIXED_MACHINING_AREAS')
     previous_area=fg.GetMachiningArea();fg.SetMachiningArea(feature_bindings[0][2])
     need(fg.GetMachiningArea()==feature_bindings[0][2],'CYLINDER_MACHINING_AREA_READBACK')
     # Changing the area can replace NX feature objects; reacquire by the
     # selected native face instead of using a stale Python wrapper.
     current_features=[item.GetFeature() for item in fg.GeometryList.GetContents()]
     need(len(current_features)==len(feature_bindings),'CYLINDER_AREA_FEATURE_COUNT')
     for old_feature,member_geo,area in feature_bindings:
      face=nx.TaggedObjectManager.GetTaggedObject(member_geo['face_tag'])
      candidates=[feature for feature in current_features if feature.GetMachiningArea(face)==area]
      need(len(candidates)==1,'CYLINDER_AREA_FEATURE_IDENTITY');feature=candidates[0]
      feature.SetCoordinateSystem(nx.Point3d(member_geo['center'][0],member_geo['center'][1],member_geo['entry_z']),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
     out.setdefault('cylinder_area_bindings',[]).append(dict(operation=op.Name,previous_area=previous_area,
      selected_area=fg.GetMachiningArea(),face_tags=[item[1]['face_tag'] for item in feature_bindings]))
    b.Commit()
   finally:b.Destroy()
   if kind==13:
    # The recognized CAM feature may retain its -Z model coordinate system
    # even after FBM SetCoordinateSystem. D01B0 flips the in-process feature
    # when its initial direction differs from the supplied machining axis.
    # Reopen after commit so the recognized feature/operation ownership is
    # available; FlipDirection changes the in-process use, not the model CS.
    b=setup.CAMOperationCollection.CreateCylinderMillingBuilder(op)
    try:
     fg=b.GetFeatureGeometry();current=[item.GetFeature() for item in fg.GeometryList.GetContents()]
     direction_records=[]
     for member_geo in spec['geometry']:
      face=nx.TaggedObjectManager.GetTaggedObject(member_geo['face_tag'])
      in_process=[x for x in current if x.GetMachiningArea(face)==fg.GetMachiningArea()]
      recognized=[x for x in part.CAMFeatures if int(face.Tag) in [int(y.Tag) for y in x.GetFaces()] and
                  int(op.Tag) in [int(y.Tag) for y in x.GetOperations()]]
      need(len(in_process)==len(recognized)==1,'CYLINDER_DIRECTION_FEATURE_IDENTITY')
      matrix,origin=uf.Csys.AskCsysInfo(recognized[0].CoordinateSystem.Tag)
      values=list(uf.Csys.AskMatrixValues(matrix));z=values[6:9]
      need(all(math.isfinite(x) for x in values) and abs(z[0])<1e-7 and abs(z[1])<1e-7 and
           abs(abs(z[2])-1.)<1e-7,'CYLINDER_DIRECTION_UNQUALIFIED')
      flip=z[2]<0.
      if flip:in_process[0].FlipDirection()
      direction_records.append(dict(face_tag=int(face.Tag),recognized_feature_tag=int(recognized[0].Tag),
       initial_model_axis=z,in_process_flipped=flip,model_coordinate_system_preserved=True))
     b.Commit();out.setdefault('cylinder_direction_bindings',[]).append(dict(operation=op.Name,features=direction_records))
    finally:b.Destroy()
   if kind==23:
    #13CA60 mask111;13D560 ->92170 binds cylinder then planar floor as CUT_AREA.
    for i,key in [(264,'floor_stock'),(265,'side_stock'),(342,'depth_per_cut')]:uf.Param.SetDoubleValue(op.Tag,i,f[key])
    need(uf.Param.AskIntValue(op.Tag,346)==0,'CAVITY23_TEMPLATE_STOCK_MODE')
    need(uf.Camgeom.AskItems(op.Tag,nx.UF.Cam.GeomType.CUT_AREA)[0]==0,'CAVITY23_TEMPLATE_CUT_AREA')
    collector=part.ScCollectors.CreateCollector()
    collector.ReplaceRules([part.ScRuleFactory.CreateRuleFaceDumb([nx.TaggedObjectManager.GetTaggedObject(t) for t in geo['cut_area_face_tags']])],False)
    uf.Camgeom.AppendItems(op.Tag,nx.UF.Cam.GeomType.CUT_AREA,1,[collector.Tag],[nx.UF.Camgeom.AppData()])
    count,items=uf.Camgeom.AskItems(op.Tag,nx.UF.Cam.GeomType.CUT_AREA)
    need(count==1 and [int(t) for item in items for t in uf.Camgeom.AskCollectorItems(item)[1]]==geo['cut_area_face_tags'],'CAVITY23_COLLECTOR_READBACK')
   if kind in (11,12,14,15,17,19,27):
    rec=legacy.read(int(op.Tag));need(rec['ints'][13]==({12:6,15:8,19:9}.get(kind,4)),'TEMPLATE_CYCLE')
    if kind in (12,14,15,19) and not missing:need(rec['doubles'][13]==f['cut_feed'],'LEGACY_CYCLE_FEED_READBACK')
    if kind in (14,15,19):need(rec['ints'][14]==0,'REAM_TAP_MODEL_DEPTH')
    #134DF0/1358D8..1358F5: radius target is D/2+abs(row+5F8).
    #Source363's eight colored-thread rows read .2+D/2; ordinary D5 stays2.5.
    if kind in (11,17):rec['ints'][14]=1;rec['doubles'][18]=f['specified_depth'] if kind==11 else geo['diameter']/2+abs(f['side_stock'])
    if kind==27:
     #137D30..137D50: cycle5 and diameter, not17's axial radius target.
     rec['ints'][13]=5;rec['ints'][14]=1;rec['doubles'][18]=geo['countersink_diameter']
    if kind==12 and f['depth_per_cut']>0:rec['ints'][30]=1;rec['doubles'][33]=f['depth_per_cut']
    legacy.write(rec)
    edges=[nx.TaggedObjectManager.GetTaggedObject(g['edge_tag']) for g in spec['geometry']]
    event('legacy_geometry',name=op.Name,geometry_tag=legacy.bind_edges(op,edges,part,nx,uf))
   if kind==20:
    for i,key in [(264,'floor_stock'),(265,'side_stock')]:uf.Param.SetDoubleValue(op.Tag,i,f[key])
    #139AD0 ->92920 ->UF_CAMBND_append_bnd_from_face binds the planar floor.
    #A curve boundary reads back the same circle but yielded no path in276.
    need(uf.Cambnd.AskBoundaries(op.Tag,nx.UF.Cam.GeomType.BLANK)[0]==0,'FACE20_TEMPLATE_BOUNDARY')
    for floor_geometry in spec['geometry']:
     _append_floor_face_boundary(op,nx.TaggedObjectManager.GetTaggedObject(floor_geometry['floor_face_tag']),session)
    need(uf.Cambnd.AskBoundaries(op.Tag,nx.UF.Cam.GeomType.BLANK)[0]==len(spec['geometry']),'FACE20_BOUNDARY_READBACK')
   if kind in (21,22,18):
    for i,key in [(264,'floor_stock'),(265,'side_stock')]:uf.Param.SetDoubleValue(op.Tag,i,f[key])
    if kind==22:uf.Param.SetDoubleValue(op.Tag,312,f['depth_per_cut'])
    member=dict(has_stock=0,stock=0.,has_tolerances=0,tolerances=[.01,.01],has_feedrate=0,feedrate_unit=1,feedrate_value=33.,has_blank_distance=0,blank_distance=0.,has_tool_position=0,tool_position=2)
    for boundary_geo in spec['geometry']:
     recipe=dict(geometry_type=0,curve_tags=[boundary_geo['edge_tag']],boundary_data=dict(boundary_type=0,plane_type=0 if kind==22 else 1,origin=[0.,0.,boundary_geo['entry_z']] if kind==22 else [0.]*3,matrix=[1.,0.,0.,0.,1.,0.,0.,0.,1.] if kind==22 else [0.]*9,material_side=2,ignore_holes=0,ignore_islands=0,ignore_chamfers=0,app_data=None),member_app_data=[member])
     frame._append_group_boundary(op,recipe,nx,uf,session)
    z=geo['bottom_z'] if kind in (21,22) else geo['entry_z']-abs(f['bottom_offset'])
    x=uf.So.CreateXformDoubles(part.Tag,nx.UF.So.UpdateOption.DONT_UPDATE,[geo['center'][0],geo['center'][1],z],[1.,0.,0.],[0.,1.,0.],1.);uf.Param.SetTagValue(op.Tag,3007,x)
   setup.GenerateToolPath([op])
   if missing:
    #Native183/188/197/206/215/226/241/248/253 source copies return normally without a toolpath.
    #Unexpected NX exceptions still retain residuals and fail this batch.
    need(not op.AskPathExists() and op.GetToolpathLength()==0 and
         op.GetParent(nx.CAM.CAMSetup.View.MachineTool).Name=='NONE','NO_CANDIDATE_RESULT_CHANGED')
    out.setdefault('incomplete_operations',[]).append(dict(name=op.Name,tag=int(op.Tag),reason='NO_FACE_MILL_CANDIDATE_NO_TOOLPATH' if kind==20 else 'NO_BORE_CANDIDATE_NO_TOOLPATH' if kind==19 else 'NO_CYLINDER_MILL_CANDIDATE_NO_TOOLPATH' if kind==13 else 'NO_PLANAR_MILL_CANDIDATE_NO_TOOLPATH' if kind in (21,22) else 'NO_COUNTERSINK_CANDIDATE_NO_TOOLPATH' if kind==27 else 'NO_THREAD_MILL_CANDIDATE_NO_TOOLPATH' if kind==16 else 'NO_REAM_CANDIDATE_NO_TOOLPATH' if kind==14 else 'NO_TAP_CANDIDATE_NO_TOOLPATH' if kind==15 else 'NO_CHAMFER_CANDIDATE_NO_TOOLPATH'))
    event('retained_without_toolpath',name=op.Name,tool_parent='NONE',feed_policy='template_preserved')
   else:
    need(op.AskPathExists() and op.GetToolpathLength()>0,'NO_POSITIVE_PATH')
    event('generated',name=op.Name,length=op.GetToolpathLength())
  need([o.Name for o in program_group.GetMembers()]==[x['name'] for x in previous['data']['operations']]+[s['name'] for s in batch['operations'] if not s.get('source_geometry_rejected')],'PROGRAM_ORDER')
  out['ok']=True;out['toolpaths_complete']=not out.get('incomplete_operations');event('complete')
 except Exception as exc:
  import traceback
  out['error']=dict(type=type(exc).__name__,message=str(exc),traceback=traceback.format_exc());event('failure_residuals_retained')
 return out
