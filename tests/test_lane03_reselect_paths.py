"""Controller integration. All nine original failure cases are strict regressions."""
from pathlib import Path
import pytest
import WorkbenchMatch as workbench
import xc_hole_sequence_native as sequence
import xc_template_match as tm
from test_lane03_reselect import (analysis,csv_ref,graph_for,lookup,manual,moved,
                                   originals,placement,plain)


def data(ref):
    return dict(source_path=ref['path'],source_bytes=Path(ref['path']).read_bytes())


def test_index_controls_reach_both_actual_csv_readers(plain,csv_ref):
    a=analysis(plain)
    items,_=lookup(a,graph_for(a),csv_ref)
    assert workbench.other_rows(items[0],csv_ref,None,{},dict(H_001=1),a,{})[:2]==('diagnostic',2)
    result=sequence.match(a,1,data(csv_ref))
    assert result['status']=='matched' and result['rows'][0]['source']['line']==5


@pytest.mark.parametrize('kind',['eccentric','taper'])
def test_manual_fragment_probe(originals,kind):
    a=analysis(moved(originals[kind],placement('translated')))
    index,=[i for i,h in enumerate(a['holes'],1) if h['kind']=='through'
            and len(h['segments'])==1 and h['segments'][0]['diameter']==5.]
    plan=manual(a)
    assert not plan['operations'] and not plan['scope_complete']
    assert plan['hole_plan']==a['holes']
    assert [row['reason'] for row in plan['unsupported'] if row.get('bore_index')==index]==['AXIAL_SEGMENT_CONFLICT']


@pytest.mark.parametrize('fault',['axis','swapped_ends'])
def test_manual_stale_snapshot_probe(plain,csv_ref,fault):
    a=analysis(plain)
    items,_=lookup(a,graph_for(a),csv_ref)
    h=a['holes'][0]
    if fault=='axis':
        wall,=[f for f in a['faces'] if f['tag']==h['face_tags'][0]]
        wall['direction']=[1.,0.,0.]
    else:
        h['entry_face_tags'],h['exit_face_tags']=h['exit_face_tags'],h['entry_face_tags']
    tm.resolve_native_holes(items,csv_ref,a,{})
    assert not items[0]['rows'] and items[1]['rows']
    plan=manual(a)
    assert [op['bore_index'] for op in plan['operations']]==[2]
    op,=plan['operations']
    assert op['native_acceptance_pending'] is True and op['face_tags']==a['holes'][1]['face_tags']
    assert plan['hole_plan']==a['holes'] and not plan['scope_complete']
    reason='AXIAL_AXIS_CONFLICT' if fault=='axis' else 'AXIAL_END_CONFLICT'
    assert [row['reason'] for row in plan['unsupported'] if row.get('bore_index')==1]==[reason]
    assert reason in items[0]['errors']


@pytest.mark.parametrize('kind',['eccentric','taper'])
@pytest.mark.parametrize('path',['other_rows','sequence'])
def test_independent_index_probe(originals,csv_ref,kind,path):
    a=analysis(moved(originals[kind],placement('translated')))
    g=graph_for(a)
    items,_=lookup(a,g,csv_ref)
    it,=[it for it in items if it['kind']=='through_bore']
    assert not it['rows'] and 'AXIAL_SEGMENT_CONFLICT' in it['errors']
    indices={f['id']:f['hole_index'] for f in g['features']}
    if path=='sequence':
        result=sequence.match(a,indices[it['feature_id']],data(csv_ref))
        if result.get('rows'):
            assert result['status']=='matched' and result['rows'][0]['source']['line']==5
            raise AssertionError('Sequence matched an isolated D5 fragment from '+kind)
        assert result['status']!='matched'
        assert result['errors'][0]['code']=='AXIAL_SEGMENT_CONFLICT'
    else:
        result=workbench.other_rows(it,csv_ref,None,{},indices,a,{})
        if result:
            assert result[:2]==('diagnostic',2) and result[2][0]['line']==5
            raise AssertionError('Direct other_rows returned a D5 fragment row from '+kind)
        it['errors']=[]
        assert workbench.other_rows(it,csv_ref,None,{},indices,a,{}) is None


def test_swapped_equal_diameter_index_probe(plain,csv_ref):
    a=analysis(plain)
    items,_=lookup(a,graph_for(a),csv_ref)
    assert items[0]['face_tags']!=items[1]['face_tags']
    result=workbench.other_rows(items[0],csv_ref,None,{},dict(H_001=2),a,{})
    if result:
        assert result[:2]==('diagnostic',2) and result[2][0]['line']==5
        raise AssertionError('Direct other_rows accepted H_001 bound to index 2')
