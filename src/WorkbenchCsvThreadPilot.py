"""Only prepare tap drill holes. Never infer a tapping operation from a nominal diameter."""
from WorkbenchCsvExterior import require
from WorkbenchCsvPilot import close
from WorkbenchThreadPilotRows import GROUPS,FIELDS,WIDTH

TITLE='XC_HOLE_FINISH'
VALUE='THREAD_PILOT_ONLY'
NOTICE='原表仅有打点、底孔钻削和孔口倒角。已核对 THREAD_PILOT_ONLY 标注，不含攻丝。'

# Two unmodified V9 rows select the 118 degree tool with a suffixed designation.
# It is not a numerical diameter input. Qualify the complete file and offset.
ALLOY_ID='671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d:198:90878'
ALLOY_NOTE='Z5.01合金钻标记与库内直径不同。按原记录 Ø5、118° 验证副本，实物待核对。'
def alloy(a):
    c=a.get('drill_candidate')or{}
    entry=GROUPS.get(a.get('csv_sha256'),{}).get(a.get('line',0)-9)
    return (entry is not None and entry[0]=='M6牙孔-穿孔' and entry[2][1]==a.get('row_sha256')
        and c.get('source_id')==ALLOY_ID and c.get('name')=='Z5.01合金钻'
        and c.get('diameter_mm')==5. and c.get('flute_mm')==20.)

def sequence(h,line):
    return line in GROUPS.get(h,{})

def requested(p,item):
    tags=set(item.get('face_tags',[]))
    return any(f['tag']in tags and f.get('attributes',{}).get(TITLE)==VALUE for f in p['analysis']['faces'])

def verify(p,item,ref):
    m=p['original_hole_matches'][item['feature_id']]
    segment,=m['feature']['segments']
    tag,=item['descriptor']['seed_face_tags']
    face,=[f for f in p['analysis']['faces']if f['tag']==tag]
    rim,=[f for f in p['analysis']['faces']if f['tag']in item['descriptor']['cone_face_tags']]
    empty=dict(unsupported_or_duplicate_titles=[],source='NXObject.GetUserAttributes')
    require(item['kind']=='countersunk_through_bore' and face['attributes_complete']
        and segment['attributes_complete'] and rim['attributes_complete']
        and face['attribute_readback']==rim['attribute_readback']==empty
        and face['attributes']==segment['attributes']=={TITLE:VALUE} and not rim['attributes']
        and segment['face_tag']==tag and not item['threads'] and not m['feature'].get('threads')
        and not p['workbench_binding'].get('hole_intents') and ref['sha256']in GROUPS,
        '仅限已明确标注底孔、无其他螺纹要求的贯通孔')

def width(p,item):
    if not requested(p,item):return .3
    import WorkbenchCsvDrills as drills
    ref=p['workbench_binding']['resources']['hole']
    c=drills.candidate(p,item,ref)
    h=ref['sha256'];line=c['source']['line']
    if drills.back.sequence(h,line):return drills.back.width(drills.back.GROUPS[h][line][0])
    name=GROUPS[h][line][0]
    return WIDTH[name]
