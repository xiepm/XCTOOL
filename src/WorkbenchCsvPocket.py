"""Bounded V6 closed-pocket source chains. Keep original operation order, cutter IDs and reference tools."""
import math
import WorkbenchCsvSlot as slot
from WorkbenchCsvExterior import require
import WorkbenchCsvChamfer as ch
# Generated from the immutable v581 condition register. Each entry is qualified again from the selected CSV.
TABLES={
    'b19165493e70655fbc41ce6a45a85a7ffd6d9cae22f0e1e9b8aa3d026ba9c33c':'671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d',
    '632bfdbd2002cfd39c647e3eabb839ed1ba09b0619340532ff3fa98dfcbb0b45':'f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f',
    '0a05dbef724bb5aae73d10ce02cd1e2031a58143a85966206bfca20f735ed5a1':'8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
    '82dd60aca40378fe877dd932272546262619326e07fdd7a5f86ef56ea92b8a01':'8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
    '1e779804da638df572c518587114bd01c74dd2cfebf2778316473ab5ba4b8fa1':'8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
    '711c27ff923447c03e8d05b550ca4a763386dbc60f824f0620a7cbe09794846b':'8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
    '2c249308bae165221c5e9b6b7e50a5caf3c0941029f9d5f851c218f9520888a7':'671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d',
    '84d1ff0fc91cfc02aa23e634501edfe87ad5b91c6f232a7fe18d45efd3e4ff2a':'f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f',
}
STAGES={
    '526e083e28882c32be6f5f69e173301dd83376c6fa8826eea2268abb149e6a39':(':24:11086', '台阶粗', 'CavityMillingBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D10-粗'),
    'cbc7b97aa6faa345c3c0b57150ec48bd8134ec85380ad68666192804eb8e1c41':(':28:12927', 'D4光顺清角', 'ZLevelMillingBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D4-粗'),
    '174d3a335b18df0e6ad3283d15feb0ee7423277b623189e77d558727d73fe12a':(':31:14309', 'D2光顺清角', 'ZLevelMillingBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D2-粗'),
    '25874d2213f840b34e6dd83fbc57bd3eded02d706b4322015349dd80275efdfe':(':41:18915', '底面精', 'VolumeBased25DMillingOperationBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D4-精'),
    '2f4352af828abc1ea061a08b4d20aa2e6a1a50bec26fac57467f2658f210a02a':(':41:18915', '底侧精', 'VolumeBased25DMillingOperationBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D4-精'),
    '3e6985f811bbfe0a3cb194b9f42baf3e13628ec1b7c342facfcdacce18853e8a':(':39:17995', '底面精', 'VolumeBased25DMillingOperationBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D6-精'),
    '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc':(':39:17995', '底侧精', 'VolumeBased25DMillingOperationBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D6-精'),
    '0b7e1aa6f76f169414a10b09e67f59906ee7609b54e26d54dc31082aeb0b7e31':(':24:11082', '台阶粗', 'CavityMillingBuilder', '934c84d156d76cd4feeb268ab1eb33bf60fc08d7f862df9e9cd877e6c144b221', 'D10'),
    'a9d82374a27b36968fed2dfcf67f2fa94de58b8f5a7e92715e0deecc0dd3a225':(':28:12911', 'D4光顺清角', 'ZLevelMillingBuilder', '934c84d156d76cd4feeb268ab1eb33bf60fc08d7f862df9e9cd877e6c144b221', 'D4'),
    '333ec096b0e31e6a31f26aaaf1b81b39d1432da6ed4a4691cdae160934d1eaaa':(':31:14284', 'D2光顺清角', 'ZLevelMillingBuilder', '934c84d156d76cd4feeb268ab1eb33bf60fc08d7f862df9e9cd877e6c144b221', 'D2'),
    '32517cb6032e6cebcd0550901b8de4aa8ecb4a25facfba80973f0cc374ebf780':(':41:18860', '底面精', 'VolumeBased25DMillingOperationBuilder', '934c84d156d76cd4feeb268ab1eb33bf60fc08d7f862df9e9cd877e6c144b221', 'E4'),
    '4201f6c72e0ba3f0d0c2898f7318477a2f25f3aa4e0344a4776625e82ec497b8':(':41:18860', '底侧精', 'VolumeBased25DMillingOperationBuilder', '934c84d156d76cd4feeb268ab1eb33bf60fc08d7f862df9e9cd877e6c144b221', 'E4'),
    'f10cbbcc2272ff45eae16e548ed50d2ef368b1d00c985232493b2b2a4bc28c17':(':39:17946', '底面精', 'VolumeBased25DMillingOperationBuilder', '934c84d156d76cd4feeb268ab1eb33bf60fc08d7f862df9e9cd877e6c144b221', 'E6'),
    '31e2ee748312678277711a0b29184bce0b2b0d2f69e8bcd51964665c0e697d34':(':39:17946', '底侧精', 'VolumeBased25DMillingOperationBuilder', '934c84d156d76cd4feeb268ab1eb33bf60fc08d7f862df9e9cd877e6c144b221', 'E6'),
    '7d45f7ccc9ce038b2fa2f79f8ec534d8039c9d95bbb077b5845f6a9fe95d1269':(':24:11082', '台阶粗', 'CavityMillingBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D10'),
    '1a4192dbceecb6de9b6ab26cb441b5520bfb4d04b26f30cd1ba1de8b5b90f98d':(':28:12911', 'D4光顺清角', 'ZLevelMillingBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D4'),
    'df4f8619a57ba6e267d635ff00834fc79e3b4e7f53d352c81e890aa6c232422f':(':31:14284', 'D2光顺清角', 'ZLevelMillingBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'D2'),
    'c4063893c67af7e79920e8d850caf2c3db91bcd4a311bbbe9b8413f0203c3fa8':(':41:18860', '底面精', 'VolumeBased25DMillingOperationBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'E4'),
    '01451c93d86fd9f5e34889188b5b2f9e9f2d447fc3a773fbea0f583337d6d90e':(':41:18860', '底侧精', 'VolumeBased25DMillingOperationBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'E4'),
    '66333ee86eaa373604d28cdd53f1f05e78bc12fc10ab40fb2e4d8d9dafb4ff3e':(':39:17946', '底面精', 'VolumeBased25DMillingOperationBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'E6'),
    'ef19d1f6ec97e545a79d9581187d09e6e0eb24175767914b73700174584c183a':(':39:17946', '底侧精', 'VolumeBased25DMillingOperationBuilder', '6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd', 'E6'),
}

BLOCKS={1054:('301','303','303','503','503'),1070:('301','303','503','503'),
        1085:('301','503','503'),1099:('301','303','503','503')}

# The V6 9-1 variant has the same operation records, in different CSV blocks.
MAIN_TABLE='443ebd42c755dc41e82d0275cece8cdd6eaf5a5ebe7e90861dfa776c2916a40a'
TABLES[MAIN_TABLE]='8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f'
EQUIVALENT={1115:1054,1132:1070,1148:1085,1163:1099}
VARIANT={i:BLOCKS[k] for i,k in EQUIVALENT.items()}

# Binding by full CSV hash and source line. The wide variants use D6 for
# finishing even where the smaller closed pocket family calls for D4.
WIDE={1128:('301','303','303','503','503'),1144:('301','303','503','503')}
WIDE_SETS={0: ('526e083e28882c32be6f5f69e173301dd83376c6fa8826eea2268abb149e6a39',
     'cbc7b97aa6faa345c3c0b57150ec48bd8134ec85380ad68666192804eb8e1c41',
     '174d3a335b18df0e6ad3283d15feb0ee7423277b623189e77d558727d73fe12a',
     '3e6985f811bbfe0a3cb194b9f42baf3e13628ec1b7c342facfcdacce18853e8a',
     '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc'),
 1: ('0b7e1aa6f76f169414a10b09e67f59906ee7609b54e26d54dc31082aeb0b7e31',
     'a9d82374a27b36968fed2dfcf67f2fa94de58b8f5a7e92715e0deecc0dd3a225',
     '333ec096b0e31e6a31f26aaaf1b81b39d1432da6ed4a4691cdae160934d1eaaa',
     'f10cbbcc2272ff45eae16e548ed50d2ef368b1d00c985232493b2b2a4bc28c17',
     '31e2ee748312678277711a0b29184bce0b2b0d2f69e8bcd51964665c0e697d34'),
 2: ('7d45f7ccc9ce038b2fa2f79f8ec534d8039c9d95bbb077b5845f6a9fe95d1269',
     '1a4192dbceecb6de9b6ab26cb441b5520bfb4d04b26f30cd1ba1de8b5b90f98d',
     'df4f8619a57ba6e267d635ff00834fc79e3b4e7f53d352c81e890aa6c232422f',
     '66333ee86eaa373604d28cdd53f1f05e78bc12fc10ab40fb2e4d8d9dafb4ff3e',
     'ef19d1f6ec97e545a79d9581187d09e6e0eb24175767914b73700174584c183a')}
WIDE_IDS={h:WIDE_SETS[i] for h,i in {'0a05dbef724bb5aae73d10ce02cd1e2031a58143a85966206bfca20f735ed5a1': 1,
 '1e779804da638df572c518587114bd01c74dd2cfebf2778316473ab5ba4b8fa1': 2,
 '2c249308bae165221c5e9b6b7e50a5caf3c0941029f9d5f851c218f9520888a7': 0,
 '443ebd42c755dc41e82d0275cece8cdd6eaf5a5ebe7e90861dfa776c2916a40a': 2,
 '632bfdbd2002cfd39c647e3eabb839ed1ba09b0619340532ff3fa98dfcbb0b45': 0,
 '711c27ff923447c03e8d05b550ca4a763386dbc60f824f0620a7cbe09794846b': 2,
 '82dd60aca40378fe877dd932272546262619326e07fdd7a5f86ef56ea92b8a01': 1,
 '84d1ff0fc91cfc02aa23e634501edfe87ad5b91c6f232a7fe18d45efd3e4ff2a': 0,
 'b19165493e70655fbc41ce6a45a85a7ffd6d9cae22f0e1e9b8aa3d026ba9c33c': 0}.items()}

def wide_line(h,k):
    return {1194:1128,1211:1144}.get(k) if h==MAIN_TABLE else (k if k in WIDE else None)

def wide_steps(h,k,stages,d):
    key=wide_line(h,k)
    if not key:return True
    first=WIDE_IDS[h]
    expected=first if key==1128 else first[:2]+first[-2:]
    w,r,z=d['width_mm'],d['inner_radius_mm'],d['depth_mm']
    return (tuple(a['row_sha256'] for a in stages)==expected and 65.<w<=150. and
        1.<=z<=10. and (1.<=r<=1.01 if key==1128 else 2.<=r<4.99))

def wide_native(plan,r,floor):
    # Cross-check the nine UF faces with NX's own pocket and its dimensions.
    nr=plan['nx_feature_recognition'];d=r['dimensions']
    g,=[a for a in nr['features'] if sorted(a['face_tags'])==sorted(r['face_tags'])]
    o,=[t for t in g['observations'] if t['mode']=='Parametric']
    p=o['parameters']['values']
    x,y,z,X,Y,Z=floor['bounds']
    require(nr['status']=='ok' and nr['restored'] and nr['direction']==[0,0,1]
        and o['type']=='POCKET_RECTANGULAR_STRAIGHT' and not o['parameters']['errors']
        and math.dist([p[k]for k in ('LENGTH','WIDTH','DEPTH','RADIUS','BOTTOM_RADIUS')],
            [d['length_mm'],d['width_mm'],d['depth_mm'],d['inner_radius_mm'],0.])<1.e-6
        and math.dist([p[k+'_POSITION']for k in 'XYZ'],[(x+X)/2,(y+Y)/2,z+d['depth_mm']])<1.e-6
        and math.dist([p[k+'_ORIENTATION_D']for k in 'XYZ'],[0.,0.,-1.])<1.e-6,
        '宽型腔与 NX 识别的面组、半径、尺寸或方向不同')

def block_map(h):
    if h==MAIN_TABLE:return {**VARIANT,1194:WIDE[1128],1211:WIDE[1144]}
    return {**BLOCKS,**WIDE} if h in WIDE_IDS else BLOCKS

def selected_main(ref,h):
    from pathlib import Path
    if h==slot.TABLE:return slot.selected(ref)
    return (h==MAIN_TABLE and ref.get('sha256')==TABLES[h]
        and Path(ref['path']).name=='FBSJ自动钻孔刀库.ms')

def library_notice(h=MAIN_TABLE):
    if h==slot.TABLE:return slot.notice()
    return '原表声明产品加工刀库，单件按已绑定的主刀库 FBSJ自动钻孔刀库 验证，未从其他刀库补刀'

def library_policy(policy,h):
    """Pin the path-free evidence extract, separately from the selected files.

    Cases 17/18 observed main-library selection for the demo slots only.
    They do not establish full feature, template or native coverage.
    """
    from pathlib import Path
    import hashlib,json
    try:raw=Path(__file__).with_name('WorkbenchFramePolicy.json').read_bytes()
    except OSError:return False
    if hashlib.sha256(raw).hexdigest()!='62845c8a264544c49c8ae565d73f93c2d111a0c731e765c9cc4fa37034424f12':
        return False
    data=json.loads(raw)
    if not isinstance(policy,dict) or not isinstance(policy.get('evidence'),dict):return False
    return (policy.get('policy')==data['policy']=='captured_main_library_without_piece_override'
        and policy['evidence'].get('sha256')==data['source_sha256']=='0081a1d5fea1f21aaaf6757efffa1551a0928f27433ec8829b544892570bcf7f'
        and policy.get('scope')==data['scope'] and policy.get('native_observed_scope')==data['native_observed_scope']
        and policy.get('verification')=='saved_instruction_dataflow_and_native_case17_case18'
        and policy.get('native_verified') is False and policy.get('multi_piece_override_lifecycle_verified') is False
        and policy.get('empty_main_fallback_verified') is data['empty_main_fallback_verified'] is False
        and h in data['frame_sha256'])

def confirm_main(plan):
    from pathlib import Path
    import xc_part_process_config as cfg
    import hashlib
    bound=plan['workbench_binding']['resources']
    h=bound['frame']['sha256']
    ref=bound['tool_library']
    require(library_policy(cfg.FRAME_LIBRARY_POLICY,h),'框槽主刀库规则证据缺失或不匹配，请核对独立版安装')
    require(selected_main(ref,h) and ref==plan['process_lookup']['tool_library']
        and all(hashlib.sha256(Path(v['path']).read_bytes()).hexdigest()==v['sha256'] for v in (ref,bound['frame'])),
        '仅允许已绑定主刀库和指定的框槽表')
    return True

def uid(a):
    if a['csv_sha256']==slot.TABLE:return slot.uid(a)
    key,sub,builder,sha,tool=STAGES[a['row_sha256']]
    require(a['subtype']==sub and a['tool']==tool and a['nx_builder']==builder and a['native_sha256']==sha
        and a['nx_subtype'] and a['unique_tool'],'型腔刀具或工序与原表不符')
    return TABLES[a['csv_sha256']]+key

def eligible(q,r):
    try:
        src=r.get('source') or {}
        if src.get('sha256')==slot.TABLE:return slot.eligible(q,r)
        if (r.get('kind')!='rounded_rectangular_pocket' or r.get('state')!='csv' or r.get('thread_data') or
            src.get('line') not in block_map(src.get('sha256')) or src.get('sha256')not in TABLES or r['level'] not in ('P1','P2')
            or r['base_status']!='matched' or q['tool_library']['sha256']!=TABLES[src['sha256']]):return False
        block=src['line'];rows=r['stages'];d=r['dimensions']
        return (tuple(a['process_type']for a in rows)==block_map(src['sha256'])[block] and
            wide_steps(src['sha256'],block,rows,d) and len(r['face_tags'])==len(set(r['face_tags']))==9 and d['family']==12 and d['subtype']==0 and
            0.<d['depth_mm']<=10. and min(d['length_mm'],d['width_mm'])>11. and
            all(a['csv_sha256']==src['sha256'] and a['line']==block+8+i and uid(a) for i,a in enumerate(rows)))
    except (TypeError,ValueError,IndexError,KeyError):return False

def validate_volume(plan,rows):
    a=plan['analysis'];cfg=plan['config'];bound=plan['workbench_binding']['resources']
    q=plan['process_lookup']
    if bound['frame']['sha256']==slot.TABLE:return slot.validate_volume(plan,rows)
    require(rows and len(q['items'])==len(rows)+1 and len(rows)<=8 and
        all(eligible(q,r) and r['source']['sha256']==bound['frame']['sha256'] for r in rows) and
        q['tool_library']==bound['tool_library'],'仅支持已核对的框槽原表和刀库组合')
    if bound['frame']['sha256']==MAIN_TABLE:
        require(selected_main(bound['tool_library'],MAIN_TABLE) and
            all(library_notice() in r['limits'] for r in rows),'缺少单件主刀库来源说明')
    ref,=[t for t in q['items'] if t['kind']=='exterior' and t['state']=='reference' and not t['stages']]
    require(a['units']=='mm' and cfg['mcs_origin']==cfg['setup_binding']['mcs_origin']==[0.,0.,0.]
        and all(cfg[k]==0. for k in ('stock_top','stock_side','stock_bottom')),'型腔试算需原点基准及六面净尺寸毛坯')
    x,y,z,X,Y,Z=a['bounds']
    faces={v['tag']:v for v in a['faces']}
    require(len(faces)==len(a['faces'])==6+9*len(rows),'存在其他未匹配几何')
    top,=ref['face_tags']
    occupied=set();surface=faces[top]
    require(surface['normal'][2]>.999999 and surface['uf_type']==22 and
        math.dist(surface['bounds'],[x,y,Z,X,Y,Z])<1.e-6 and len(surface['edge_tags'])==4+8*len(rows),'外形基准或顶面开口不符')
    used=set()
    for r in rows:
        d=r['dimensions'];seed,=d['seed_face_tags'];floor=faces[seed]
        lo,bot,h,hi,end,h1=floor['bounds']
        radius=d['inner_radius_mm'];height=d['depth_mm']
        require(not occupied.intersection(r['face_tags']) and set(r['face_tags'])=={seed,*d['side_face_tags']} and
            len(d['side_face_tags'])==8 and floor['uf_type']==22 and len(set(floor['edge_tags']))==8 and
            floor['normal'][2]>.999999 and min(lo-x,bot-y,X-hi,Y-end)>0. and z<h<Z and
            abs(h-h1)<1.e-6 and abs(Z-h-height)<1.e-6 and
            math.dist(sorted([hi-lo,end-bot]),sorted([d['length_mm'],d['width_mm']]))<1.e-6,
            '型腔底面与尺寸不符')
        occupied.update(r['face_tags'])
        walls=[];arcs=[]
        for tag in d['side_face_tags']:
            f=faces[tag];e=set(f['edge_tags']);b=f['bounds']
            require(len(e)==4 and len(e.intersection(floor['edge_tags']))==1 and
                abs(b[2]-h)<1.e-6 and abs(b[5]-Z)<1.e-6,'侧壁没有完整连接顶面与底面')
            rim,=e.intersection(surface['edge_tags'])
            require(rim not in used,'上边重复');used.add(rim)
            if f['uf_type']==22 and abs(f['normal'][2])<1.e-6:walls.append(f)
            if f['uf_type']==16 and f['sense']==-1 and abs(f['direction'][2])>.999999 and abs(f['radius']-radius)<1.e-6:
                arcs.append(f)
        require(len(arcs)==len(walls)==4 and radius>0.,'型腔侧壁或圆角不符')
        for u,du in ((lo,1.),(hi,-1.)):
            for v,dv in ((bot,1.),(end,-1.)):
                U=u+du*radius;V=v+dv*radius
                arc,=[f for f in arcs if math.dist(f['bounds'],[min(u,U),min(v,V),h,max(u,U),max(v,V),Z])<1.e-6]
                neighbors=[f for f in walls if set(f['edge_tags'])&set(arc['edge_tags'])]
                require(len(neighbors)==2 and all(any(math.dist(f['normal'],n)<1.e-6 for f in neighbors)
                    for n in ([du,0.,0.],[0.,dv,0.])),'侧壁不与圆角连续')
        first=r['source']['line'];w=d['width_mm']
        if wide_line(r['source']['sha256'],first):wide_native(plan,r,floor)
        else:require({1054:12<=w<=59 and .99<=radius<=1.99,1070:12<=w<=59 and 1.99<=radius<=2.99,
            1085:12<=w<=65 and 4.99<=radius<=30,1099:12<=w<=65 and 1.99<=radius<=30}[EQUIVALENT.get(first,first)] and (height>=1 or EQUIVALENT.get(first,first)==1099),
            '原表区间不符')
        match,=[t for t in plan['template_matches']if t['feature_id']==r['feature_id']]
        require(match['source']==bound['frame'] and match['status']=='matched' and match['block_line']==first
            and set(match['face_tags'])==set(r['face_tags']) and
            [(t['line'],t['row_sha256'])for t in match['rows']]==[(t['line'],t['row_sha256'])for t in r['stages']],
            '条件命中行与所选原表不一致')
    rest=[f for k,f in faces.items()if k not in occupied]
    require(len(rest)==6 and all(f['uf_type']==22 for f in rest),'型腔之外的几何待核对')
    for i in range(3):
        for sgn in (-1,1):
            normal=[0.,0.,0.];normal[i]=float(sgn)
            box=list(a['bounds']);box[i if sgn>0 else i+3]=box[i+3 if sgn>0 else i]
            require(sum(math.dist(f['normal'],normal)<1.e-6 and math.dist(f['bounds'],box)<1.e-6 for f in rest)==1,
                '外表面与净尺寸毛坯不符')
    return True

def independent(plan):
    q=plan.get('process_lookup',{})
    rows=[r for r in q.get('items',[])if eligible(q,r)]
    if not rows:return False
    try:return validate_volume(plan,rows)
    except (KeyError,IndexError,TypeError,ValueError):return False

def read(b,nx,op,prior=False):
    uf=nx.UF.UFSession.GetUFSession();cp=b.CutParameters
    step=b.CutLevel.GlobalDepthPerCut
    ref=b.ReferenceTool
    return dict(ch.feeds(b,nx),floor_stock=uf.Param.AskDoubleValue(op.Tag,264),
        side_stock=uf.Param.AskDoubleValue(op.Tag,265),depth_per_cut=uf.Param.AskDoubleValue(op.Tag,342),
        mode=str(step.StepoverType),distance=step.DistanceBuilder.Value,ipw=str(cp.IpwType),
        check_ipw=cp.CheckIpwCollisions,range_type=str(b.CutLevel.RangeType),
        change=b.ToolChangeSetting.ZoffsetToggle,zoffset=b.ToolChangeSetting.Zoffset.Value,
        ref=ref.Name if prior else ref.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1))

def validate(ev):
    from WorkbenchCsvFrame import require_guard
    a=ev['source'];f=a['parameter_source']
    require(a['process_type']=='303' and uid(a)==ev['tool'] and a['nx_builder']=='ZLevelMillingBuilder'
        and len(ev['geom_tags'])==len(set(ev['geom_tags']))==9,'清角工序或选面变化')
    require([float(f[k]) for k in ('side_stock','floor_stock','depth_per_cut','stepover','spindle_rpm','cut_feed')]
        ==[-200.,-200.,-2.,-1.,-1.,-1.] and not f['reference_tool'],'不能覆盖清角母版设置')
    prior=ev['prior'];actual=ev['actual'];key=actual['ref']
    expect='D10' if a['subtype']=='D4光顺清角' else 'D4'
    ch.confirm_feeds(ev)
    require(key.startswith(TABLES[a['csv_sha256']]+':') and prior['ref']==expect and prior['check_ipw'] and
        prior['zoffset']==0. and dict(prior,ref=key,change=False)==actual and
        ev['writes']==dict(ref=key,change=False),'清角参考刀、偏置或继承参数不符')
    if ev.get('retained'):require_guard(ev)

def reference(r,a):
    i=r['stages'].index(a)
    require(0<i<=2 and r['stages'][i-1]['process_type']==('301' if i==1 else '303'),'缺少参考刀工序')
    return uid(r['stages'][i-1])

def make(ctx,nx,item,a,ev):
    import complex_cam as cc,WorkbenchCsvMilling as mill,WorkbenchCsvSlope as geo
    setup=ctx['setup'];oc=setup.CAMOperationCollection
    tool=ctx['tools'][ev['tool']];body=ctx['body'];fixture,=ctx['fixtures']
    require(nx.Session.GetSession().IsBatch and uid(a)==ev['tool'],'清角仅允许所选刀库及 NX 副本')
    tags=item['face_tags'];key=reference(item,a)
    ref=ctx['tools'][key]
    op=oc.Create(ctx['program'],ctx['method'],tool,ctx['wp'],a['template'],a['subtype'],
        nx.CAM.OperationCollection.UseDefaultName.FalseValue,ev['name'])
    setup.SetTemplateStatus([op],False,False)
    for k,v in [('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
                ('TEMPLATE',a['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        require(type(b).__name__==a['nx_builder'],'清角原生类型变化')
        ev.update(prior=read(b,nx,op,True),geom_tags=tags,builder=type(b).__name__)
        mill.inherit_registers(b)
        cc._core._geometry_binding(b,'PartGeometry',[body])
        cc._core._geometry(b,'CutAreaGeometry',[ctx['faces'][tag]for tag in tags],0.,ctx['cfg']['tolerance'])
        g=b.CheckGeometry;gs=g.CreateGeometrySet();gs.Selection.Add([fixture]);g.GeometryList.Append(gs)
        b.ReferenceTool=ref
        if ev['prior']['change']:
            require(ev['prior']['zoffset']==0.,'非零 Z 偏置不能清除')
            b.ToolChangeSetting.ZoffsetToggle=False
        ev['writes']=dict(ref=key,change=False)
        import WorkbenchFeedDrive as drive
        proof=drive.nominal(ctx,nx,b,op,ev['tool'])
        cc._core._commit(b)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        drive.verify_nominal(b,nx,tool,op,proof)
        mill.check_registers(b,tool,nx)
        require(b.ReferenceTool.Tag==ref.Tag,'原刀具引用变化')
        geometry(b,body,fixture,tags,cc)
        ev['actual']=read(b,nx,op)
        validate(ev)
    return op

def geometry(b,body,fixture,tags,cc):
    for g,ids in ((b.PartGeometry,[body.Tag]),(b.CheckGeometry,[fixture.Tag]),(b.CutAreaGeometry,tags)):
        require(sorted(cc._core._tags(g))==sorted(ids),'型腔清角切削区域异常')

def _reference_operation(operations,op,program_view,feature,stage,tool_id):
    """Resolve the original CSV row inside this program, independent of translated titles."""
    from WorkbenchProcess import attr
    fields={'FEATURE':feature,'LINE':str(stage['line']),'TABLE':stage['csv_sha256'],
            'HASH':stage['row_sha256'],'TEMPLATE':stage['native_sha256'],'TOOL':tool_id}
    require(all(fields.values()),'清角前序的来源证据不完整')
    program=op.GetParent(program_view).Tag
    candidates=[item for item in operations if item.Tag!=op.Tag and
                all(attr(item,'XC_CSV_'+key)==value for key,value in fields.items()) and
                item.GetParent(program_view).Tag==program]
    require(len(candidates)==1,'清角前序工序缺失或重复，请核对程序组、特征、模板行及刀具')
    return candidates[0]

def verify(b,op,nx,plan,ev,body,fixture,mapped):
    import complex_cam as cc
    q=plan['process_lookup']
    r,=[row for row in q['items']if row['feature_id']==ev['feature']]
    a=ev['source']
    require(eligible(q,r) and ev['geom_tags']==r['face_tags'] and reference(r,a)==ev['actual']['ref'],
        '重开后型腔清角区域或参考刀不符')
    geometry(b,body,fixture,[mapped(t)for t in ev['geom_tags']],cc)
    validate(ev)
    previous=r['stages'][r['stages'].index(a)-1]
    part=nx.Session.GetSession().Parts.Work
    ref=_reference_operation(part.CAMSetup.CAMOperationCollection,op,
        nx.CAM.CAMSetup.View.ProgramOrder,ev['feature'],previous,uid(previous))
    return (b.ReferenceTool.Tag==ref.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag
        and read(b,nx,op)==ev['actual'])
