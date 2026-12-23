"""Batch NX import/readback for independent coupons. No postprocessor calls."""
from pathlib import Path
import json,sys,hashlib,traceback
import NXOpen as nx, NXOpen.CAM,NXOpen.Features,NXOpen.Layer,NXOpen.UF
root=Path(sys.argv[1])
sys.path[:0]=[str(root/'src'),str(root/'dist/v0523'),str(root/'runtime/xc')]
import complex_cam as cc,xc_native_features as native,xc_feature_recognition as features

def inspect(part,case):
    geo=case['geometry']
    body,=[b for b in part.Bodies if b.IsSolidBody]
    faces={int(f.Tag):f for f in body.GetFaces()}
    def analysis():
        res=cc.analyze(part)
        if not res['ok']:raise ValueError(str(res['errors']))
        a=res['analysis']
        native.enrich(body,a)
        return a
    a=analysis()
    if abs(a['native_volume_mm3']-case['model']['volume_mm3'])>max(.005,case['model']['volume_mm3']*.00005):
        raise ValueError('NX solid volume mismatch')
    changed=False
    def mark(face,color,pair):
        nonlocal changed
        obj=faces[face['tag']]
        if color:obj.Color=int(color)
        if pair and pair[0]:obj.SetUserAttribute(pair[0],-1,pair[1],nx.Update.Option.Now)
        changed=True
    for seg in geo.get('segments',[]):
        if seg['color'] or seg['attribute'][0]:
            cyl,=[t for t in a['faces'] if t['uf_type']==16 and abs(2*t['radius']-seg['d'])<1.e-4]
            mark(cyl,seg['color'],seg['attribute'])
    if geo.get('color'):
        floor,=[t for t in a['faces'] if t['uf_type']==22 and t['normal'][2]>.9999 and abs(t['bounds'][2]-a['bounds'][5]+geo['depth'])<.001]
        mark(floor,geo['color'],None)
    if geo.get('colors'):
        spheres=sorted([t for t in a['faces'] if t['uf_type']==18],key=lambda t:t['bounds'][0])
        if len(spheres)!=len(geo['colors']):raise ValueError('surface count')
        for face,color in zip(spheres,geo['colors']):mark(face,color,None)
    if changed:a=analysis()
    graph=features.recognize_extended(a)
    return dict(analysis=a,automatic_features=graph)

def run():
    folder=Path(sys.argv[2])
    out=Path(sys.argv[3]);out.mkdir(exist_ok=True)
    start=int(sys.argv[4]);stride=int(sys.argv[5])
    session=nx.Session.GetSession()
    if not session.IsBatch or session.Parts.Work:raise ValueError('Requires clean batch NX')
    unique={q['model']['step']:q for q in json.loads((folder/'cases.json').read_bytes())}
    cases=sorted(unique.values(),key=lambda q:(q['role']!='frame',q['geometry']['kind'],q['id']))
    for case in cases[start::stride]:
        source=folder/case['model']['step']
        path=out/source.with_suffix('.prt').name
        receipt=path.with_suffix('.json')
        if receipt.exists() and path.exists():
            prior=json.loads(receipt.read_bytes())
            if (prior['step_sha256']!=case['model']['sha256'] or
                prior['step_sha256']!=hashlib.sha256(source.read_bytes()).hexdigest() or
                prior['part_sha256']!=hashlib.sha256(path.read_bytes()).hexdigest()):
                raise ValueError('stale receipt: '+str(receipt))
            continue
        if path.exists():raise ValueError('Do not overwrite '+str(path))
        if hashlib.sha256(source.read_bytes()).hexdigest()!=case['model']['sha256']:raise ValueError(source)
        part=session.Parts.NewDisplay(str(path),nx.Part.Units.Millimeters)
        try:
            importer=session.DexManager.CreateStep242Importer()
            try:
                importer.ImportTo=nx.Step242Importer.ImportToOption.WorkPart
                importer.SetMode(nx.BaseImporter.Mode.NativeFileSystem)
                importer.InputFile=str(source)
                importer.OutputFile=''
                importer.ProcessHoldFlag=True
                importer.SewSurfaces=True
                importer.ObjectTypes.Solids=True
                importer.ObjectTypes.Surfaces=True
                importer.ObjectTypes.Curves=False
                importer.Commit()
            finally:importer.Destroy()
            data=inspect(part,case)
            status=part.Save(nx.BasePart.SaveComponents.TrueValue,nx.BasePart.CloseAfterSave.FalseValue)
            try:
                if status.NumberUnsavedParts:raise ValueError('save')
            finally:status.Dispose()
            data.update(step_sha256=case['model']['sha256'],part_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            receipt.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),'utf8')
        except Exception:
            path.with_suffix('.error').write_text(traceback.format_exc(),'utf8')
        finally:part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    (out/('worker%d.txt'%start)).write_text('done','utf8')
if __name__=='__main__':run()
