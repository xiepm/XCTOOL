"""Bounded native template reuse. No vendor executable is loaded."""
import hashlib
from pathlib import Path

PATH = Path(__file__).resolve().parent / 'Application/templates/xc_ms_frame_v1.prt'
SHA256 = '7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce'
TYPE = 'xc_ms_frame_v1'
ROUTES = {'rough': 'CAVITY_MILL', 'steep_finish': 'ZLEVEL_PROFILE',
          'floor_finish': 'PLANAR_MILL', 'holes': 'HOLE_MILLING',
          'shallow_finish': 'FIXED_CONTOUR'}

def evidence():
    actual = hashlib.sha256(PATH.read_bytes()).hexdigest()
    if actual != SHA256:
        raise ValueError('Registered template changed: ' + str(PATH))
    return dict(path=str(PATH), sha256=actual, template_type=TYPE,
                original_relative_path='Template/Cam/PartAutoCam/ms_cam_frame.prt')

def route(spec):
    if spec['kind'] == 'holes' and spec.get('segment_count') == 2:
        spec['template_reuse_exception'] = dict(
            candidate=evidence(), subtype='HOLE_MILLING', applied=False,
            reason='MS template returned segment depth 17 instead of full-entry depth 25 in native stepped-hole test; retain qualified hole_making/HOLE_MILLING StepRun')
        return
    spec['template_source'] = evidence()
    spec['default_template'] = dict(template=spec['template'], subtype=spec['subtype'])
    spec.update(template=TYPE, subtype=ROUTES[spec['kind']])

def register(session, nx, operations):
    source = evidence()
    for part in session.Parts:
        if part.FullPath and Path(part.FullPath).stem.lower() == TYPE:
            if Path(part.FullPath).resolve() != PATH.resolve() or part.IsModified:
                raise ValueError('Template name collision or modified loaded template')
    if TYPE not in session.CAMSession.GetTemplateTypes():
        session.CAMSession.AddTemplateType(str(PATH))
    available = set(session.CAMSession.GetTemplateSubtypes(TYPE, nx.CAM.CAMSession.ObjectSubtype.Operation))
    required = {s['subtype'] for s in operations if s['template'] == TYPE}
    if not required <= available:
        raise ValueError('Missing native template subtypes: ' + str(sorted(required-available)))
    return dict(**source, required_subtypes=sorted(required), registered=True,
                api='NX2412 CAMSession.AddTemplateType; internal API, version-specific')

def initial_readback(builder, spec):
    """Record source values before configuration; do not confuse them with final intent."""
    row = dict(template=spec['template'], subtype=spec['subtype'])
    for name, read in (
        ('spindle_rpm', lambda: float(builder.FeedsBuilder.SpindleRpmBuilder.Value)),
        ('cut_feed', lambda: float(builder.FeedsBuilder.FeedCutBuilder.Value)),
        ('depth_per_cut', lambda: float(builder.DepthPerCut.Value)),
        ('cut_pattern', lambda: str(builder.CutPattern.CutPattern)),
    ):
        try: row[name] = read()
        except AttributeError: pass  # Not every operation family has these fields.
    return row
