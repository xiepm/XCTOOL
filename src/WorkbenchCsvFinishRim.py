"""The rear tables only chamfer the exposed rim on an already bored blank."""
from WorkbenchCsvExterior import require
from WorkbenchCsvPilot import close
from WorkbenchFinishRimRows import GROUPS,FIELDS

TITLE='XC_HOLE_FINISH'
PILOT='THREAD_PILOT_ONLY'
FINE='REAMED_RIM_ONLY'
PLAIN='PLAIN_RIM_ONLY'
NOTICE='已核对预钻通孔及孔口要求，仅在反面倒角。未钻孔、铰孔或攻丝，孔径精度待实测。'

def sequence(h,line):
    return line in GROUPS.get(h,{})

def width(name):
    if name.startswith('精孔'):return .3
    from WorkbenchThreadPilotRows import WIDTH
    return WIDTH[name]

def eligible(r):
    return NOTICE in r['limits'] and len(r['stages'])==1

def pick(p,item,h,candidates):
    m=p['original_hole_matches'][item['feature_id']]
    segment,=m['feature']['segments']
    tag,=item['descriptor']['seed_face_tags']
    face,=[f for f in p['analysis']['faces']if f['tag']==tag]
    rim,=[f for f in p['analysis']['faces']if f['tag']in item['descriptor']['cone_face_tags']]
    want=face['attributes'].get(TITLE)
    empty=dict(unsupported_or_duplicate_titles=[],source='NXObject.GetUserAttributes')
    require(item['kind']=='countersunk_through_bore' and face['attributes_complete']
        and segment['attributes_complete'] and rim['attributes_complete']
        and face['attribute_readback']==rim['attribute_readback']==empty
        and want in (PILOT,FINE,PLAIN) and face['attributes']==segment['attributes']=={TITLE:want}
        and not rim['attributes'] and segment['face_tag']==tag and not item['threads']
        and not m['feature'].get('threads') and not p['workbench_binding'].get('hole_intents'),
        '反面只加工已贯通孔口，要求唯一、明确的普通孔、精孔或螺纹底孔标注')
    if want==PLAIN:
        # Explicitly requested rear contour only. The caller still checks the
        # actual depth, tool, pre-bored body, face binding and table hashes.
        import WorkbenchRimRows as rows
        hits=[c for c in candidates if h==rows.STEEL and c['source']['line'] in rows.CONTOURS]
    else:
        prefix='精孔' if want==FINE else 'M'
        hits=[c for c in candidates if sequence(h,c['source']['line'])
            and GROUPS[h][c['source']['line']][0].startswith(prefix)]
    require(len(hits)==1,'该反面孔表没有匹配所选孔径和用途的唯一孔口工序')
    if hits[0]['name']=='精孔D5.0穿':
        require(face['color']==segment['color']==150,'原表 Ø5 精孔要求圆柱面颜色号 150')
    return hits
