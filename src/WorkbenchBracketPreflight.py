"""Read-only candidate checks for the orthogonal flange scheduler."""
from collections import Counter

import WorkbenchBracket as bracket
import WorkbenchPreflight as pf
import WorkbenchRadialEntry as radial
import WorkbenchRegionPlan as schedule


def project(part,plan,rough,finish,drills,large):
    """Consume _targets once, before any CAM operation is created.

    Targets already include spotting, drill-tip and through-hole extensions.
    Reapplying those corrections here would move the planned endpoints.
    """
    cfg=plan['config']
    records=[]
    cache={}
    seen=Counter()

    def mill(area,tool,conditional=False):
        # P4.bind runs its regular rough cycle even on the two local repairs.
        # It takes the smaller declared tolerance, not the indexed default.
        r=pf._mill('SRC_'+area,tool,'rough',{},cfg,None,cache)
        tol=cfg['tolerance']
        r.update(tolerance=min(tol,cfg.get('rough_tolerance',tol)),conditional=conditional,
                 wall_stock=0.,floor_stock=0.,departure_feed=r['retract_feed'],step_feed=r['feed'])
        records.append(r)

    for axis,area,bores,jobs in bracket._groups(drills,large):
        mill(area,rough)
        for key,row in bores:
            seg,=row['segments']
            r=pf._base(key,'HOLE_MILLING',finish,cfg,cache)
            if (row['kind']!='radial_through_bore' or tuple(seg['axis'])!=axis or
                    row.get('thread') or row.get('thread_data') or seg.get('projected_rim') or
                    r['kind']!='flat' or seg['diameter']<=1.89*r['d']):
                raise ValueError('支架大孔不符合独立螺旋铣削条件 '+key)
            controls=radial.trial(cfg,r['d'],seg['diameter'],r['fl'])
            # Per-turn descent is determined by the centreline diameter and
            # ramp, independent of the layer limit and total through depth.
            r.update(depth=seg['depth'],hole_diameter=seg['diameter'],floor_stock=0.,
                     stepdown=controls['layer'],stepover=controls['radial'],
                     helix_diameter=controls['helix_diameter'],ramp_deg=controls['ramp_deg'])
            records.append(r)
            seen[row['feature_id'],'HOLE_MILLING']+=1
        for row,job,tool,seg in jobs:
            sub=job['stage']['subtype']
            r=pf._base(job['name'],sub,tool,cfg,cache)
            if sub=='SPOT_DRILLING':r['kind']='spot'
            r.update(depth=seg['depth'],hole_diameter=seg['diameter'])
            records.append(r)
            seen[row['feature_id'],sub]+=1
    # Check even the unselected shoulders. Only an actual IPW may skip them.
    for _,area in bracket._REST:mill(area,finish,True)

    expected=Counter()
    large_ids={row['feature_id'] for row in large}
    items=[it for it in plan['process_lookup']['items'] if it['level']!='REF']
    if not items or len(items)!=len({it['feature_id'] for it in items}):
        raise ValueError('支架孔特征清单为空或重复')
    for it in items:
        uid=it['feature_id']
        stages=('HOLE_MILLING',) if uid in large_ids else ('SPOT_DRILLING','DRILLING')
        expected.update((uid,sub) for sub in stages)
    if expected!=seen:raise ValueError('支架装夹与原孔工序清单不符')
    for r in records:
        if not r.get('tool_id') or r['tool_id'].startswith('virtual:'):
            raise ValueError('支架刀具来源未绑定 '+r['name'])
        r['engage_feed']=r['approach_feed']
    return schedule._assess_candidates(part,plan,records)
