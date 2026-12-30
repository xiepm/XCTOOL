"""Pre-generation bore provenance and read-only replay tests (no NX)."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

import WorkbenchCatalogCutters as catalog
import WorkbenchIndexed as indexed
import WorkbenchIndexedTrace as trace


def _fixture(monkeypatch):
    source = dict(feature_id='H_010', kind='indexed_cone_bore', face_tags=[807],
                  level='P5', stages=[], dimensions=dict(depth_mm=7.0, diameter_mm=2.5))
    plan = dict(config={}, process_lookup=dict(items=[source], tool_library=dict(
        path='not-a-local-file', sha256=catalog.V9)), analysis=dict(faces=[dict(tag=807)]))
    job = dict(strategy='opposed', holes=[source], fixtures=[dict(station=1, axis=[0, 0, 1], support=[0, 0, 1])])
    cutter = catalog.spec('9007230060000')
    sg = dict(face_tag=807, diameter=2.5, axis=(0, 0, 1), center=[-3., 2., 10.], depth=7.)
    template = dict(subtypes=['SPOT_DRILLING'], sha256='3' * 64)
    stage = indexed.hole_stage(template, 'SPOT_DRILLING')
    def choose(p, local, faces):
        assert p['analysis']['faces'][0] == faces[807]
        assert p['process_lookup']['tool_library']['path'] == 'not-a-local-file' or (
            Path(p['process_lookup']['tool_library']['path']).name == 'XCWB_V9_Complex.ms')
        assert local is not job
        local['port_routes'] = {'trace_private': True}
        return [(local['holes'][0], sg, [(sg, 'SPOT_DRILLING', cutter, .875)])]
    monkeypatch.setattr(indexed, 'hole_jobs', choose)
    monkeypatch.setattr(indexed, 'hole_template', lambda: template)
    monkeypatch.setattr(indexed, 'component', lambda _: job)
    before = deepcopy((plan, job))
    decision = trace.prepare(plan, job)
    assert (plan, job) == before
    name = 'SRC_DR_001_1'
    expected = decision['rows'][0]
    assert expected['lookup_subtypes'] == [] and expected['decisions'][0]['name'] == name
    target = dict(tool=cutter, segment=dict(sg, depth=.875, feature_drill=True), feature_drill=True)
    attempt = dict(name=name, index=1, retained=True, stage=deepcopy(stage), tool=cutter['selected_id'])
    step = dict(name=name, index=1, targets=[target], stage=deepcopy(stage), attempts=[attempt])
    row = dict(source, axis=sg['axis'], rule='INDEXED_indexed_cone_bore', stages=[stage], native=[step])
    state = dict(rows=[row], catalog={'ms_cam_hole': template}, multiside=dict(
        job, links={'H_010': [name]}))
    record = dict(name=name, subtype='SPOT_DRILLING', tool_id=cutter['selected_id'],
                  hole_diameter=2.5, depth=.875)
    pre = dict(items=[dict(record=record)], indexed_hole_sources=decision)
    return json.loads(json.dumps(dict(plan=plan, stages=state, preflight=pre)))


def test_source_before_native_and_after_reopen(monkeypatch):
    docs = _fixture(monkeypatch)
    pre = docs['preflight']
    assert trace.validate(pre['indexed_hole_sources'], docs['stages'], pre) == {'SRC_DR_001_1': 'H_010'}
    assert not docs['plan']['process_lookup']['items'][0]['stages']


def test_report_only_shows_bound_preflight(monkeypatch, tmp_path):
    import WorkbenchIntersection as review
    import hashlib
    docs = _fixture(monkeypatch)
    path = tmp_path / 'preflight.json'
    raw = json.dumps(docs['preflight']).encode()
    path.write_bytes(raw)
    plan, state = docs['plan'], docs['stages']
    state['preflight_sha256'] = hashlib.sha256(raw).hexdigest()
    report = review.bore_evidence(plan, state, tmp_path)
    assert '1 个孔由多面规划补充 1 道' in report and 'SRC_DR_001_1' in report
    path.write_bytes(raw + b' ')
    assert 'SRC_DR_001_1' not in review.bore_evidence(plan, state, tmp_path)
    path.write_bytes(raw)
    plan['process_lookup']['items'][0]['kind'] = 'unknown'
    assert '需重新核对' in review.bore_evidence(plan, state, tmp_path)


def test_indexed_sample_keeps_review_only():
    from jsonschema import Draft202012Validator
    path = Path(__file__).resolve().parents[1] / 'schemas'
    schema = Draft202012Validator(json.loads((path / 'xc_preflight.schema.json').read_bytes()))
    sample = json.loads((path / 'xc_preflight.indexed.example.json').read_bytes())
    schema.validate(sample)
    sample['indexed_hole_sources']['production_release'] = True
    assert not schema.is_valid(sample)


@pytest.mark.parametrize('fault', ['face', 'kind', 'index', 'order', 'depth', 'tool', 'template',
                                   'targets', 'stage', 'precheck', 'axis', 'diameter', 'source'])
def test_indexed_trace_rejects_changed_targets(monkeypatch, fault):
    docs = _fixture(monkeypatch)
    state, pre = docs['stages'], docs['preflight']
    r = state['rows'][0]
    step = r['native'][0]
    target = step['targets'][0]
    if fault == 'face':
        r['face_tags'][0] += 1
    elif fault == 'kind':
        r['kind'] = 'radial_through_bore'
    elif fault == 'index':
        step['index'] = True
    elif fault == 'order':
        step['name'] = 'SRC_DR_002_1'
    elif fault == 'depth':
        target['segment']['depth'] += 1.
    elif fault == 'tool':
        target['tool']['selected_id'] += '0'
    elif fault == 'template':
        step['stage']['native_sha256'] = '0' * 64
    elif fault == 'targets':
        step['targets'].append(deepcopy(target))
    elif fault == 'stage':
        r['stages'][0]['subtype'] = 'DRILLING'
    elif fault == 'precheck':
        pre['items'][0]['record']['depth'] += 1.
    elif fault == 'axis':
        target['segment']['axis'][2] = -1
    elif fault == 'diameter':
        r['dimensions']['diameter_mm'] = 2.51
    else:
        r['feature_id'] = 'H_011'
    with pytest.raises(ValueError):
        trace.validate(pre['indexed_hole_sources'], state, pre)


def test_replay_requires_independent_trace_and_derived_input(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    import verify_trial_parameters as verify
    docs = _fixture(monkeypatch)
    pre = docs['preflight']
    original_rows = deepcopy(pre['items'])
    monkeypatch.setattr(indexed, 'check_hole_frames', lambda s: None)
    monkeypatch.setattr(verify.preflight, 'plan', lambda p, j: dict(items=deepcopy(original_rows)))
    result = {}
    links, candidates = verify._indexed_sources(docs, result)
    assert result['indexed_hole_trace']['without_lookup'] == ['H_010']
    assert tuple(candidates) == ('SRC_DR_001_1',)
    assert tuple(verify._events(docs['stages'], docs['plan'], links)) == tuple(candidates)
    with pytest.raises(verify.Issue, match='特征与工步不符'):
        verify._events(docs['stages'], docs['plan'])
    tampered = deepcopy(docs)
    tampered['plan']['process_lookup']['items'][0]['stages'] = [dict(subtype='SPOT_DRILLING')]
    with pytest.raises(verify.Issue, match='多面孔预检来源'):
        verify._indexed_sources(tampered, {})
    tampered = deepcopy(docs)
    tampered['preflight']['indexed_hole_sources']['rows'][0]['decisions'][0]['target']['depth'] = 1.
    tampered['preflight']['items'][0]['record']['depth'] = 1.
    tampered['stages']['rows'][0]['native'][0]['targets'][0]['segment']['depth'] = 1.
    with pytest.raises(verify.Issue, match='多面孔预检来源'):
        verify._indexed_sources(tampered, {})
    legacy = deepcopy(docs)
    del legacy['preflight']['indexed_hole_sources']
    assert verify._indexed_sources(legacy, {}) == ({}, {})
    pre['items'][0]['micro_trial'] = dict(air_transfer_mm_min=700.)
    with pytest.raises(verify.Issue, match='缺少微刀试算来源'):
        verify._indexed_sources(docs, {})


def _nominal_case(scope):
    import math
    import WorkbenchFeedDriveTests as setup
    state, (ctx, nx, b, op, uid) = setup.active(
        'CylinderMillingBuilder' if scope == 'port' else 'ZLevelMillingBuilder')
    b.FeedsBuilder.SurfaceSpeedBuilder.Value = 0.
    b.FeedsBuilder.FeedPerToothBuilder.Value = 0.
    spec = ctx['tool_readback'][0]
    if scope == 'micro':
        t = catalog.spec('08-00200-03060')
        key = t['selected_id']
        spec['catalog'] = t
        spec['parameters']['TlDiameterBuilder'] = state.doubles[11, 1000] = t['dimensions_mm']['D']
        state.doubles[22, 4003] = math.pi * state.doubles[11, 1000] * 6
    else:
        key = catalog.V9 + ':3:755'
        spec['source_metadata'] = dict(source_id=key)
    spec['source_id'] = key
    ctx['tools'][key] = ctx['tools'].pop(uid)
    return state, (ctx, nx, b, op, key)


@pytest.mark.parametrize('scope', ['port', 'micro'])
def test_indexed_nominal_snapshot(scope):
    import WorkbenchFeedDrive as drive
    state, args = _nominal_case(scope)
    ctx, nx, b, op, uid = args
    fb = b.FeedsBuilder
    before = drive._capture(fb, nx, ctx['tools'][uid])
    proof = drive.nominal(*args, indexed=scope)
    assert not state.calls
    assert drive._capture(fb, nx, ctx['tools'][uid]) == before
    assert fb.SurfaceSpeedBuilder.Value == pytest.approx(state.doubles[22, 4003])
    assert fb.FeedPerToothBuilder.Value == pytest.approx(state.doubles[22, 4004])
    drive.verify_nominal(b, nx, ctx['tools'][uid], op, proof)
    state.doubles[22, 4004] = 0.
    with pytest.raises(ValueError):
        drive.verify_nominal(b, nx, ctx['tools'][uid], op, proof)


@pytest.mark.parametrize('scope', ['port', 'micro'])
@pytest.mark.parametrize('fault', ['tool', 'rpm', 'inherited', 'already_cut', 'bad_storage'])
def test_indexed_nominal_rejects_driver_or_identity_drift(scope, fault):
    import WorkbenchFeedDrive as drive
    state, args = _nominal_case(scope)
    ctx, nx, b, op, uid = args
    fb = b.FeedsBuilder
    if fault == 'tool':
        spec = ctx['tool_readback'][0]
        if scope == 'port':
            spec['source_metadata']['source_id'] = 'unbound'
        else:
            spec['catalog']['stickout'] += 1
    elif fault == 'already_cut':
        op.AskPathExists = lambda: True
    elif fault == 'bad_storage':
        fb.SurfaceSpeedBuilder.Value = float('nan')
    else:
        class Coupled:
            @property
            def Value(self):
                return getattr(self, '_value', 0.)

            @Value.setter
            def Value(self, new):
                self._value = new
                if fault == 'rpm':
                    fb.SpindleRpmBuilder.Value += 1
                else:
                    fb.FeedRapidBuilder.InheritanceStatus = True
        fb.SurfaceSpeedBuilder = Coupled()
    with pytest.raises(ValueError):
        drive.nominal(*args, indexed=scope)


def test_nominal_micro_readback_requires_exact_catalog():
    import math
    import WorkbenchNativeEvidence as evidence
    t = catalog.spec('08-00100-00020')
    op = dict(name='REST_MARK', kind='micro', builder='CavityMillingBuilder',
              source_name=t['name'], tool_id=t['selected_id'], d=.2, length=45., fl=.4,
              radius=0., flutes=2, rpm=3000., feed=2.4)
    values = {4008: 0, 4013: 1, 201: 0, 1003: 0, 1004: 0, 1005: 0, 1008: 0,
              4005: 3000., 1000: .2, 1017: 2, 4003: math.pi * .6, 4004: .0004}
    entries = [dict(id=k, value=v) for k, v in values.items()]
    entries.append(dict(id=17, value=[2.4, 'mm/min'], via='FeedsBuilder'))
    valid = evidence.fixed_rpm_evidence(entries, op, micro_catalog=t)
    assert valid['speed_matches'] and valid['feed_matches']
    with pytest.raises(ValueError):
        evidence.fixed_rpm_evidence(entries, op)
    with pytest.raises(ValueError):
        evidence.fixed_rpm_evidence(entries, dict(op, d=.1), micro_catalog=t)
    with pytest.raises(ValueError):
        evidence.fixed_rpm_evidence(entries, op, micro_catalog=dict(t, stickout=50.))


def test_raw_fine_scan_cannot_be_hidden_by_clear_coarse_or_local_probes(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    import verify_trial_parameters as verify
    folder = tmp_path / 'cleanup'
    folder.mkdir()
    counts = dict(stock=0, missing=0, boundary_or_nonmanifold_edges=0)
    main = dict(offset_mm=.18, mesh_sha256='a'*64, sample_count=2,
                faces={'22': dict(count=2, stock=[], missing=[])}, **counts)
    final = dict(mesh=dict(file_sha256='a'*64), residual=main)
    docs = dict(current=dict(scan=counts), stages=dict(cleanup=final))
    record = dict(complete=True, scan=counts)
    fine = dict(deepcopy(main), offset_mm=.06)
    (folder / 'comparison.json').write_text(json.dumps(main))
    def check():
        (folder / 'fine.json').write_text(json.dumps(fine))
        verify._indexed_material(tmp_path, docs, {}, {}, record, record)
    check()
    fine['stock'] = 1
    with pytest.raises(verify.Issue, match='偏差点'):
        check()
    fine['faces']['22']['stock'].append(1)
    with pytest.raises(verify.Issue, match='0.06 mm 档 1') as problem:
        check()
    assert problem.value.state == 'incomplete'
    fine['mesh_sha256'] = 'b'*64
    with pytest.raises(verify.Issue, match='采样网格'):
        check()
