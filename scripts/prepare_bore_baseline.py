"""Stage only the ordinary steel coupon inputs. Never open a run result or launch NX."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re

import verify_bore_baseline as baseline
from verify_trial_parameters import _finite, _require, _same, _sha, _unique


@dataclass(frozen=True)
class Reference:
    batch: str
    source: str
    key: str
    request_sha256: str
    suite_sha256: str
    part_sha256: str
    metadata_sha256: str
    history_sha256: str
    serial_sha256: str
    auditor_sha256: str


# Independently recorded input pins. The R15 history digest is forwarded to
# the separate reader only. No previous output is a source for this command.
B03 = Reference(
    '1228121737254042_375fd5751c2f_1034', '07/staging07_R3/E/nxread', '375fd5751c2f_1034',
    '42bf1a3c2a529dc0aa154d3a1eac20a24dbc72bffbe069606e6e87946ba17a0f',
    '3e7634da5994178a2caaa2290b851bd2c4e3e44b91e6eaaf179b14cef44d51fc',
    '3118e59e8533e1ad9dca0327eb4ae6c0deaa536b7121e9499424e22e9532ed61',
    '758923b29fcfcd5ad324bae69d1d08f0b7ac8e182e58832015cb06e02b0d48fb',
    'd9f3dca57edad6926dcc8427894690ae050f266790e60d325883b5a2847fdb68',
    'c9b7185716298a067b41985e12523c56d76ad926985ac4ae145d1e443248df94',
    'a980970158b6b14a896c42f73c0a9282a0c72779bd9136ff52f43dcf3f0806fc')


def _pinned(path, expected):
    _sha(expected, path.name)
    data, digest = baseline.trial._file(path)
    _require(digest == expected, '固定字节摘要不符 '+path.name, 'digest_mismatch')
    return data


def _decode(data, kind=dict):
    result = json.loads(data, object_pairs_hook=_unique, parse_constant=_finite, parse_float=_finite)
    _require(type(result) is kind, '输入 JSON 容器类型不符')
    return result


def _no_trial(value):
    if type(value) is dict:
        for key, child in value.items():
            _require(not key.casefold().startswith(('bore_feed', 'bore_diagnostic', 'probe', 'sync', 'trial',
                                                     'sealed', 'saved_', 'replay', 'production_release')),
                     '普通输入不接受试验或结果字段 '+key)
            _no_trial(child)
    elif type(value) is list:
        for child in value:
            _no_trial(child)


def _case(raw, ref):
    item, = _decode(raw, list)
    _no_trial(item)
    _require(type(item) is dict and set(item) == {'key', 'part', 'kind', 'selection', 'target', 'blank'},
             '只接受普通单件原始字段')
    table, line = ref.key.split('_')
    _sha(item['target'], '孔表')
    _require(item['key'] == ref.key and item['target'][:12] == table and line.isdecimal() and int(line) > 0
             and item['kind'] == '平底盲孔' and re.fullmatch(r'XC_[0-9a-f]{16}\.prt', item['part']),
             '普通孔表、块行或原件名不符')
    _same(item['blank'], dict(top=0.0, side=0.0), '原始净料')
    pairs = item['selection']
    _require(type(pairs) is list and all(type(p) is list and len(p) == 2 and type(p[0]) is str
             and type(p[1]) is str and re.fullmatch(r'installed::[^:/\\]+', p[1]) for p in pairs)
             and set(_unique(pairs)) == baseline._ROLES, '原始选表或刀库不符')
    # Serialize a single input object again, exactly as the Windows launcher
    # does. Do not strip unexpected fields or copy an old trial suite forward.
    suite = json.dumps([item], ensure_ascii=False, allow_nan=False, indent=2).replace('\n', '\r\n').encode()
    _same(baseline._suite_hash(item), ref.suite_sha256, '普通清单序列化')
    return item, suite


def _inputs(home, ref):
    history, source = home/'runs'/ref.batch, home/ref.source
    request = _decode(_pinned(history/'input.json', ref.request_sha256))
    _no_trial(request)
    _require(set(request) == {'part', 'part_sha256', 'manifest', 'script', 'mem', 'argv'}, '原始调用字段异常')
    item, suite = _case(_pinned(history/'suite.json', ref.suite_sha256), ref)
    part = source/item['part']
    argv = request['argv']
    _require(type(argv) is list and len(argv) == 10 and argv[2] == '-args'
             and Path(argv[1]) == home/'integration/tests/NxCouponCam.py' and Path(argv[3]) == home/'kits/B03'
             and Path(argv[4]) == source and Path(argv[5]) == history/'suite.json'
             and Path(argv[6]) == history/'output' and argv[7:] == ['0', '1', 'save-review-copy']
             and Path(request['part']) == part and request['part_sha256'] == ref.part_sha256,
             '原普通批次与固定私有输入不符')
    # All actual reads start from the independent profile, not argv paths.
    data = _pinned(part.with_suffix('.json'), ref.metadata_sha256)
    meta = _decode(data)
    _no_trial(meta)
    _require(set(meta) == {'analysis', 'automatic_features', 'step_sha256', 'part_sha256'}
             and meta['part_sha256'] == ref.part_sha256, '原始入库字段或工件摘要不符')
    _sha(meta['step_sha256'], '原始 STEP 记录')
    analysis = meta['analysis']
    _require(analysis['part_name'] == part.stem and analysis['units'] == 'mm'
             and analysis['nx_release'] == 'NX V2412' and analysis['supported_version'] is True,
             '原始试件名称、版本或单位不符')
    return item, suite, data, _pinned(part, ref.part_sha256)


def _candidate(home, tag, snapshot, manifest, item):
    project, install = home/(tag+'src'), home/'kits'/tag
    record = _decode(_pinned(home/(tag+'-snapshot.json'), snapshot))
    _same(record['payload'], manifest, '快照所列清单')
    _same(record['changes']['payload.sha256'], manifest, '快照变更清单')
    payload = _pinned(project/'payload.sha256', manifest)
    _require(install.is_dir() and install.resolve() == install and not (install/'src').exists(),
             '候选尚未独立安装或安装路径异常', 'missing_install')
    installed, install_hash = baseline._diagnostic(install/'installation.json')
    _require(installed['Isolated'] is True and installed['OwnVariable'] is False
             and Path(installed['UserDir']) == install/'nxuser' and installed['Manifest'].lower() == manifest,
             '候选安装范围或清单不符')
    _pinned(install/'payload.sha256', manifest)
    script = record['changes']['tests/NxCouponCam.py']
    _pinned(project/'tests/NxCouponCam.py', script)
    _pinned(home/'integration/tests/NxCouponCam.py', script)
    entries = _unique(line.split('  ', 1)[::-1] for line in payload.decode().splitlines())
    selected = {}
    for key, value in item['selection']:
        name = value.split('::', 1)[1]+('.ms' if key == 'tool_library' else '.csv')
        rel, = [p for p in entries if p.startswith('runtime/installed/') and Path(p).name == name]
        _require(Path(rel).as_posix() == rel and '..' not in Path(rel).parts and ':' not in rel, '选表路径异常')
        selected[key] = entries[rel]
        _pinned(project/rel, entries[rel])
        _pinned(install/rel, entries[rel])
    _same(selected['hole'], item['target'], '指定孔表与安装来源')
    return dict(kit=tag, snapshot_sha256=snapshot, manifest_sha256=manifest, installation_sha256=install_hash,
                journal_sha256=script, resources=selected)


def _write_once(path, contents, expected):
    baseline._absolute(path.parent)
    with path.open('xb') as output:
        _require(output.write(contents) == len(contents), '未完整写入 '+path.name)
    _pinned(path, expected)


def _stage(home, ref, kit, expected_snapshot_sha256, expected_manifest_sha256, attempt):
    _require(re.fullmatch(r'B[0-9]{2,3}', kit) and int(kit[1:]) >= 12, '只供 B11 以后的独立版本')
    _require(type(attempt) is int and attempt > 0, '使用新的正整数准备序号')
    lane = baseline._absolute(home/'01')
    stage = lane/('ordinary_%s_%s_%02d' % (kit, ref.key, attempt))
    _require(lane.is_dir() and not os.path.lexists(stage), '准备目录已存在或 01 工作区缺失', 'destination_unavailable')
    serial = home/'nx_serial.py'
    audit = home/'integration/scripts/verify_bore_baseline.py'
    _pinned(serial, ref.serial_sha256)
    _pinned(audit, ref.auditor_sha256)
    item, rows, metadata, part = _inputs(home, ref)
    candidate = _candidate(home, kit, expected_snapshot_sha256, expected_manifest_sha256, item)
    source, suite = stage/'source', stage/'suite.json'
    # All checks that do not require the new files precede exclusive creation.
    # Never merge an earlier attempt. A partial attempt stays quarantined.
    stage.mkdir()
    baseline._absolute(stage)
    source.mkdir()
    target = source/item['part']
    _write_once(target, part, ref.part_sha256)
    _write_once(target.with_suffix('.json'), metadata, ref.metadata_sha256)
    copied = baseline._source(source, item, ref.part_sha256)
    _write_once(suite, rows, ref.suite_sha256)
    _require(set(source.iterdir()) == {target, target.with_suffix('.json')}
             and set(stage.iterdir()) == {source, suite}, '准备目录混入非输入文件')
    history = home/'runs'/ref.batch
    args = ['--history', str(history), '--expected-reference-sha256', ref.history_sha256,
            '--source', str(source), '--suite', str(suite), '--kit', kit,
            '--expected-snapshot-sha256', expected_snapshot_sha256]
    return dict(state='ordinary_inputs_staged', directory=str(stage), source=str(source), suite=str(suite),
                key=ref.key, copied=copied, suite_sha256=ref.suite_sha256, candidate=candidate,
                reference=dict(history=str(history), source=str(home/ref.source), input_sha256=ref.request_sha256,
                               suite_sha256=ref.suite_sha256, part_sha256=ref.part_sha256,
                               metadata_sha256=ref.metadata_sha256, r15_history_pin=ref.history_sha256),
                serial_sha256=ref.serial_sha256, auditor_sha256=ref.auditor_sha256,
                r15_before_argv=['python', '-B', str(audit), 'before', *args], r15_common_args=args,
                nx_serial_argv=['python', '-B', str(serial), kit, str(source), str(suite), ref.key])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit', required=True)
    parser.add_argument('--expected-snapshot-sha256', required=True, help='SHA-256 of the frozen snapshot JSON')
    parser.add_argument('--expected-manifest-sha256', required=True, help='SHA-256 of payload.sha256')
    parser.add_argument('--attempt', type=int, required=True, help='New preparation sequence within lane 01')
    result = dict(baseline.diagnostics._boundary(), r15_checked=False, ready_for_batch=False, usable_as_probe=False)
    try:
        result.update(_stage(Path(__file__).resolve().parents[2], B03, **vars(parser.parse_args(argv))))
    except baseline.trial._ERRORS as exc:
        result.update(state=getattr(exc, 'state', 'invalid'), reason=str(exc)[:400])
    print(json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2))
    return 0 if result['state'] == 'ordinary_inputs_staged' else 2


if __name__ == '__main__':
    raise SystemExit(main())
