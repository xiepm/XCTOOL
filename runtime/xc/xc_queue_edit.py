"""Source-frame pending-queue edits. No NX objects are created or deleted.

The captured toolbar permits one selected feature, not recursive groups. Each
history item clears that feature's complete pending row list. Source matching
and execution gates remain owned by the source-frame coordinator.
"""
import copy
import hashlib
import json

VERSION='0.1.0'
SCHEMA='xc.queue_edit.v1'
PROFILE='ms_frame_source_1c9590_v1'
MAX_HISTORY=32
EVIDENCE=dict(path='research/main_ui_semantics_v1/CONTRACT.json',
    sha256='5287389bfc0e50222e4f406703328ef89bbde94d4ed0b58c36366dd1fe073731',
    chain=['BBDB40:BBEBD2 code1006','BC7D60:BC8DC8 ->84610 tree clear',
           'BD2110 pending feature rows writeback'],
    scope='single actual source-frame feature; no group recursion or existing CAM deletion',
    current_adapter='strict source-frame only; no ordinary-auto queue semantics claimed')


def _require(value,message):
    if not value:raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        allow_nan=False,separators=(',',':')).encode()).hexdigest()


def validate_request(request):
    if request is None:return None
    seen=set();current=request;depth=0
    while current is not None:
        depth+=1
        _require(depth<=MAX_HISTORY and id(current) not in seen,'QUEUE_EDIT_HISTORY_LIMIT_OR_CYCLE')
        seen.add(id(current))
        _require(type(current) is dict and set(current)=={'schema','plan_fingerprint','clear_feature_ids','previous'},
            'QUEUE_EDIT_REQUIRES_EXACT_FOUR_KEYS')
        _require(current['schema']==SCHEMA,'UNKNOWN_QUEUE_EDIT_SCHEMA')
        fingerprint=current['plan_fingerprint']
        _require(type(fingerprint) is str and len(fingerprint)==64 and
            all(c in '0123456789abcdef' for c in fingerprint),'INVALID_QUEUE_PLAN_FINGERPRINT')
        ids=current['clear_feature_ids']
        _require(type(ids) is list and len(ids)==1 and type(ids[0]) is str and bool(ids[0]),
            'QUEUE_CLEAR_REQUIRES_ONE_EXPLICIT_FEATURE')
        current=current['previous']
    return copy.deepcopy(request)


def for_plan(plan):
    _require(plan.get('config',{}).get('frame_strategy_profile')==PROFILE,
        'QUEUE_EDIT_SOURCEFRAME_ONLY')
    p=plan['frame_source_program'];active=plan.get('queue_edit_applied',{}).get('retained_feature_ids')
    features=[]
    for feature in p['input_features']:
        if active is not None and feature['id'] not in active:continue
        features.append(dict(feature_id=feature['id'],source_row_ids=[
            s['row_id'] for s in p['steps'] if s['geometry_scope']['feature_id']==feature['id']]))
    base=dict(schema='xc.queue_edit.base.v1',profile=PROFILE,
        owner={k:plan['analysis'][k] for k in ('part_tag','body_tag')},
        analysis_sha256=p['analysis_sha256'],source_program_sha256=p['program_sha256'],
        base_contract_sha256=plan['frame_source_contract_sha256'],features=features,
        scope='one feature complete pending queue; not a group or generated CAM')
    return dict(base,plan_fingerprint=digest(base))


def make_request(plan,feature_id):
    """UI entry; blocked source plans are reviewable/editable, not executable."""
    base=for_plan(plan)
    _require(plan.get('queue_edit_base')==base,'QUEUE_EDIT_PLAN_BASE_CHANGED')
    _require(type(feature_id) is str and feature_id in [f['feature_id'] for f in base['features']],
        'QUEUE_EDIT_UNKNOWN_OR_ALREADY_CLEARED_FEATURE')
    request=dict(schema=SCHEMA,plan_fingerprint=base['plan_fingerprint'],clear_feature_ids=[feature_id],
        previous=copy.deepcopy(plan['config'].get('queue_edit')))
    return validate_request(request)


def apply_to_fresh(plan,request):
    """Called only after the coordinator freshly rebuilt the previous history."""
    request=validate_request(request);_require(request is not None,'QUEUE_EDIT_REQUIRED')
    base=for_plan(plan)
    _require(plan.get('queue_edit_base')==base and request['plan_fingerprint']==base['plan_fingerprint'],
        'QUEUE_EDIT_STALE_PLAN_OR_OWNER_OR_SOURCE')
    _require(request['previous']==plan['config'].get('queue_edit'),'QUEUE_EDIT_HISTORY_CHANGED')
    feature_id=request['clear_feature_ids'][0]
    _require(feature_id in [f['feature_id'] for f in base['features']],
        'QUEUE_EDIT_UNKNOWN_OR_ALREADY_CLEARED_FEATURE')
    rows=[copy.deepcopy(s) for s in plan['frame_source_program']['steps']
        if s['geometry_scope']['feature_id']==feature_id]
    remaining=[f['feature_id'] for f in base['features'] if f['feature_id']!=feature_id]
    cleared=list(plan.get('queue_edit_applied',{}).get('cleared_feature_ids',[]))+[feature_id]
    return dict(schema='xc.queue_edit.receipt.v1',request=request,base=base,
        cleared_feature_id=feature_id,cleared_row_ids=[r['row_id'] for r in rows],cleared_steps=rows,
        cleared_feature_ids=cleared,retained_feature_ids=remaining,empty_queue=not remaining,
        existing_cam_deleted=False,fresh_original_replay=True,evidence=copy.deepcopy(EVIDENCE))
