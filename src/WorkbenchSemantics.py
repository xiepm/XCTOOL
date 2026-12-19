"""Transfer explicit native manufacturing semantics into the bounded Mosm profile."""
import NXOpen as nx
import NXOpen.Features,NXOpen.UF
import MosmNative as m

def thread_rows(part):
 rows=[]
 for feature in part.Features:
  if not isinstance(feature,nx.Features.Thread):continue
  b=part.Features.CreateThreadBuilder(feature)
  try:
   face=b.CylindricalFace.Value
   rows.append(dict(feature=int(feature.Tag),face=int(face.Tag),diameter=float(b.MajorDiameterExp.Value),
    pitch=float(b.PitchExp.Value),depth=float(b.ThreadLength.Value),pilot=float(b.TapDrillDiameterExp.Value),
    hand=str(b.ThreadHandedness),supported=abs(b.MajorDiameterExp.Value-8)<1e-6 and abs(b.PitchExp.Value-1.25)<1e-6
     and abs(b.ThreadLength.Value-15)<1e-6 and abs(b.TapDrillDiameterExp.Value-6.8)<1e-6
     and b.ThreadHandedness==nx.Features.ThreadBuilder.Handedness.RightHand))
  finally:b.Destroy()
 return rows

def transfer_threads(part,session):
 rows=thread_rows(part)
 m.require(all(r['supported'] for r in rows),'原生螺纹含当前派生模板未覆盖的规格；请在模圣中明确配置后再生成')
 faces={int(f.Tag):f for body in part.Bodies for f in body.GetFaces()}
 changes=[]
 mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCtool native thread semantics')
 try:
  for r in rows:
   face=faces[r['face']]
   old=face.GetUserAttributeAsString('XCWB_THREAD',nx.NXObject.AttributeType.String,-1) if face.HasUserAttribute('XCWB_THREAD',nx.NXObject.AttributeType.String,-1) else None
   value='M8x1.25_R_DEPTH15'
   if old!=value:
    face.SetUserAttribute('XCWB_THREAD',-1,value,nx.Update.Option.Now)
    changes.append(dict(face=r['face'],before=old,after=value))
 except Exception:session.UndoToMark(mark,None);raise
 return dict(native_threads=rows,changes=changes)

def selected_surfaces(part,session):
 sm=nx.UI.GetUI().SelectionManager
 faces=[sm.GetSelectedTaggedObject(i) for i in range(sm.GetNumSelectedObjects())]
 m.require(faces and all(isinstance(f,nx.Face) and f.OwningPart.Tag==part.Tag for f in faces),'先在 NX 中选择要加工的曲面面对象')
 uf=nx.UF.UFSession.GetUFSession()
 m.require(all(uf.Modeling.AskFaceData(f.Tag)[0]!=22 for f in faces),'所选对象含平面，请单独选择曲面')
 mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCtool reviewed curved region')
 try:
  changes=[]
  for face in faces:
   changes.append(dict(face=int(face.Tag),before_color=face.Color,after_color=109))
   if not face.HasUserAttribute('XCWB_ORIGINAL_COLOR',nx.NXObject.AttributeType.String,-1):
    face.SetUserAttribute('XCWB_ORIGINAL_COLOR',-1,str(face.Color),nx.Update.Option.Now)
   face.Color=109;face.Highlight()
  return changes
 except Exception:session.UndoToMark(mark,None);raise
