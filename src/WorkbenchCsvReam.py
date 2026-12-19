"""Require an explicit finish on the actual cylinder. D alone cannot distinguish a reamed hole."""
import math
from WorkbenchCsvExterior import require
from WorkbenchCsvPilot import close
from WorkbenchReamRows import GROUPS,LIBRARIES,DIM,IDS,FIELDS,TEN,TEN_THROUGH
import WorkbenchAluminiumRows as al
DIM={**DIM,**{(al.SPECIAL,name):value for (lib,name),value in DIM.items() if lib==al.LIB}}
TITLE='XC_HOLE_FINISH'
NOTICE='已核对圆柱面 XC_HOLE_FINISH=REAM、钻前直径与原铰刀。只验证名义几何，不代表实际公差放行。'

def requested(p,item):
    if item.get('role')!='hole':return False
    tags=set(item.get('face_tags',[]))
    return any(f.get('tag')in tags and (TITLE in f.get('attributes',{}) or
        TITLE in f.get('attribute_readback',{}).get('unsupported_or_duplicate_titles',[])) for f in p['analysis']['faces'])

def verify(p,item,ref):
    m=p['original_hole_matches'][item['feature_id']]
    segment,=m['feature']['segments']
    tag,=item['descriptor']['seed_face_tags']
    face,=[f for f in p['analysis']['faces']if f['tag']==tag]
    rim,=[f for f in p['analysis']['faces']if f['tag']in item['descriptor']['cone_face_tags']]
    if close(item['descriptor']['diameter_mm'],5.):
        require(face['color']==segment['color']==150,'原表 Ø5 铰孔要求圆柱面颜色号 150')
    selected=p['workbench_binding']['resources']['tool_library']
    require(face['attributes_complete'] and segment['attributes_complete'] and rim['attributes_complete']
        and face['attribute_readback']==dict(unsupported_or_duplicate_titles=[],source='NXObject.GetUserAttributes')
        and face['attributes']==segment['attributes']=={TITLE:'REAM'} and not rim['attributes']
        and segment['face_tag']==tag and not item['threads'] and not m['feature'].get('threads')
        and not p['workbench_binding'].get('hole_intents') and ref['sha256']in GROUPS
        and (selected['sha256']==LIBRARIES[ref['sha256']] or
             (LIBRARIES[ref['sha256']]==al.LIB and al.selected(selected,ref['sha256']))),
        '需要明确的铰孔属性、无冲突的孔要求及原铰刀所在主刀库')

def sequence(h,line):
    return line in GROUPS.get(h,{})

def planar(a):
    import WorkbenchCsvBoreMill as bm
    if bm.row(a):return a['line']==512 and a['process_type']=='18' and a['subtype']=='PLANAR_CHAMFER'
    # Same row text may occur for other diameters. Never authorize by text alone.
    seq=TEN.get(a.get('csv_sha256'),{}).get(451)
    return bool(seq and a.get('line')==462 and a.get('row_sha256')==seq[2][-1]
        and a.get('process_type')=='18' and a.get('subtype')=='PLANAR_CHAMFER')

def eligible(r):
    h=r['source']['sha256'];key=LIBRARIES[h]
    import WorkbenchCsvDrills as drills
    is_ten=r['source']['line'] in TEN.get(h,{})
    if is_ten:
        start,pilot,finish,bevel=r['stages']
        key=al.SPECIAL if h==al.FRONT else key
        if not planar(bevel) or any(drills.common(a)!=key for a in r['stages']):return False
    else:start,pilot,bevel,finish=r['stages']
    tags=[a['process_type'] for a in r['stages']]
    d=r['dimensions']['diameter_mm'];depth=r['dimensions']['depth_mm']+.3
    pstart,ppilot,pbevel,pfinish=[a['parameter_source'] for a in (start,pilot,bevel,finish)]
    spot=float(pstart['specified_depth']);width=float(pbevel['side_stock'])
    D,FL=DIM[key,pilot['tool']];D2,FL2=DIM[key,finish['tool']]
    if is_ten:
        # Never reinterpret the through and blind offsets as cumulative depth.
        # NX reads one of them according to the actual hole termination.
        if h in TEN_THROUGH:
            blind_offset,bevel_mode=TEN_THROUGH[h]
            if not (r['kind']=='countersunk_through_bore' and r['dimensions']['segments']==1
                and ppilot['depth_type']==pfinish['depth_type']=='14' and pbevel['depth_type']==bevel_mode
                and ppilot['start_type']==pbevel['start_type']=='11' and pfinish['start_type']=='14'
                and float(ppilot['floor_stock'])==.5 and float(pfinish['floor_stock'])==blind_offset
                and all(float(v['top_offset'])==float(v['specified_depth'])==0 for v in (ppilot,pfinish,pbevel))):
                return False
        elif not pfinish['depth_type']==ppilot['depth_type']=='11':return False
        if not (close(d,10.) and close(width,-.3) and close(float(pbevel['bottom_offset']),1.)
            and close(float(pbevel['floor_stock']),0.) and float(pbevel['depth_per_cut'])==-2.
            and float(ppilot['bottom_offset'])==float(pfinish['bottom_offset'])==1.5
            and depth>1.):return False
        width=-width
    required=drills.common(pilot)
    if required!=key and not (key==al.LIB and required==al.SPECIAL):return False
    return (NOTICE in r['limits'] and tags==(['11','12','14','18'] if is_ten else ['11','12','17','14']) and close(d,D2) and close(d-D,.2)
        and all(drills.common(a)==required and a['tool']!='{自动}' for a in r['stages'])
        and all(a['parameter_source']['hole_segment']=='0' for a in r['stages'])
        and close(width,.3) and 0<spot<=min(d/2+width,DIM[key,start['tool']][1])
        and (1.<DIM[key,bevel['tool']][1] if is_ten else (d/2+width<=DIM[key,bevel['tool']][1] and d/2+width<depth))
        and depth+float(ppilot['bottom_offset'])+D/2/math.tan(drills.half_angle(pilot))<=FL
        and depth+float(pfinish['bottom_offset'])<=FL2)

def check_source(a,t):
    import WorkbenchCsvDrills as drills,WorkbenchCsv as cv
    key=drills.common(a)
    d,fl=DIM[key,a['tool']]
    require(t['name']==a['tool'] and close(t['dimensions_mm']['D'],d) and close(t['dimensions_mm']['FL'],fl)
        and 0<fl<=t['dimensions_mm']['L'] and not t['dimensions_mm']['R'],'原铰孔工序刀具尺寸变化')
    f=t['fields']
    if a['process_type']=='12':
        cv.check_drill_label(t)
        angle=drills.half_angle(a)
        require(t['family']=='drill' and t['codes']==[0,2,0] and close(f['230']['value'],2*math.degrees(angle))
            and abs(f['240']['value']-d/2/math.tan(angle))<=.00051,'预钻刀型或钻尖长度不符')
    else:
        require(a['process_type']=='14' and t['family']=='ream' and t['codes']==[0,2,6] and
            all(f[k]['value']==0 for k in ('228','248','260')),'铰刀必须为原库直刃圆柱类型')
    return t
