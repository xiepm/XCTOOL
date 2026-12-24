"""Summarise isolated NX UI runs without rewriting their original receipts.

python tests/RegionRecheckLedger.py output.csv trials_root VECTOR TWIN VAULT LOCK
The root must contain receipt/NAME, verified/UI_NAME.prt and recheck_ui_NAME.
"""
import csv
import hashlib
import json
from pathlib import Path
import sys


def digest(path):
    with path.open('rb') as fp:
        return hashlib.file_digest(fp, 'sha256').hexdigest()


def read(file):
    return json.loads(file.read_bytes())


def verified_precision(material, reference):
    """Every replay must use and restore the same verified NX numerical profile."""
    prefs = material['preferences']
    native = prefs['native_readback']
    target = prefs['profile']
    return (prefs['restored'] is True and native == reference
            and target == material['profile']['ipw']
            and native['IpwToleranceMode'] == '1' and native['VisualizeAnimationAccuracy'] == '0'
            and all(int(native['IpwNeedleCount'+level]) == target['needle_count']
                    for level in ('Coarse', 'Medium', 'Fine'))
            and float(native['VisualizeChordalTolerance']) == target['chordal_tolerance_mm']
            and native['VisualizeIpwModelRefinement'] == str(target['model_refinement']))


def inspect(root, name):
    case = name.split('@', 1)[0]
    batch = root/'receipt'/case
    rerun = root/('recheck_ui_' + name)
    saved = root/'verified'/('UI_' + case + '.prt')
    report = read(rerun/'regenerated.json')
    state = read(batch/'stages.json')
    info = read(batch/'current.json')
    fixed = info['fixed_axis']
    stage = state['final_verification']
    original = state[stage]
    regenerated = report['regenerated']
    raw, rebuilt = (digest(f/'final_ipw.json') for f in (batch/stage, rerun/'regenerated'))
    cl, cl2 = digest(batch/(stage+'.cls')), digest(rerun/'regenerated.cls')
    names = info['operations']
    identity = (report['saved_sha256'] == digest(saved) and report['source_sha256'] == digest(batch/'stages.json')
                and original['mesh']['file_sha256'] == raw and regenerated['mesh']['file_sha256'] == rebuilt
                and cl == original['clsf_sha256'] == report['reopened_clsf'] == digest(rerun/'reopened.cls')
                and cl2 == regenerated['clsf_sha256'] and names == state['operations'] == report['operations']
                and report['deleted'] == report['order'] == names and info['replay']['passed'] == names)
    if not identity:
        raise ValueError(name + ' receipt or file identity mismatch')
    faces = {str(v['tag']) for v in read(batch/'plan.json')['analysis']['faces']}
    clear = bool(faces and names and fixed['simulation_clear'] and report['unchanged']
                 and not fixed['virtual'] and not report['production_release'] and not info['production_release']
                 and not info['held'] and not info['warnings'] and not info['pending'] and info['unresolved'] == []
                 and not info['replay']['transient'] and not info['replay']['pending']
                 and all(report['checks'][n]['verified'] for n in names))
    precision = read(batch/stage/'material.json')['preferences']['native_readback']
    for data, folder, mesh in [(original, batch/stage, raw), (regenerated, rerun/'regenerated', rebuilt)]:
        material = read(folder/'material.json')
        clear &= (data['status'] == material['status'] == 'MESH_GENERATED'
                  and verified_precision(material, precision) and material['cache_reset']['paths_unchanged']
                  and material['checkpoint_removed'] and material['mesh']['file_sha256'] == mesh
                  and [v['name'] for v in material['operations']] == names)
        observed = set(data['residual']['faces'])
        if data is original:
            clear &= observed == faces
        for check in (data['residual'], read(folder/'fine.json')):
            sampled = check['faces']
            clear &= (check['mesh_sha256'] == mesh and set(sampled) == observed and len(sampled) == len(faces) == check['face_count']
                      and all(row['count'] > 0 for row in sampled.values())
                      and all(check[k] == 0 for k in ('stock','missing','boundary_or_nonmanifold_edges')))
    clear &= (len(state['passages']) == len(report.get('passages', []))
              and [v['feature_id'] for v in state['passages']] == [v['feature_id'] for v in report.get('passages', [])]
              and all(p['passed'] for p in state['passages'] + report.get('passages', [])))
    baseline = report.get('retained', {})
    need_baseline = bool(state['regions'].get('reliefs'))
    baseline_ok = not need_baseline
    if baseline:
        retained = read(rerun/'retained'/'material.json')
        baseline_ok = (need_baseline and baseline['ipw_equal']
                       and retained['status'] == 'MESH_GENERATED'
                       and verified_precision(retained, precision)
                       and retained['cache_reset']['paths_unchanged'] and retained['checkpoint_removed']
                       and retained['mesh']['file_sha256'] == raw
                       and [v['name'] for v in retained['operations']] == names
                       and digest(rerun/'retained'/'final_ipw.json') == baseline['ipw_sha256'] == raw
                       and digest(rerun/'retained.cls') == baseline['clsf_sha256'] == cl
                       and baseline['triangles'] == original['mesh']['triangles'])
    return dict(case=name, operations=len(names), recuts=state['retained_repair_count'],
                tools=fixed['tools'], setups=' / '.join(fixed['setups']), faces=len(faces),
                through=len(state['passages']), initial_coarse=fixed['initial_stock'][0],
                initial_fine=fixed['initial_stock'][1], simulation_clear=clear,
                original_triangles=original['mesh']['triangles'], regenerated_triangles=regenerated['mesh']['triangles'],
                clsf_sha256=cl, regenerated_clsf_sha256=cl2, ipw_sha256=raw, regenerated_ipw_sha256=rebuilt,
                saved_prt_sha256=report['saved_sha256'], native_recheck_sha256=digest(rerun/'regenerated.json'),
                retained_ipw_sha256=baseline.get('ipw_sha256',''),
                needles=int(precision['IpwNeedleCountFine']),
                chordal_mm=float(precision['VisualizeChordalTolerance']),
                model_refinement=precision['VisualizeIpwModelRefinement'],
                strict_pass=bool(clear and report['clsf_equal'] and report['ipw_equal'] and report['passed'] and baseline_ok and cl==cl2 and raw==rebuilt))


if __name__ == '__main__':
    out, base = map(Path, sys.argv[1:3])
    results = [inspect(base, case) for case in sys.argv[3:]]
    with out.open('w',encoding='utf-8-sig',newline='') as fp:
        writer = csv.DictWriter(fp,fieldnames=list(results[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(results)
    for row in results:
        print(row['case'], 'PASS' if row['strict_pass'] else 'REVIEW')
    sys.exit(0 if all(row['strict_pass'] for row in results) else 1)
