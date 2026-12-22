"""Shared v4 draft/apply actions backed by NX objects; WCS is never assigned."""
import math,time
import MosmNative as m
FIELDS={
'origin':['MCS名称','原点X(mm)','原点Y(mm)','原点Z(mm)','X轴X','X轴Y','X轴Z','Y轴X','Y轴Y','Y轴Z','坐标号1=G54至6=G59'],
'clearance':['MCS名称','安全平面高度(MCS Z/mm)'],
'requirements':['材料','数量','图纸版本','公差要求','表面要求','特殊要求'],
'resources':['机床标识','控制器型号','夹具标识','装夹说明']}
def group(setup,name):
 hits=[g for g in setup.CAMGroupCollection if g.Name==name]
 m.require(len(hits)==1,'MCS 名称不存在或不唯一')
 g=hits[0];b=setup.CAMGroupCollection.CreateMillOrientGeomBuilder(g)
 m.require(b.Mcs is not None,'所选对象不是已定义 MCS')
 return g,b
def read_mcs(setup,name):
 g,b=group(setup,name)
 try:
  o=b.Mcs.Origin;a=b.Mcs.Orientation.Element
  return [name]+[str(v) for v in (o.X,o.Y,o.Z,a.Xx,a.Xy,a.Xz,a.Yx,a.Yy,a.Yz)]+[str(b.FixtureOffsetBuilder.Value)]
 finally:b.Destroy()
def affected(setup,g,cam):
 ops=[]
 for op in setup.CAMOperationCollection:
  p=op.GetParent(cam.CAMSetup.View.Geometry);seen=set()
  while p and int(p.Tag) not in seen:
   if p.Tag==g.Tag:ops.append(op);break
   seen.add(int(p.Tag));p=p.GetParent()
 return ops
def apply_geometry(kind,values,part,nx,session):
 setup=part.CAMSetup;g,b=group(setup,values[0]);mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCtool '+kind)
 try:
  v=[float(x) for x in values[1:]]
  m.require(all(math.isfinite(x) for x in v),'数值必须有限')
  if kind=='origin':
   m.require(len(v)==10,'坐标字段数量不符')
   m.require(v[9].is_integer() and 1<=v[9]<=6,'坐标号须为1至6（G54至G59）')
   xx,yy=v[3:6],v[6:9]
   norm=lambda a:math.sqrt(sum(x*x for x in a))
   m.require(abs(norm(xx)-1)<1e-6 and abs(norm(yy)-1)<1e-6 and abs(sum(x*y for x,y in zip(xx,yy)))<1e-6,'X/Y 轴须为互相垂直的单位向量')
   cs=part.CoordinateSystems.CreateCoordinateSystem(nx.Point3d(*v[:3]),nx.Vector3d(*xx),nx.Vector3d(*yy))
   b.McsLocationMode=nx.CAM.OrientGeomBuilder.McsLocationModes.Specify
   b.Mcs=cs
   b.FixtureOffsetBuilder.Value=int(v[9])
  else:
   m.require(len(v)==1,'安全高度字段数量不符')
   import NXOpen.UF
   uf=nx.UF.UFSession.GetUFSession()
   o=b.Mcs.Origin;a=b.Mcs.Orientation.Element;normal=[a.Zx,a.Zy,a.Zz];origin=[o.X,o.Y,o.Z]
   # Bound all target/check solids by their face boxes in this MCS; this is a clearance envelope, not collision simulation.
   heights=[]
   import itertools
   for body in part.Bodies:
    if body.IsSolidBody:
     for face in body.GetFaces():
      box=uf.Modeling.AskFaceData(face.Tag)[3]
      for xyz in itertools.product(*[(box[i],box[i+3]) for i in range(3)]):
       heights.append(sum((xyz[i]-origin[i])*normal[i] for i in range(3)))
   m.require(heights and v[0]>max(heights)+0.01,'安全平面必须高于当前实体包络')
   point=[origin[i]+v[0]*normal[i] for i in range(3)]
   plane=part.Planes.CreatePlane(nx.Point3d(*point),nx.Vector3d(*normal),nx.SmartObject.UpdateOption.AfterModeling)
   cb=b.TransferClearanceBuilder
   cb.ClearanceType=nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane;cb.PlaneXform=plane
  b.Commit()
  if kind=='origin' and all(abs(a-z)<1.e-8 for a,z in zip(v[3:9],[1.,0.,0.,0.,1.,0.])):
   import WorkbenchDatum as datum
   datum.remember(part,nx,g)
  session.CAMSession.SetMcsDisplay(True)
  if kind=='clearance':plane.SetVisibility(nx.SmartObject.VisibilityOption.Visible)
  ops=affected(setup,g,nx.CAM)
  if ops:setup.DeleteToolPath(ops)
  return len(ops)
 except Exception:
  session.UndoToMark(mark,None);raise
 finally:b.Destroy()
def dispatch(kind,mode,values,state,live,nx,session,part,snapshot):
 m.require(part is not None,'没有当前 NX 工程')
 from WorkbenchActions import pending_message
 m.require(not state.get('pending'),pending_message(state))
 if mode=='read':
  if kind in ('origin','clearance'):
   setup=part.CAMSetup
   import WorkbenchDatum as datum
   name=datum.resolve(part,nx,setup).Name
   data=read_mcs(setup,name) if kind=='origin' else [name,'']
   if kind=='clearance':
    g,b=group(setup,name)
    try:
     cb=b.TransferClearanceBuilder;p=cb.PlaneXform
     if p and str(cb.ClearanceType)==str(nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane):
      o=b.Mcs.Origin;a=b.Mcs.Orientation.Element;q=p.Origin
      data[1]=str((q.X-o.X)*a.Zx+(q.Y-o.Y)*a.Zy+(q.Z-o.Z)*a.Zz)
    finally:b.Destroy()
  else:data=state.get(kind,['']*len(FIELDS[kind]))
  state['draft']=dict(kind=kind,before=snapshot(part,nx,live),values=data,time=time.time())
  return list(zip(FIELDS[kind],data))
 m.require(mode=='apply','未知草稿动作')
 draft=state.get('draft');data=values.split('\t')
 m.require(draft and draft['kind']==kind and draft['before']==snapshot(part,nx,live),'工程已变化，请重新读取草稿')
 m.require(len(data)==len(FIELDS[kind]),'输入字段数量不符')
 m.require(all('\n' not in x and '\r' not in x and len(x)<2000 for x in data),'字段内容无效')
 if kind in ('origin','clearance'):
  count=apply_geometry(kind,data,part,nx,session)
  msg='已应用并回读 MCS；%d 道受影响工序需重新生成刀路'%count
  state.pop('post_binding',None)
 else:
  if kind=='requirements' and data[1]:m.require(data[1].isdigit() and int(data[1])>0,'数量必须为正整数')
  state[kind]=data
  for label,value in zip(FIELDS[kind],data):part.SetUserAttribute('XCWB_'+label,-1,value,nx.Update.Option.Now)
  msg='已保存任务资料；设备文字记录不代表已绑定仿真机床' if kind=='resources' else '已保存加工要求'
 state['events'].append(dict(action_id=kind,actual_provider='INTERNAL',implementation_ref='NXOpen',before=draft['before'],after=snapshot(part,nx,live),values=data,time=time.time()))
 state.pop('draft',None)
 return [('',msg)]
