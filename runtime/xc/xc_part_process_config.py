"""Read-only P3.4 source selection and fresh byte contract, not a CAM executor.

The eight C21960 fields and two preference defaults are preserved literally.
No material coefficients, inferred fallback, DLL or NX dependencies.
For holes, saved instruction evidence proves main-library consumption when the
selection is nonempty and no per-piece override is requested. The CSV declaration
is retained separately; a different declaration does not replace the selection.
Frame main-library consumption is also bound by the saved 1DA820 chain and
native case17/18 observations. Shape retains its agreement gate. for_plan() returns fresh
pinned bytes, not proof of a supported row, geometry, tool or native operation.
"""
import copy
import csv
import hashlib
import json
from pathlib import Path
import re
import stat

VERSION = '0.3.0-frame-main-library'
SCHEMA = 'xc.part_process_config.v1'
ROOT = Path(__file__).resolve().parent
REFERENCE_ROOT = ROOT / 'reference/MS_NXTOOLS'
CONFIG_FILE = 'Config/ms_part_cam_auto_config.txt'
PREFERENCES_FILE = 'Config/ms_preferences.ms'
TOOL_FOLDER = 'MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList'
FOLDERS = {
    'shape': 'MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls',
    'frame': 'MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls',
    'hole': 'MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls',
}
NAME_KEYS = {
    'tool_library': 'MS_PART_AUTO_CAM_TOOL_MAGAZINE_NAME',
    'process_route': 'MS_PART_AUTO_CAM_RROCESS_ROUTE_NAME',  # Original spelling.
    'shape': 'MS_PART_AUTO_CAM_SHAPE_TEMPL_NAME',
    'frame': 'MS_PART_AUTO_CAM_FRAME_TEMPL_NAME',
    'hole': 'MS_PART_AUTO_CAM_HOLE_TEMPL_NAME',
}
BOOL_KEYS = {
    'multi_dir': ('MS_PART_AUTO_CAM_IS_MULTI_DIR', 0),
    'auto_dir': ('MS_PART_AUTO_CAM_IS_AUTO_DIR', 0),
    'dir_mcs_type': ('MS_PART_AUTO_CAM_DIR_MCS_TYPE', 0),
}
PREF_KEYS = {
    'intelligent_discern': ('MS_AUTO_CAM_IS_INTELLIGENT_DISCERN', 0),
    'optimization_model': ('MS_AUTO_CAM_IS_OPTIMIZATION_MODEL', 1),
}
SUPPORTED_ENVELOPES = {'shape': (4, 6), 'frame': (4, 6), 'hole': (1, 3, 4)}
EVIDENCE = {
    'read': 'research/phase23_strategy/part_config_read_C21960.c',
    'write': 'research/phase23_strategy/part_config_write_C220D0.c',
    'choices': 'research/phase23_strategy/material_config_apply_C1FB70.c',
    'initialize': 'research/phase23_strategy/material_config_initialize_C20D20.c',
    'update': 'research/phase23_strategy/material_config_update_C20FC0.c',
    'ok': 'research/phase23_strategy/material_config_ok_C21680.c',
    'material_ui': 'research/phase23_strategy/material_ui_candidate_BFDB20.c',
    'material_hidden': 'research/phase23_strategy/material_visibility_C06070.c',
    'owner_library_chain': 'research/phase23_strategy/hole_ui_priority/owner_library_chain.json',
}
HOLE_LIBRARY_POLICY = {
    'policy': 'captured_main_library_without_piece_override',
    'verification': 'saved_instruction_dataflow',
    'scope': ['hole domain', 'nonempty selected main library successfully read',
              'single XC selection; per-piece +2A8 override not supported'],
    'evidence': {
        'path': EVIDENCE['owner_library_chain'],
        'sha256': '29a9e1b9b1580363a69ea4e6c4b005337266a96115b9cffe92dd1eb9ea57f7ff',
        'sites': ['BC150C -> 1467B0 -> owner+2F8',
                  'BC3BB3/BC4087 -> 11CF70: bound output NULL when main nonempty',
                  'BC659D -> 60F3C0: feature.owner preserved',
                  '12B826/12B847 -> 1467B0/1423C0: reload and search owner+2F8'],
    },
    'empty_main_fallback_verified': False,
    'multi_piece_override_lifecycle_verified': False,
    'native_verified': False,
}
FRAME_LIBRARY_POLICY = {
    'policy': 'captured_main_library_without_piece_override',
    'verification': 'saved_instruction_dataflow_and_native_case17_case18',
    'scope': ['frame domain', 'nonempty selected main library successfully read',
              'single part selection; per-piece override not supported'],
    'evidence': {
        'path': 'research/autocam_v4/R1_part_autocam/acceptance/window_20261203_1238_automatic_matching/FRAME_LIBRARY_PROOF.json',
        'sha256': '0081a1d5fea1f21aaaf6757efffa1551a0928f27433ec8829b544892570bcf7f',
        'sites': ['BD6570 -> 1DA820', 'first group owner+2F8 -> 1467B0 -> per-row 1D4210'],
    },
    'empty_main_fallback_verified': False,
    'multi_piece_override_lifecycle_verified': False,
    'native_verified': False,
    'native_observed_scope': 'two straight slots, demo v4 CSV, two explicit main libraries',
}
MAIN_LIBRARY_POLICIES = {'hole': HOLE_LIBRARY_POLICY, 'frame': FRAME_LIBRARY_POLICY}
_MODULE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class ConfigError(ValueError):
    def __init__(self, code, **details):
        self.code, self.details = code, details
        super().__init__(code + ': ' + json.dumps(details, ensure_ascii=False, sort_keys=True))

    def diagnostic(self):
        return dict(code=self.code, **copy.deepcopy(self.details))


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _digest(value):
    return _sha(json.dumps(value, ensure_ascii=False, sort_keys=True,
                           separators=(',', ':'), allow_nan=False).encode('utf-8'))


def _module_current():
    if _sha(Path(__file__).read_bytes()) != _MODULE_SHA256:
        raise ConfigError('MODULE_CHANGED_RELOAD_REQUIRED')


def _text(data):
    if type(data) is not bytes:
        raise ConfigError('BYTES_REQUIRED')
    try:
        return data.decode('gb18030', errors='strict')
    except UnicodeError as exc:
        raise ConfigError('INVALID_GB18030') from exc


def _entries(data):
    entries = {}
    # No duplicate precedence or malformed-number fallback is guessed.
    for line, text in enumerate(_text(data).splitlines(), 1):
        stripped = text.strip()
        if not stripped or stripped.startswith(('#', ';')):
            continue
        if '=' not in stripped or '\x00' in stripped:
            raise ConfigError('MALFORMED_CONFIG_LINE', line=line)
        key, value = (s.strip() for s in stripped.split('=', 1))
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', key):
            raise ConfigError('INVALID_CONFIG_KEY', line=line, key=key)
        if key in entries:
            raise ConfigError('DUPLICATE_CONFIG_KEY', key=key, lines=[entries[key]['line'], line])
        entries[key] = dict(key=key, line=line, raw=value, raw_line=text)
    return entries


def _field(entries, key, default, boolean=False):
    entry = entries.get(key)
    raw = entry['raw'] if entry else None
    value = raw if entry else default
    if boolean:
        if entry and not re.fullmatch(r'[+-]?[0-9]+', raw):
            raise ConfigError('INVALID_INTEGER_FIELD', key=key, raw=raw)
        value = int(value)
        if not -(2 ** 31) <= value < 2 ** 31:
            raise ConfigError('INTEGER_OUT_OF_RANGE', key=key, raw=raw)
    return dict(key=key, present=entry is not None, line=entry['line'] if entry else None,
                raw=raw, default=default, value=value,
                effective=bool(value) if boolean else value)


def parse_config(config_bytes, preferences_bytes):
    """Pure GB18030 bytes -> eight fields + two prefs, unknown entries retained.

    DIR_MCS_TYPE is stored as bool by C21960, not an established MCS enum map.
    Missing strings default empty; numeric defaults follow C21960. A malformed
    present value is rejected (vendor helper's malformed-input behavior unknown).
    """
    config, prefs = _entries(config_bytes), _entries(preferences_bytes)
    fields = {n: _field(config, k, '') for n, k in NAME_KEYS.items()}
    fields.update({n: _field(config, k, d, True) for n, (k, d) in BOOL_KEYS.items()})
    fields['auto_dir']['before_forced_reset'] = fields['auto_dir']['effective']
    fields['auto_dir'].update(effective=False, forced_by='C21960 final +0x41 = 0')
    preferences = {n: _field(prefs, k, d, True) for n, (k, d) in PREF_KEYS.items()}
    consumed = set(NAME_KEYS.values()) | {v[0] for v in BOOL_KEYS.values()}
    return dict(fields=fields, preferences=preferences,
                settings={k: f['effective'] for k, f in fields.items()},
                preference_settings={k: f['effective'] for k, f in preferences.items()},
                unconsumed_config_entries=[v for k, v in config.items() if k not in consumed],
                unconsumed_preference_entries=[v for k, v in prefs.items()
                                              if k not in {t[0] for t in PREF_KEYS.values()}],
                bytes_identity=dict(config=dict(sha256=_sha(config_bytes), size=len(config_bytes)),
                                    preferences=dict(sha256=_sha(preferences_bytes), size=len(preferences_bytes))),
                encoding='gb18030', material=dict(status='unproven_not_consumed',
                    selection=None, coefficients=None, applied=False,
                    reason='BFDB20 binds enumMaterialLibrary; C06070 hides group1; '
                           'C21680 does not read a material selection'),
                process_route_semantics='opaque; no alias to tool library or route file inferred',
                dir_mcs_type_semantics='stored nonzero bool only; coordinate-system meaning unknown')


def _no_links(path, stop):
    for item in (path, *path.parents):
        if item == stop:
            break
        if item.is_symlink() or (item.exists() and
                getattr(item.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ConfigError('LINK_OR_REPARSE_POINT_REJECTED', path=str(item))


def _root(value):
    path = Path(value).absolute()
    try:
        _no_links(path, ROOT)
        path = path.resolve(strict=True)
    except OSError as exc:
        raise ConfigError('REFERENCE_ROOT_UNAVAILABLE', path=str(path)) from exc
    if path == ROOT or not path.is_relative_to(ROOT) or not path.is_dir():
        raise ConfigError('REFERENCE_ROOT_MUST_BE_INSIDE_XC', path=str(path))
    return path


def _safe_path(root, relative):
    path = root / relative
    _no_links(path, root)
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ConfigError('FILE_MISSING', relative_path=relative) from exc
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ConfigError('UNSAFE_REFERENCE_PATH', relative_path=relative)
    return resolved


def _read(root, relative):
    path = _safe_path(root, relative)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ConfigError('FILE_UNREADABLE', relative_path=relative) from exc
    return dict(path=str(path), relative_path=relative, sha256=_sha(data), size=len(data)), data


def _name(value):
    if type(value) is not str:
        raise ConfigError('SELECTION_NAME_MUST_BE_STRING', received_type=type(value).__name__)
    if (not value or value != value.strip() or value.endswith('.')
            or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in value)
            or value in ('.', '..') or value.lower().endswith(('.csv', '.ms'))
            or re.fullmatch(r'(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', value, re.I)):
        raise ConfigError('UNSAFE_SELECTION_NAME', name=value)
    return value


def _named(root, folder, name, suffix):
    _name(name)
    directory = root / folder
    _no_links(directory, root)
    if not directory.is_dir() or not directory.resolve().is_relative_to(root):
        raise ConfigError('DIRECTORY_MISSING_OR_UNSAFE', relative_path=folder)
    # Explicit Windows-style case-insensitive identity; duplicate names fail,
    # even on a case-sensitive filesystem and even when their bytes agree.
    target = (name + suffix).casefold()
    matches = [p for p in directory.iterdir() if p.name.casefold() == target]
    if len(matches) != 1:
        raise ConfigError('FILE_MISSING' if not matches else 'AMBIGUOUS_FILENAME',
                          folder=folder, name=name, matches=[p.name for p in matches])
    return _read(root, folder + '/' + matches[0].name)


def _csv_envelope(data):
    version, binding, block_seen = None, None, False
    for line, text in enumerate(_text(data).splitlines(), 1):
        s = text.strip()
        if not s or s.startswith('#'):
            continue
        try:
            cells = next(csv.reader([s], strict=True))
        except csv.Error as exc:
            raise ConfigError('INVALID_CSV_LINE', line=line) from exc
        if not any(x.strip() for x in cells):
            continue
        first = cells[0]
        if first.startswith('version='):
            raw = first.split('=', 1)[1]
            if version is not None or block_seen or any(cells[1:]) or not re.fullmatch(r'[1-9][0-9]*', raw):
                raise ConfigError('INVALID_OR_DUPLICATE_CSV_VERSION', line=line)
            version = dict(value=int(raw), line=line, raw_line=text)
        elif first.startswith('绑定刀库='):
            if binding is not None or block_seen or version is None or any(cells[1:]):
                raise ConfigError('INVALID_OR_DUPLICATE_LIBRARY_DECLARATION', line=line)
            name = first.split('=', 1)[1]
            _name(name)
            binding = dict(name=name, line=line, raw_line=text)
        else:
            if version is None:
                raise ConfigError('CSV_VERSION_REQUIRED_BEFORE_DATA', line=line)
            block_seen = True
    if version is None or not block_seen:
        raise ConfigError('EMPTY_OR_INCOMPLETE_CSV')
    return dict(version=version, library_declaration=binding,
                row_semantics_validated=False, units=None)


def resolve(*, reference_root=REFERENCE_ROOT, domains=('shape', 'frame', 'hole'), selections=None):
    """Capture selected XC copies. Return blocked domain diagnostics, never fallback.

    selections optionally overrides tool_library/shape/frame/hole with exact file
    stems; it is an explicit XC choice, never a write to or emulation of vendor
    config. Hole/frame declarations are provenance, not a second library selection:
    this API has one nonempty main choice and no per-piece override. Only that
    proved scope uses main-library precedence. Shape still requires name
    AND file identity agreement; no empty-selection fallback is inferred.
    """
    _module_current()
    root = _root(reference_root)
    if (not isinstance(domains, (tuple, list)) or not domains
            or any(type(d) is not str or d not in FOLDERS for d in domains)
            or len(domains) != len(set(domains))):
        raise ConfigError('INVALID_DOMAINS')
    if selections is None:
        selections = {}
    if type(selections) is not dict or set(selections) - (set(domains) | {'tool_library'}):
        raise ConfigError('INVALID_SELECTION_KEYS')
    selections = copy.deepcopy(selections)
    for value in selections.values():
        _name(value)
    config_ref, config_data = _read(root, CONFIG_FILE)
    prefs_ref, prefs_data = _read(root, PREFERENCES_FILE)
    parsed = parse_config(config_data, prefs_data)
    choice = {k: selections.get(k, parsed['settings'][k]) for k in ('tool_library', *domains)}
    provenance = {k: dict(origin='xc_explicit_selection' if k in selections else 'source_config',
                         selected_name=v, source_field=copy.deepcopy(parsed['fields'][k]))
                  for k, v in choice.items()}
    global_errors, selected_tool = [], None
    try:
        selected_tool, _ = _named(root, TOOL_FOLDER, choice['tool_library'], '.ms')
    except ConfigError as exc:
        global_errors.append(dict(scope='selected_tool_library', **exc.diagnostic()))
    resolved = {}
    for domain in domains:
        errors = copy.deepcopy(global_errors)
        main_policy = domain in MAIN_LIBRARY_POLICIES and selected_tool is not None
        item = dict(name=choice[domain], strategy=None, selected_library_name=choice['tool_library'],
                    selected_library=copy.deepcopy(selected_tool), declared_library=None,
                    effective_library_name=None, effective_library=None,
                    library_resolution=(copy.deepcopy(MAIN_LIBRARY_POLICIES[domain]) if main_policy else
                        dict(policy='conservative_declaration_agreement', verification='unproven')),
                    envelope=None, binding_status='unresolved', errors=errors, diagnostics=[])
        try:
            item['strategy'], data = _named(root, FOLDERS[domain], choice[domain], '.csv')
            item['envelope'] = _csv_envelope(data)
            version = item['envelope']['version']['value']
            if version not in SUPPORTED_ENVELOPES[domain]:
                errors.append(dict(code='UNSUPPORTED_CSV_VERSION', domain=domain, version=version))
            declared = item['envelope']['library_declaration']
            if declared:
                item['declared_library'] = dict(declaration=declared, file=None)
                try:
                    item['declared_library']['file'], _ = _named(root, TOOL_FOLDER, declared['name'], '.ms')
                except ConfigError as exc:
                    diagnostic = dict(code='DECLARED_LIBRARY_UNAVAILABLE', cause=exc.diagnostic())
                    # A missing, different, unconsumed declaration is not a
                    # failed selected-library load. Ambiguity/unsafe paths and
                    # disappearance of the selected file still fail closed.
                    if (main_policy and declared['name'].casefold() != choice['tool_library'].casefold()
                            and exc.code == 'FILE_MISSING'):
                        item['diagnostics'].append(dict(diagnostic, consumed=False))
                    else:
                        errors.append(diagnostic)
                if declared['name'].casefold() != choice['tool_library'].casefold():
                    if main_policy:
                        item['diagnostics'].append(dict(code='CSV_DECLARED_LIBRARY_NOT_EFFECTIVE',
                            selected=choice['tool_library'], declared=declared['name'], consumed=False,
                            reason='nonempty main selection; runtime owner+2F8 library consumed'))
                    else:
                        errors.append(dict(code='LIBRARY_CONFLICT', selected=choice['tool_library'],
                                           declared=declared['name'], vendor_precedence='unknown'))
                elif selected_tool and item['declared_library']['file'] != selected_tool:
                    errors.append(dict(code='LIBRARY_IDENTITY_CHANGED_DURING_RESOLVE'))
                item['binding_status'] = ('main_selected_library_effective' if main_policy else 'agrees') if not errors else 'rejected'
            else:
                item['binding_status'] = 'selected_config_library_no_csv_declaration'
        except ConfigError as exc:
            errors.append(exc.diagnostic())
        if not errors:
            item['effective_library_name'] = choice['tool_library']
            item['effective_library'] = copy.deepcopy(selected_tool)
        item.update(ok=not errors, status='ready_for_adapter' if not errors else 'blocked')
        resolved[domain] = item
    warnings = [dict(code='MATERIAL_CONSUMPTION_UNPROVEN'),
                dict(code='HOLE_REFRESH_DIRECTORY_DISAGREES',
                     detail='C1FB70 uses CamHole; C20FC0 refresh references CamFrame global; no alternate search')]
    unknown_domains = [d for d in domains if d not in MAIN_LIBRARY_POLICIES]
    if unknown_domains:
        warnings.append(dict(code='VENDOR_LIBRARY_PRECEDENCE_UNKNOWN', domains=unknown_domains))
    if parsed['settings']['process_route']:
        warnings.append(dict(code='PROCESS_ROUTE_OPAQUE', value=parsed['settings']['process_route'],
                             detail='C21680 reads the tool control twice; no correction/alias inferred'))
    result = dict(schema=SCHEMA, module=dict(version=VERSION, sha256=_MODULE_SHA256),
                  request=dict(reference_root=str(root), domains=list(domains), selections=selections),
                  sources=dict(config=config_ref, preferences=prefs_ref), config=parsed,
                  selection_provenance=provenance, domains=resolved, errors=global_errors,
                  warnings=warnings, evidence=copy.deepcopy(EVIDENCE),
                  ok=all(v['ok'] for v in resolved.values()), native_verified=False,
                  production=False, original_semantics_complete=False)
    result['status'] = 'ready_for_adapter' if result['ok'] else 'blocked'
    result['contract_id'] = _digest(result)
    return result


def assert_current(contract):
    """Re-resolve all requested files/declarations and compare the exact contract.

    Config/prefs/selected CSV/selected and declared tool bytes, missing targets,
    source-module changes and selection modifications invalidate a saved plan.
    No mtime or native tag is accepted as an identity substitute.
    """
    _module_current()
    if type(contract) is not dict or contract.get('schema') != SCHEMA:
        raise ConfigError('INVALID_CONTRACT')
    original = copy.deepcopy(contract)
    identity = original.pop('contract_id', None)
    if identity != _digest(original):
        raise ConfigError('CONTRACT_MODIFIED')
    try:
        current = resolve(**contract['request'])
    except (ConfigError, TypeError, KeyError) as exc:
        raise ConfigError('SOURCE_CHANGED', cause=str(exc)) from exc
    if current != contract:
        raise ConfigError('SOURCE_CHANGED', saved_contract_id=identity,
                          current_contract_id=current['contract_id'])
    return current


def for_plan(contract, domain):
    """Return fresh pinned bytes + adapter arguments for ONE explicit ready domain.

    Other requested domains may remain blocked and are not silently consumed.
    Call assert_current(contract) again immediately before parent's CAM context.
    Existing parsers must still reject unsupported row schemas/fields/geometry.
    """
    fresh = assert_current(contract)
    if domain not in fresh['domains']:
        raise ConfigError('DOMAIN_NOT_SELECTED', domain=domain)
    item = fresh['domains'][domain]
    if not item['ok']:
        raise ConfigError('DOMAIN_BLOCKED', domain=domain, errors=item['errors'])
    root = _root(fresh['request']['reference_root'])
    strategy, strategy_bytes = _read(root, item['strategy']['relative_path'])
    tool, tool_bytes = _read(root, item['effective_library']['relative_path'])
    if strategy != item['strategy'] or tool != item['effective_library']:
        raise ConfigError('SOURCE_CHANGED_DURING_READ')
    assert_current(fresh)
    return dict(contract_id=fresh['contract_id'], domain=domain,
                strategy=strategy, tool_library=tool,
                strategy_bytes=strategy_bytes, tool_library_bytes=tool_bytes,
                strategy_loader_kwargs=dict(path=strategy['path'], expected_sha256=strategy['sha256']),
                tool_selector_kwargs=dict(source_path=tool['path']),
                required_tool_result_sha256=tool['sha256'],
                envelope=copy.deepcopy(item['envelope']),
                selected_library_name=item['selected_library_name'],
                selected_library=copy.deepcopy(item['selected_library']),
                declared_library=copy.deepcopy(item['declared_library']),
                effective_library_name=item['effective_library_name'],
                effective_library=copy.deepcopy(item['effective_library']),
                library_resolution=copy.deepcopy(item['library_resolution']),
                diagnostics=copy.deepcopy(item['diagnostics']),
                original_library_precedence_verified=domain in MAIN_LIBRARY_POLICIES, source_units=None,
                interpretation_units=None, native_verified=False,
                requires=['explicit unit interpretation', 'existing strategy/tool schema validation',
                          'actual geometry and field support gates', 'assert_current before CAM context'])
