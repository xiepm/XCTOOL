"""Offline installation checks. Run with the private interpreter after extraction."""
import hashlib
import json
import sys
from pathlib import Path

from install_runtime import SOURCE_ONLY
import WorkbenchPaths as paths
import WorkbenchP4Probe
import WorkbenchThreadMesh
import WorkbenchHolders as holders
import WorkbenchXctool as xc
import xc_part_process_config as cfg
import xc_template_match as match


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def check():
    from WorkbenchThreadForm import read_form
    from WorkbenchThreadMesh import exclude_882132
    import numpy as np
    root = paths.ROOT
    import WorkbenchQuick as quick,WorkbenchAutoCam as auto
    import WorkbenchCatalogCutters as tools,WorkbenchCsvFrame as frame
    bound = auto.resources(cfg, quick.proposal(cfg, {'events': []}))
    require(bound['tool_library']['sha256'] == tools.V9 and bound['frame']['sha256'] in frame.V9
            and set(bound) == {'tool_library','frame','shape','hole'}, 'Quick defaults did not resolve')
    require((root/'dist/v0523/XCToolAuto.py').is_file(), 'Missing NX ribbon command')
    for case in ('VALVE','YOKE','NEST','COVER','HOUSING','CLAMP'):
        require((root/'examples/quick'/(case+'.step')).is_file(), 'Missing STEP ' + case)
    shape = read_form(None)
    require(shape.tip == (3., .692820323) and len(list(shape.sections())) == 6
            and shape.setup(15., 6.8, False) == shape.setup(12., 0., True),
            'Built-in single form profile')
    # Empty evidence cannot prove interference. Exercise the embedded JIT offline.
    require(exclude_882132(np.empty((0, 3)), 100, .0004)[0] == 0,
            'Thread access control')
    require(Path(sys.executable).resolve() == paths.PYTHON, 'Expected private Python')
    packaged = set()
    for line in (root / 'payload.sha256').read_text('utf8').splitlines():
        digest, name = line.split('  ', 1)
        if name in SOURCE_ONLY or name.startswith('reproductions/'):
            continue
        packaged.add(name)
        path = root / name
        if name.startswith(('bin/', 'src/')):
            path = root / 'dist/v0523' / path.name
        require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, name)
    from jsonschema import Draft202012Validator
    from WorkbenchGouge import validate_fixture_replay, _fixture_replay_schema
    contract = root/'schemas/xc_fixture_replay.schema.json'
    schema = _fixture_replay_schema()
    Draft202012Validator.check_schema(schema)
    require(schema == json.loads(contract.read_bytes()), 'Installed fixture schema mismatch')
    require(callable(validate_fixture_replay), 'Fixture replay checker is missing')
    print('PASS: offline JSON Schema 2020-12 and fixture contract.')
    index = paths.XC / 'reports/xc534_native_templates.json'
    require(hashlib.sha256(index.read_bytes()).hexdigest() == match.INVENTORY_SHA, 'NX template index')
    native = json.loads(index.read_bytes())
    for record in native.values():
        source = (paths.XC / record['source']).resolve()
        require(source.is_relative_to(paths.XC) and
                hashlib.sha256(source.read_bytes()).hexdigest() == record['sha256'], str(source))
    expected = {'tool_library': (31,17), 'shape': (20,16), 'frame': (12,10), 'hole': (17,14)}
    state = dict(events=[], preferred_provider='XCTOOL')
    choices = {'tool_library':'installed::XCWB_V9_Complex', 'shape':'installed::外形加工-示范配置-吸盘',
               'frame':'supplement::XC增补-V9复杂吸盘框', 'hole':'supplement::XC增补-V9复杂吸盘孔'}
    print('NX templates:', len(native))
    import WorkbenchMatch as wm, WorkbenchCsv as cv
    from collections import Counter
    index,inv=wm.catalog(cfg,bound)
    require(not inv['skipped'] and inv['unique']==40 and inv['rows']==5273,'Process table inventory changed')
    blocks=[b for m,t in index.values()for b in t.get('blocks',[])]
    require(len(blocks)==1588 and all(b['row_lines']for b in blocks),'Empty or missing process block')
    _,rows=cv.inspect(index,native,Counter(),bound['tool_library'])
    types={cv.native_key(v)for t in rows.values()for v in t.values()}
    require(len(types)==130 and all(m['csv_preflight']['nx_readback']==m['rows'] for m,t in index.values()),
            'Unverified operation type or template reference')
    print('Process inventory: 40 tables, 1588 non-empty blocks, 5273 rows, 130 NX subtype bindings')
    for role, counts in expected.items():
        records = [r for r in xc.choices(cfg,role) if r['origin'] != 'measured']
        unique = {r['sha256']:r for r in records}
        print(role, 'entries', len(records), 'distinct files', len(unique))
        require((len(records), len(unique)) == counts, 'Incomplete '+role)
        if role == 'tool_library':
            size = sum(r['record_count'] for r in unique.values())
            print('Cutter records:', size)
            require(size >= 1972, 'Incomplete tool catalogs')
        for rec in records:
            require(Path(rec['path']).resolve().is_relative_to(root), 'Non-portable '+rec['name'])
        xc.confirm(cfg,state,role,choices[role])
    combinations = holders.combinations()
    rows = holders.catalog_rows(cfg,state)
    require(len(combinations) == 64 and len(rows) == 199, 'Missing holders or V9 cutters')
    print('V9 example rows:',len(rows),'holder combinations:',len(combinations))
    from resource_catalog import render
    require((root/'docs/RESOURCES.html').read_bytes() ==
            render(root, bound, index, native, packaged=packaged).encode('utf8'),
            'Resources differ from the supplied offline catalog')
    print('PASS: offline runtime, template hashes and V9 example selection.')


if __name__ == '__main__':
    check()
