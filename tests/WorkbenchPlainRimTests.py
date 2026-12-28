"""No inferred precision or thread intent from an overlapping diameter."""
from pathlib import Path
import sys

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]/k) for k in ('src','runtime/xc','runtime/p08')]
import WorkbenchCsvDrills as dr


def pair(intent=None, line=757):
    src=dict(sha256=dr.rim.STEEL,path='rear.csv')
    def hit(n, title):
        return dict(source=dict(src,line=n),name=title,status='unknown',tier='generic',
                    diagnostics=['CONICAL_ENTRY_DEPTH_FILTER_UNQUALIFIED'],depth_filter_enabled=True,
                    block_id=src['sha256']+':'+str(n),segment_line=n+4,row_lines=[n+8])
    def face(t):
        return dict(tag=t,attributes_complete=True,attributes={},
                    attribute_readback=dict(unsupported_or_duplicate_titles=[],source='NXObject.GetUserAttributes'))
    cylinder, rim = face(11),face(12)
    if intent is not None:
        cylinder['attributes'][dr.back.TITLE]=intent
    segment=dict(face_tag=11,attributes_complete=True,attributes=dict(cylinder['attributes']))
    item=dict(role='hole',kind='countersunk_through_bore',threads=[],feature_id='H',source=src,
              status='unknown',errors=['UNRESOLVED_CONDITIONAL_CANDIDATES'],face_tags=[11,12],
              descriptor=dict(seed_face_tags=[11],cone_face_tags=[12]))
    match=dict(source=src,status='unknown',errors=list(item['errors']),source_identity_verified=True,
               feature=dict(segments=[segment]),candidates=[hit(407,'精孔D10穿'),hit(line,dr.rim.CONTOURS[line][0])])
    plan=dict(original_hole_matches={'H':match},analysis=dict(faces=[cylinder,rim]),workbench_binding={})
    return plan,item,src


def test_plain_requires_its_own_evidence():
    with pytest.raises(ValueError,match='PLAIN_RIM_ONLY'):
        dr.candidate(*pair())
    for code in ('','REAM','REAMED_RIM_ONLY','THREAD_PILOT_ONLY','plain'):
        with pytest.raises(ValueError):
            dr.candidate(*pair(code))


@pytest.mark.parametrize('line',sorted(dr.rim.CONTOURS))
def test_plain_contour_selection_follows_original_key(line):
    plan,item,src=pair('PLAIN_RIM_ONLY',line)
    assert dr.candidate(plan,item,src)['row_lines']==[line+8]
    plan['original_hole_matches']['H']['candidates'].reverse()
    assert dr.candidate(plan,item,src)['row_lines']==[line+8]


@pytest.mark.parametrize('case',['cone','duplicate','missing','threads','intent','segment',
                                 'geometry','two','rejected','foreign','row','unproven'])
def test_reject_conflicts(case):
    p,item,src=pair('PLAIN_RIM_ONLY')
    m=p['original_hole_matches']['H']
    a,b=p['analysis']['faces']
    hit=m['candidates'][1]
    if case=='cone':b['attributes'][dr.back.TITLE]='PLAIN_RIM_ONLY'
    if case=='duplicate':a['attribute_readback']['unsupported_or_duplicate_titles']=[dr.back.TITLE]
    if case=='missing':a['attributes_complete']=False
    if case=='threads':m['feature']['threads']=['M10']
    if case=='intent':p['workbench_binding']['hole_intents']=['M10']
    if case=='segment':m['feature']['segments'][0]['attributes']={}
    if case=='geometry':m['feature']['segments'][0]['face_tag']=12
    if case=='two':m['candidates'].append(hit.copy())
    if case=='rejected':hit['status']='rejected'
    if case=='foreign':hit['source']['sha256']='other'
    if case=='row':hit['row_lines']=[415]
    if case=='unproven':m['source_identity_verified']=False
    with pytest.raises(ValueError):
        dr.candidate(p,item,src)
