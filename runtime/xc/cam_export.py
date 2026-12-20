"""Export explicit, valid native operations to a new NX standard CLSF file."""
import hashlib
import importlib.util
import os
from pathlib import Path
from datetime import datetime
import uuid

import cam_verification

VERSION = '0.1.0'
ROOT = Path(__file__).resolve().parent


def export_clsf(part, operation_names):
    result = dict(ok=False, action='export_clsf', version=VERSION, artifact_written=False,
                  production_nc=False, errors=[])
    try:
        check = cam_verification.verify(part, operation_names, execute=False)
        result['native_path_check'] = check
        if not check['ok']:
            raise ValueError('Native path inspection failed: ' + str(check['errors']))
        import NXOpen.CAM
        by_name = {str(op.Name): op for op in part.CAMSetup.CAMOperationCollection}
        chosen = [by_name[name] for name in operation_names]
        # A private, unique directory prevents accidental overwriting of an
        # existing export. NX2412's MOM exporter needs Windows path separators.
        directory = ROOT / 'exports' / (datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:12])
        directory.mkdir(parents=True, exist_ok=False)
        path = directory / 'toolpaths.clsf'
        part.CAMSetup.OutputClsf(chosen, 'CLSF_STANDARD', os.path.normpath(str(path)),
                                NXOpen.CAM.CAMSetup.OutputUnits.Metric)
        data = path.read_bytes()
        if not data:
            raise ValueError('NX produced an empty CLSF file')
        result.update(ok=True, status='exported', artifact_written=True, path=str(path),
                      bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                      units='mm', operations=list(operation_names), part_path=part.FullPath)
        # The export remains available even if its motion dialect is outside
        # the independent parser's supported scope.
        try:
            parser_path = ROOT / 'validation' / 'verify_clsf.py'
            spec = importlib.util.spec_from_file_location('xc_export_clsf_reader', str(parser_path))
            parser = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(parser)
            try:
                text, encoding = data.decode('utf-8-sig'), 'utf-8-sig'
            except UnicodeDecodeError:
                text, encoding = data.decode('mbcs'), 'mbcs'
            parsed = parser.parse_clsf(text, units='mm')
            actual = [section['name'] for section in parsed['sections']]
            result['clsf_readback'] = dict(parser_version=parser.VERSION, encoding=encoding,
                parse_complete=parsed['parse_complete'], exported_order=actual,
                requested_order_preserved=actual == operation_names,
                geometry_or_material_removal_checked=False)
            if not parsed['parse_complete'] or actual != operation_names:
                result['status'] = 'exported_unverified'
        except Exception as exc:
            result.update(status='exported_unverified', readback_error=type(exc).__name__+': '+str(exc))
    except Exception as exc:
        result.update(ok=False, status='failed')
        result['errors'].append(type(exc).__name__+': '+str(exc))
    return result
