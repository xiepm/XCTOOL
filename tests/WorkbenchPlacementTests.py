"""Small coordinate-free checks of clipped circular mouths, not CAM qualification."""
import math
from types import SimpleNamespace as NS
import pytest
import WorkbenchPlacement as pose
import WorkbenchFeatureMap as fmap
import xc_trimmed_profile as trim

Z=(0,0,1)
BACK=(0,0,-1)


def sample(n=2):
    faces=[];edges=[]
    def face(k,**kw):
        f=dict(tag=len(faces)+1,edge_tags=[],uf_type=k,direction=Z,**kw)
        faces.append(f)
        return f
    def link(x,y,center=None,radius=None,angle=math.tau):
        e=dict(tag=len(edges)+1,body_tag=40,face_tags=[x['tag'],y['tag']])
        if center:e['arc_geometry']=dict(center=center,radius=radius,axis=Z,sweep_radians=angle)
        edges.append(e)
        for f in (x,y):f['edge_tags'].append(e['tag'])
    def arc(radius,sense,angle,center):
        return face(16,sense=sense,radius=radius,uv_bounds=(0,angle,0,1),point=center)
    top=face(22,normal=Z,point=[0,0,0])
    bottom=face(22,normal=BACK,point=[0,0,-2])
    for i in range(n):
        x=i*10
        pipe=arc(1,-1,math.tau,[x,0,-2])
        cone=face(17,sense=-1,radius2=math.pi/4)
        fillet=face(19,radius=1.5,radius2=.75)
        end=arc(.75,-1,math.pi,[x,2,-2])
        inner=arc(1.25,1,math.pi/2,[x,4,-2])
        outer=arc(2.75,-1,math.pi/2,[x,4,-2])
        link(pipe,cone,[x,0,-1],1)
        link(pipe,bottom,[x,0,-2],1)
        link(cone,top,[x,0,0],2,1.6*math.pi)
        link(cone,fillet)
        link(end,bottom,[x,2,-2],.75,math.pi)
        link(end,fillet)
        for wall in (inner,outer):
            link(wall,end)
            link(wall,fillet)
    return dict(faces=faces,edges=edges,body_tag=40)


def test_divide_profile_retaining_both_sides_of_intersection():
    a=sample()
    b=trim.Body(a)
    pairs=trim.groups(b)
    assert len(pairs)==2 and trim.can_scope(b,pairs)
    assert pose.hint(a)[0]==Z and not pose.hint(a)[2]
    first,(slot,v)=pairs[0]
    assert first['depth_mm']==2 and first['shoulder_depth_mm']==1
    assert v['width_mm']==1.5 and v['crossing_face_tags']==[4] and slot=={5,6,7,8}
    assert first['crossing_face_tags']==[5]
    assert '入口 Ø4 × 90°' in fmap.detail(dict(kind='clipped_countersink',role='hole',descriptor=first),{})[1]
    assert '局部槽宽 1.5' in fmap.detail(dict(kind='curved_opening',role='frame',descriptor=v),{})[1]
    # An unexplained surface disallows restricting native searches.
    a['faces'].append(dict(uf_type=43,tag=500,edge_tags=[]))
    assert not trim.can_scope(trim.Body(a),pairs)


@pytest.mark.parametrize('fault',['ring','aperture','reversed','axis','flare','half','width','origin','invalid'])
def test_partial_evidence_does_not_invent_a_port_or_recommend_an_axis(fault):
    a=sample()
    e=a['edges'];f=a['faces']
    if fault=='ring':e[0]['arc_geometry']['sweep_radians']=math.pi
    if fault=='aperture':e[2]['arc_geometry']['sweep_radians']=math.tau
    if fault=='reversed':f[2]['sense']=1
    if fault=='axis':f[3]['direction']=(1,0,0)
    if fault=='flare':f[3]['radius2']=.48
    if fault=='half':e[4]['arc_geometry']['sweep_radians']=.4
    if fault=='width':f[6]['radius']=1.2
    if fault=='origin':f[6]['point'][0]+=1
    if fault=='invalid':e[1]['body_tag']=999
    b=trim.Body(a)
    pairs=trim.groups(b)
    # A wrong-body edge also invalidates the common exit plane of both holes.
    assert len(pairs)==(0 if fault=='invalid' else 1) and not trim.can_scope(b,pairs)
    assert pose.hint(a) is None


def test_preserve_other_operations_and_conflicts():
    b=trim.Body(sample(1))
    pairs=trim.groups(b)
    old=dict(kind='unknown_bore',face_tags=[3,4],feature_id='A',status='unsupported',rows=[])
    inv=dict(instance_faces=[],unexplained=list(b.faces))
    g=dict(face_tags=[3,4],axis='+Z',types=['STEP1HOLE'],feature_ids=[],link='conflict')
    partial=dict(g,face_tags=[3])
    report=dict(regions=[g,partial],face_inventory=inv)
    block=dict(kind='other',face_tags=[5],rows=['retain'])
    def refuse(*args):raise AssertionError('Should not replace occupied geometry')
    trim.supplement(b,pairs,[old,block],report,{},refuse)
    assert g['initial_link']=='conflict' and g['link']=='exact' and partial['link']=='conflict'
    assert old['kind']=='clipped_countersink' and not old['execution_ready']
    assert block['rows']==['retain'] and inv['instance_faces']==[3,4]


def test_composite_does_not_promote_a_pocket():
    a=sample(1)
    body=trim.Body(a)
    for t in (7,8):
        body.faces[t].update(radius=3.,bounds=[-4,-4,0,4,4,1],sense=-1)
        body.adj[t][100+t]=1
        body.adj[1][100+t]=t
    items=[dict(face_tags=[i],feature_id=str(i),kind='rim_land' if i!=1 else 'profile_skin') for i in [1,7,8]]
    dims=dict(DEPTH=1.,DIAMETER_1=6.,X_POSITION=0.,Y_POSITION=4.)
    g=dict(axis='+Z',link='unassigned',face_tags=[1,7,8],types=['STEP1POCKET'],native_values=dims)
    mismatch=dict(g,native_values=dict(dims,DEPTH=.1))
    trim.link_shallow_pockets(body,items,dict(regions=[g,mismatch]))
    assert g['link']=='composite' and set(g['feature_ids'])=={'1','7','8'}
    assert mismatch['link']=='unassigned' and len(items)==3


def test_only_proper_rotations():
    for i in range(3):
        for sign in (-1,1):
            a=tuple(sign*int(k==i) for k in range(3))
            x,y,z=pose.rotation(a)
            assert z==a and tuple(x[(j+1)%3]*y[(j+2)%3]-x[(j+2)%3]*y[(j+1)%3] for j in range(3))==a
    for bad in [(0,0,0),(1,1,1),(.6,.8,0)]:
        with pytest.raises(ValueError):pose.rotation(bad)


def test_require_one_unmodified_setup(monkeypatch):
    import WorkbenchDatum as datum
    parent=NS(Name='MCS_MAIN',Tag=1)
    child=NS(Name='MCS_LOCAL',Tag=2,GetParent=lambda:parent)
    frames=[parent,child]
    monkeypatch.setattr(datum,'frames',lambda _:frames)
    desc=dict(main=False,basis=(1,0,0,0,1,0,0,0,1),origin=(0,0,0))
    monkeypatch.setattr(datum,'describe',lambda *args:desc)
    valid=lambda:pose.initial_setup(None,None,dict(mcs_tag=1,mcs_origin=[0,0,0]))
    assert valid()
    desc['origin']=(0,1,0)
    assert not valid()
    desc['origin']=(0,0,0)
    child.GetParent=lambda:None
    assert not valid()
    frames.pop()
    assert valid()


def test_placement_options_and_cancel():
    class Block:
        def SetEnumMembers(self,options):self.values=options
    class Dialog:
        import xml.etree.ElementTree as ET
        from WorkbenchPaths import XC
        controls={node.get('id'):Block() for node in ET.parse(
            XC/'Application/dlxs'/pose.Pick.DIALOG).iter('item')}
        TopBlock=NS(FindBlock=controls.__getitem__)
        def __getattr__(self,k):return lambda cb:setattr(self,k[3:-7],cb)
        def Launch(self):
            self.Initialize()
            b=self.controls['enumPlacement']
            b.ValueAsString=b.values[-1]  # Simulate NX restoring the previous part after Initialize.
            self.DialogShown()
            assert b.ValueAsString==b.values[0] and '旋至' in self.controls['labelSourceStatus'].Label
            b.ValueAsString=b.values[self.index]
            self.Update(b)
            assert self.EnableOKButton()
            assert ('保持原' in self.controls['labelSourceStatus'].Label)==(b.ValueAsString==b.values[-1])
            assert self.Ok()==0
            return self.response
        def Dispose(self):self.disposed=True
    dlg=Dialog()
    nx=NS(UI=NS(GetUI=lambda:NS(CreateDialog=lambda path:dlg)),
          BlockStyler=NS(BlockDialog=NS(DialogResponse=NS(Ok=1))))
    dlg.response=1
    for dlg.index,axis in enumerate(((0,-1,0),(0,1,0),Z)):
        assert pose.Pick(nx,(0,-1,0),'sample').run()==axis and dlg.disposed
    dlg.index=1
    assert pose.Pick(nx,BACK,'sample').run()==Z
    assert pose.Pick(nx,(0,-1,0),'sample',ports=((1,0,0),)).run()==(0,1,0)
    dlg.index=2
    assert pose.Pick(nx,(0,-1,0),'sample',ports=((1,0,0),)).run()==(1,0,0)
    dlg.index=1
    assert pose.Pick(nx,(0,-1,0),'sample',two_sided=False).run()==Z
    dlg.response=0
    assert pose.Pick(nx,BACK,'sample').run() is None
