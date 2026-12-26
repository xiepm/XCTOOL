"""Independent corner and open/failure fixtures for the probe review."""
import math
import pytest
import WorkbenchProbeReview as w


def _corner(p,shift=0.,wall=0.,missing=False):
    # Closed cross-sections of a concave and a convex 90-degree edge,
    # extended in Z. Signed distance to the complement is clamped to rays.
    x,y,z=p
    a=x-shift
    b=(wall-y) if missing else (y-wall)
    outside=a>0 and b>0
    code=1 if outside==missing else 2
    ip=(max(x,shift),wall,z)
    jp=(shift,max(y,wall) if not missing else min(y,wall),z)
    q=min((ip,jp),key=lambda v:math.dist(p,v))
    return [code,math.dist(p,q),q,0]


def _case(*,x=.005,shift=.008,wall=0.,missing=False,negate=False,oblique=False):
    def cad(p):return _corner(p,missing=missing)
    def surface(p):
        c,d,pt,_=cad(p)
        return [d,d,1,pt,0.]
    line=(.06,'100',0,'missing' if missing else 'stock',(x,0.,0.),(0.,1.,0.),-1 if missing else 1)
    lines=[line]
    if oblique:
        for kind in ('normal','oblique'):
            for side in (-1,1):
                lines.append((.06,'100',0,kind,line[4],line[5],side))
    ipw={p:_corner(p,shift=shift,wall=wall,missing=missing) for p in w._requests(lines)}
    if negate:
        for row in ipw.values():row[0]=1
    judged=w._judge(lines,(lambda p:cad(p)[0],surface),ipw)
    return judged


@pytest.mark.parametrize('missing',[True,False])
def test_local_grazing_corner_proves_entire_probe(missing):
    r,=_case(missing=missing)
    assert r['local_band_confirmed'] and len(r['intervals'])==w.SEGMENTS
    assert r['bracket'] and r['tip_bracket'] and all(q[2]for q in r['intervals'])
    assert all(p['reverse_cad'][1]<.06 for p in r['samples'])


def test_insufficient_corner_or_opposite_face_rejected():
    assert not _case(shift=.081)[0]['local_band_confirmed']
    assert not _case(shift=.060)[0]['local_band_confirmed']
    assert not _case(x=1.,wall=.061)[0]['local_band_confirmed']
    assert not _case(negate=True)[0]['local_band_confirmed']
    assert not _case(shift=0.)[0]['local_band_confirmed']


def test_directional_probe_gives_negative_evidence_on_real_wall_loss():
    assert not _case(x=1.,wall=-.062,missing=True)[0]['local_band_confirmed']
    records=_case(oblique=True)
    assert len(records)==5 and all(r['local_band_confirmed'] for r in records)
    assert not all(r['local_band_confirmed'] for r in _case(shift=.082,oblique=True))


def test_no_removal_without_correct_native_surface_distances():
    from types import SimpleNamespace as NS
    def bbox(tag):
        at={10:.01,11:.08}[tag]
        return [at,-2,-2,at,2,2]
    def dist(opt,zero,tag,has_guess,p,flag,guess):
        assert (opt,zero,has_guess,flag)==(2,0,1,0)
        q=[bbox(tag)[0],p[1],p[2]]
        return math.dist(p,q),p,q,0.
    model=NS(AskPointContainment=lambda p,tag:1,AskMinimumDist3=dist)
    session=NS(Modeling=model,ModlGeneral=NS(AskBoundingBox=bbox))
    nx=NS(UF=NS(UFSession=NS(GetUFSession=lambda: session)))
    body=NS(Tag=35,GetFaces=lambda:[NS(Tag=10),NS(Tag=11)])
    sign,query=w._native(dict(body=body,faces={10,11}),nx)
    assert sign([.07,0.,0.])==1
    assert query([.07,0.,0.])[2]==11
    model.AskMinimumDist3=lambda *args:(-1.,[0.]*3,[0.]*3,0.)
    with pytest.raises(ValueError):
        query([.07,0.,0.])


def test_failed_review_keeps_all_raw_findings(tmp_path,monkeypatch):
    from types import SimpleNamespace as NS
    import sys
    monkeypatch.setitem(sys.modules,'WorkbenchPaths',NS(PYTHON='unavailable'))
    orig=[dict(stock=2,missing=3)]
    after,summary=w.review({},None,tmp_path,'cleanup',orig,[1])
    assert after==orig and after[0]['stock']==2 and after[0]['missing']==3
    assert 'error' in summary and not summary['oblique_ok'] and not summary['production_release']



def test_straight_edge_must_be_checked_between_vertices():
    edge=[dict(tag=9,vertices=[[0.,0.,0.],[1.,0.,0.]],linear=True)]
    def closest(p):
        height=min(p[0],1.-p[0],.09)
        return height,(p[0],p[1],height)
    result=w.linear_audit(edge,closest)
    assert not result['passed'] and result['records'][0]['maximum_observed']==.09
    assert w.linear_audit(edge,lambda p:(.04,(p[0],p[1],.04)))['passed']
    assert not w.linear_audit(edge,lambda p:(.06,(p[0],p[1],.06)))['passed']


def test_acute_and_right_angle_marks_split_by_geometry():
    from WorkbenchIndexed import sharp_floors
    def line(p,q):
        return dict(linear=True,vertices=[p,q])
    faces={111:dict(edge_tags=[6,4]),321:dict(edge_tags=[6,7])}
    a=(123.,-72.,23.)
    b=(124.,-72.,23.)
    edges={6:line(a,b),4:line((124.,-71.,23.),a),7:line((123.,-71.,23.),a)}
    assert sharp_floors([321,111],faces,edges)==[111]


def test_catalog_neck_length_does_not_extend_the_cutting_edge():
    import WorkbenchCatalogCutters as catalog
    for code in ['08-00200-01003','08-00200-03060']:
        t=catalog.spec(code)
        fields=catalog.fields(t)
        assert fields['ReliefDiameterBuilder']<fields['TlDiameterBuilder']
        assert fields['TlFluteLnBuilder']+fields['ReliefLengthBuilder']==pytest.approx(t['reach_mm'])
        assert fields['TlFluteLnBuilder']<t['reach_mm']<t['stickout']
