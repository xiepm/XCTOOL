"""Cross-check original tapping rows with NX symbolic data before ranking. Never infer intent from a tool label."""
import math

PAIRS={'f36095af4ffdf07574e77e8918fb54f0e6fb98c6786b165ce01f1c55555f5f52':(41,45,46),
       '45e1f274037b2f594821a684d59916889b8336f81425fdbd8643889425e726d9':(44,49,50)}
V9='f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f'
PILOT='7b673799bdf5fdcda27261f31591582e6b6bf13cda2bde2858f87e32d99639a4'
TAP='b63e4e2210c9eeb0c8b9ecd8513c9b5e7acb4ef25a4052220cfc86a02e38bde3'
TITLE='XCWB_THREAD'
VALUE='M8x1.25_R_DEPTH15'
def require(ok,message):
    if not ok:raise ValueError(message)

def pos(x):
    require(not isinstance(x,bool) and math.isfinite(float(x)) and float(x)>0,'螺纹尺寸或工艺量无效')
    return float(x)

def close(a,b):
    return abs(pos(a)-pos(b))<=1.e-6

def feed_note(f,pitch):
    # Field conventions differ among the CSV versions. A numeric match cannot
    # choose the native feed unit or authorize the NC cycle.
    rate=pos(f['cut_feed']);rpm=pos(f['spindle_rpm'])
    rev=close(rate,pitch);minute=close(rate/rpm,pitch)
    require(rev!=minute,'原表进给与 NX 螺距、转速无法唯一对应')
    return '每转' if rev else '每分钟'

def nominal(symbol):
    major=pos(symbol['major_mm']);minor=pos(symbol['minor_mm']);pilot=pos(symbol['pilot_mm'])
    require(0<minor<major and 0<pilot<major and pos(symbol['pitch_mm'])<major
        and 0<pos(symbol['angle_deg'])<180 and pos(symbol['thread_depth_mm'])>0
        and symbol['hand']=='right','螺纹标注尺寸或旋向尚未核实')
    return major

def check_row(index,fields,symbol):
    require(fields['process_type']=='15','非攻丝工序')
    status,note=index.check('hole',fields)
    require(status=='intent','原表丝锥未能唯一绑定 · '+note)
    tool=index.resolve(fields['tool_name'])
    require(tool['family']=='tap' and tool['sha256']==index.lib.ref['sha256'],'丝锥类型或刀库发生变化')
    major=nominal(symbol);pitch=pos(symbol['pitch_mm'])
    dims=tool['dimensions_mm'];d=pos(dims['D']);p=tool['fields']['2A8']['value']
    require(close(d,major) or close(d,symbol['pilot_mm']),'丝锥原库直径与公称直径及底孔均不符')
    require(p==0. or close(p,pitch),'原库螺距与 NX 不符')
    require(pos(symbol['thread_depth_mm'])<pos(dims['FL'])<=pos(dims['L']),'丝锥刃长不足或没有导入余量')
    unit=feed_note(fields,pitch)
    return tool,'丝锥 #%d · NX 螺距 %g mm · 原库%s · 原表进给数值符合%s用量，循环单位待核'%(
        tool['index']+1,pitch,'未填螺距' if not p else '螺距相符',unit)

def inspect(p,item,annotations,ref,index,face_map,rows):
    tags=item['face_tags'];desc=item['descriptor']
    faces=[face_map[t] for t in tags]
    marked=any(TITLE in f.get('attributes',{}) or TITLE in f.get('attribute_readback',{}).get('unsupported_or_duplicate_titles',[])for f in faces)
    operations=item.get('rows') or []
    taps=[s for s in operations if s.get('process_type')=='15']
    if not taps and not marked:
        require(not (annotations and item['kind']=='blind_bore' and ref and ref['sha256'] in PAIRS),
            '复杂吸盘螺纹盲孔缺少原表要求的 XCWB_THREAD 属性，不能替换为普通钻孔')
        return []
    require(ref and (item.get('source')or{}).get('sha256')==ref['sha256'] and item['status']=='matched'
            and len(taps)==1,'螺纹标注未匹配唯一原表攻丝行，禁止用普通钻孔代替')
    require(not p.get('workbench_binding',{}).get('hole_intents'),'另有逐孔攻丝设置，需要先核对来源')
    symbols=[s for s in p['nx_feature_recognition']['threads'] if s.get('face_tag')in tags]
    require(len(symbols)==1 and symbols==annotations==item.get('threads'),'需要同一孔面的唯一 NX 螺纹标注')
    symbol=symbols[0];nominal(symbol)
    segments=[s for s in desc['axial_segments'] if s['face_tag']==symbol['face_tag']]
    require(len(segments)==1 and close(segments[0]['diameter'],symbol['pilot_mm'])
        and pos(symbol['thread_depth_mm'])<=pos(segments[0]['depth']),'螺纹底孔直径或孔深与 NX 标注不符')
    tap=taps[0];h=ref['sha256']
    f=rows['hole',h][tap['line']]['fields']
    tool,note=check_row(index,f,symbol)
    require(tap.get('tool_id')==tool['id'] and tap['tool']==tool['name'],'丝锥来源与表中记录不一致')
    notes=[note]
    if h not in PAIRS:return notes+['仅核对攻丝行的尺寸和进给数值，未验证整组加工']
    block,a,b=PAIRS[h]
    require(item['kind']=='blind_bore' and desc['family']==15 and len(desc['axial_segments'])==1
        and item['block_line']==block and [(s['line'],s['row_sha256'])for s in operations]==[(a,PILOT),(b,TAP)]
        and index.lib.ref['sha256']==V9 and tool['id']==V9+':185:84856','复杂吸盘原行、孔型或 V9 刀具不相符')
    face=face_map[symbol['face_tag']]
    require(face['attributes_complete'] and face['attributes'].get(TITLE)==VALUE
        and not face['attribute_readback']['unsupported_or_duplicate_titles'],'复杂吸盘螺纹属性缺少、重复或不相符')
    require(close(symbol['major_mm'],8.) and close(symbol['pitch_mm'],1.25) and close(symbol['angle_deg'],60.)
        and close(symbol['pilot_mm'],6.8) and close(symbol['thread_depth_mm'],15.)
        and close(f['specified_depth'],15.),'原表要求 M8×1.25 右旋，牙深 15 mm')
    first=rows['hole',h][a]['fields']
    require(index.check('hole',first)[0]=='named','底孔钻头待核对')
    drill=index.resolve(first['tool_name'])
    depth=pos(first['specified_depth'])
    require(close(depth,20.) and close(segments[0]['depth'],depth)
        and close(desc['depth_mm'],depth),'原表指定底孔深度为 20 mm，与当前盲孔不符')
    require(drill['id']==operations[0].get('tool_id')==V9+':115:52818' and
        close(drill['dimensions_mm']['D'],symbol['pilot_mm']) and drill['dimensions_mm']['FL']>=depth,
        '底孔钻头记录或刃长不符')
    tip=drill['fields']['230']['value'];length=drill['fields']['240']['value']
    require(0<pos(tip)<180 and abs(pos(length)-symbol['pilot_mm']*.5/math.tan(math.radians(tip/2)))<.00051,
        '钻尖角与钻尖长度冲突')
    notes.append('Z6.8 钻尖长 %g mm，原表指定 20 mm。平底孔需另核孔底成形，当前仅预览'%length)
    notes.append('有效牙深与 G84 指定深度均为 15 mm，需核对丝锥导入长度和孔底间隙')
    return notes
