"""Single part, exact CSV and library identities, pure circular holes in rectangular blanks."""
from pathlib import Path
import math,hashlib
from WorkbenchCsvExterior import require
# Derived from the v581 original table inventory, revalidated against the live table before creation.
PAIRS={'375fd5751c2f93b8bfc26bcf4661b42093ed3b2152128873e47bb1e6c65930c2': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {1002: (1010,
                                                                              ('46491b39591126adfa6e0de00515140b12d77c86971f9ad6de2821a3b2a4a1ed',
                                                                               'f58ad5081f01c8dc15e18de463874183802d8bfa812b404a5ef4309068a77ead',
                                                                               '0a9b84e8ac2999665cab800ce506d130f5f73dd4f5456a885b1b771fe0a7870e')),
                                                                       1034: (1042,
                                                                              ('6079bb61240bb165aea44bf1cec4bf52b4bac611be64b826cd652de96cfea917',
                                                                               '37fc90a3989848997568e2bb543fd811cec0c431b7c437552aff16eacfd17fba',
                                                                               '342e48567a9bdb640ca266cfe1a16ddd650ffd34fe17a42e91cf7842017ef7ff'))}),
 '4140ad4bc13a83984d0e9e67e6e5a67c71faeb3164339e5270ef8536f74646b6': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {1002: (1010,
                                                                              ('37cad005c997029a6e82c8883fa93d130fc02cb40d4b54f1ceb7f19c3bbd1f2a',
                                                                               '9d05e44b97bf210b4ccf425b00c7f2d0cfa75fc786e4351cd4aba3d2b76dd309',
                                                                               '1373538e768bfd285b75861ce0b80ac1f1586c299c2689c3bb0e09df9e176423')),
                                                                       1034: (1042,
                                                                              ('b587e448fcfb905ee91f0961e3ab2542b9d9575ecb2599d3b26fd4c30c1a1372',
                                                                               '816c726f3da2590662d168d08292c0038a9de74d3dd113b95f654e443b8b380a',
                                                                               'f56b96b10e9479f6e5be21592a3546b20a6f9434b8ca78aa324c31bf9474c767'))}),
 '45e1f274037b2f594821a684d59916889b8336f81425fdbd8643889425e726d9': ('XCWB_V9_Complex',
                                                                      'f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f',
                                                                      {18: (23,
                                                                            ('6956621fd6f620825aeaa922f07d6b86417eee760a30f92d89879afec511117d',
                                                                             'da6377ebd14e2d69b114947a1cdf412780d8dc70e457bca38ec4622e3b103ed2',
                                                                             '365a522c1811cc1415e7b78a26b40c9a9b7676e9a8cdf2078d2b103b10b7437b')),
                                                                       27: (32,
                                                                            ('f159440defc4a94dca009d9c1c3de9d42316f5759c62a00f8b230876b8ba82d5',
                                                                             'f562c3de2e15008461c6a58a45dead06f1d76c6b6097417a4a7ceaf52420b43d',
                                                                             'eda2ad4e5d70a03d1048b7d11fe58e13e91ed0ff493b337cb6a88dbec63bd856')),
                                                                       36: (41,
                                                                            ('6d743236e0426c4e73f62514b60602826dcfa15c5f02afaed66e2916092f89a8',
                                                                             'c562e737e0e171f6bfcdf18399e7ba885a912d7cccf0d8adcae4952e68199a75'))}),
 '5bfae99e239e9554b54f68ef9b40c43e5aa0e487f21a4f5c03044b4e0bf94f38': ('FBSJ自动钻孔刀库_1',
                                                                      '671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d',
                                                                      {1002: (1010,
                                                                              ('f89714dd16727905523be73ab1440138f43247eb09598c1795a2a33efc805096',
                                                                               'c2d078cc179d20ede999e1e8f6bb59a7b87faa86fd56db93d01c72e8acdd4389',
                                                                               '65bfc12ee33c55d825db393d3bce8b028821f139614a112d3813e2d15f7aefe7')),
                                                                       1034: (1042,
                                                                              ('e09c57311912120c252e8fa4e853b864652aa56f0c2dbf604ad7a48bdf2c2d35',
                                                                               '8205d759ed95d6b499cd697518b784bf5cd122762ea3e9c379fb8ee7f73f3829',
                                                                               '52c1bc0a689a1cee601236b7ab6af29fd5c22c2492ba80c8640d51939c1dbc76'))}),
 '5c4ac90cdb36583a77fb61fad86c520a2f2905568fd5ef3d0ada07657be36c43': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {1012: (1020,
                                                                              ('37cad005c997029a6e82c8883fa93d130fc02cb40d4b54f1ceb7f19c3bbd1f2a',
                                                                               '9d05e44b97bf210b4ccf425b00c7f2d0cfa75fc786e4351cd4aba3d2b76dd309',
                                                                               '1373538e768bfd285b75861ce0b80ac1f1586c299c2689c3bb0e09df9e176423')),
                                                                       1044: (1052,
                                                                              ('b587e448fcfb905ee91f0961e3ab2542b9d9575ecb2599d3b26fd4c30c1a1372',
                                                                               '816c726f3da2590662d168d08292c0038a9de74d3dd113b95f654e443b8b380a',
                                                                               'f56b96b10e9479f6e5be21592a3546b20a6f9434b8ca78aa324c31bf9474c767'))}),
 '7e8aa450daec4cf38ed9f28e71793cfbcc0379f5889265c3c48d29bc16795b6a': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {1002: (1010,
                                                                              ('1d20d9b452958ebe1aeb386b5a9c5f8d4155f6a0ac65ea8602e40be8e3b9c051',
                                                                               'b9dc0a7ec89f286be43d25998256e475fc8368dea82173ac3c395078c4d46d15',
                                                                               'ffa9d03e73f9c6dd667300e8f9ded040e497d49ccf8f5b385a379fc3e38150ad')),
                                                                       1034: (1042,
                                                                              ('2b22596c915b59069c3e3daec85ab87632a9f46568a5aa3effb494dd52ff3e79',
                                                                               '1032d5d6d00c2e1980b03bf9a4c29350d371a640ac3867782d3832a6f5758419',
                                                                               '18f9e9f15cb2e600f41927172812fcb447326e3baaa50e041722f6c224231c38'))}),
 'b694af540641432889f042e923a49047d098017bfa4dd45d03baa46620899150': ('FBSJ自动钻孔刀库_1',
                                                                      '671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d',
                                                                      {1002: (1010,
                                                                              ('f89714dd16727905523be73ab1440138f43247eb09598c1795a2a33efc805096',
                                                                               'c2d078cc179d20ede999e1e8f6bb59a7b87faa86fd56db93d01c72e8acdd4389',
                                                                               '65bfc12ee33c55d825db393d3bce8b028821f139614a112d3813e2d15f7aefe7')),
                                                                       1034: (1042,
                                                                              ('e09c57311912120c252e8fa4e853b864652aa56f0c2dbf604ad7a48bdf2c2d35',
                                                                               '8205d759ed95d6b499cd697518b784bf5cd122762ea3e9c379fb8ee7f73f3829',
                                                                               '52c1bc0a689a1cee601236b7ab6af29fd5c22c2492ba80c8640d51939c1dbc76'))}),
 'd4b8cb91eff1ad26752f1ecc585f48ecf3f9327dfb011a2d30d13d6c40d56c6f': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {1002: (1010,
                                                                              ('37cad005c997029a6e82c8883fa93d130fc02cb40d4b54f1ceb7f19c3bbd1f2a',
                                                                               '9d05e44b97bf210b4ccf425b00c7f2d0cfa75fc786e4351cd4aba3d2b76dd309',
                                                                               '1373538e768bfd285b75861ce0b80ac1f1586c299c2689c3bb0e09df9e176423')),
                                                                       1034: (1042,
                                                                              ('b587e448fcfb905ee91f0961e3ab2542b9d9575ecb2599d3b26fd4c30c1a1372',
                                                                               '816c726f3da2590662d168d08292c0038a9de74d3dd113b95f654e443b8b380a',
                                                                               'f56b96b10e9479f6e5be21592a3546b20a6f9434b8ca78aa324c31bf9474c767'))}),
 'f36095af4ffdf07574e77e8918fb54f0e6fb98c6786b165ce01f1c55555f5f52': ('XCWB_V9_Complex',
                                                                      'f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f',
                                                                      {18: (22,
                                                                            ('6956621fd6f620825aeaa922f07d6b86417eee760a30f92d89879afec511117d',
                                                                             'da6377ebd14e2d69b114947a1cdf412780d8dc70e457bca38ec4622e3b103ed2',
                                                                             '365a522c1811cc1415e7b78a26b40c9a9b7676e9a8cdf2078d2b103b10b7437b')),
                                                                       26: (30,
                                                                            ('f159440defc4a94dca009d9c1c3de9d42316f5759c62a00f8b230876b8ba82d5',
                                                                             'f562c3de2e15008461c6a58a45dead06f1d76c6b6097417a4a7ceaf52420b43d',
                                                                             'eda2ad4e5d70a03d1048b7d11fe58e13e91ed0ff493b337cb6a88dbec63bd856')),
                                                                       34: (38,
                                                                            ('6d743236e0426c4e73f62514b60602826dcfa15c5f02afaed66e2916092f89a8',
                                                                             'c562e737e0e171f6bfcdf18399e7ba885a912d7cccf0d8adcae4952e68199a75'))}),
 '35ddec24b68439e46d6798bbc7f5fd4f5d7e0e9fecb31852ba96862dc2199155': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {911: (919,
                                                                             ('46491b39591126adfa6e0de00515140b12d77c86971f9ad6de2821a3b2a4a1ed',
                                                                              'f58ad5081f01c8dc15e18de463874183802d8bfa812b404a5ef4309068a77ead',
                                                                              '0a9b84e8ac2999665cab800ce506d130f5f73dd4f5456a885b1b771fe0a7870e')),
                                                                       943: (951,
                                                                             ('6079bb61240bb165aea44bf1cec4bf52b4bac611be64b826cd652de96cfea917',
                                                                              '37fc90a3989848997568e2bb543fd811cec0c431b7c437552aff16eacfd17fba',
                                                                              '342e48567a9bdb640ca266cfe1a16ddd650ffd34fe17a42e91cf7842017ef7ff'))})}
RECORDS={'0a9b84e8ac2999665cab800ce506d130f5f73dd4f5456a885b1b771fe0a7870e': ('DK-45', '孔侧E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 '1032d5d6d00c2e1980b03bf9a4c29350d371a640ac3867782d3832a6f5758419': ('DK-45', '孔底', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '1373538e768bfd285b75861ce0b80ac1f1586c299c2689c3bb0e09df9e176423': ('DK-6061', '孔侧E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 '18f9e9f15cb2e600f41927172812fcb447326e3baaa50e041722f6c224231c38': ('DK-45', '孔侧', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '1d20d9b452958ebe1aeb386b5a9c5f8d4155f6a0ac65ea8602e40be8e3b9c051': ('DK-45', '孔粗D6', 'CylinderMillingBuilder', 'D6', '26:11997', '13'),
 '2b22596c915b59069c3e3daec85ab87632a9f46568a5aa3effb494dd52ff3e79': ('DK-45', '孔粗', 'CylinderMillingBuilder', 'D10', '24:11082', '13'),
 '342e48567a9bdb640ca266cfe1a16ddd650ffd34fe17a42e91cf7842017ef7ff': ('DK-45', '孔侧', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '365a522c1811cc1415e7b78a26b40c9a9b7676e9a8cdf2078d2b103b10b7437b': ('DK-6061', '孔铣-精', 'CylinderMillingBuilder', 'D4-粗', '28:12927', '13'),
 '37cad005c997029a6e82c8883fa93d130fc02cb40d4b54f1ceb7f19c3bbd1f2a': ('DK-6061', '孔粗D6', 'CylinderMillingBuilder', 'D6', '26:11997', '13'),
 '37fc90a3989848997568e2bb543fd811cec0c431b7c437552aff16eacfd17fba': ('DK-45', '孔底', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '46491b39591126adfa6e0de00515140b12d77c86971f9ad6de2821a3b2a4a1ed': ('DK-45', '孔粗D6', 'CylinderMillingBuilder', 'D6', '26:11997', '13'),
 '52c1bc0a689a1cee601236b7ab6af29fd5c22c2492ba80c8640d51939c1dbc76': ('DK-6061', '孔侧', 'CylinderMillingBuilder', 'D10-精', '37:17074', '13'),
 '6079bb61240bb165aea44bf1cec4bf52b4bac611be64b826cd652de96cfea917': ('DK-45', '孔粗', 'CylinderMillingBuilder', 'D10', '24:11082', '13'),
 '65bfc12ee33c55d825db393d3bce8b028821f139614a112d3813e2d15f7aefe7': ('DK-6061', '孔侧E6', 'CylinderMillingBuilder', 'D6-精', '39:17995', '13'),
 '6956621fd6f620825aeaa922f07d6b86417eee760a30f92d89879afec511117d': ('DK-6061', '孔铣', 'CylinderMillingBuilder', 'D4-粗', '28:12927', '13'),
 '6d743236e0426c4e73f62514b60602826dcfa15c5f02afaed66e2916092f89a8': ('DK-6061', '孔铣', 'CylinderMillingBuilder', 'D6-粗', '26:12007', '13'),
 '816c726f3da2590662d168d08292c0038a9de74d3dd113b95f654e443b8b380a': ('DK-6061', '孔底', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '8205d759ed95d6b499cd697518b784bf5cd122762ea3e9c379fb8ee7f73f3829': ('DK-6061', '孔底', 'CylinderMillingBuilder', 'D10-精', '37:17074', '13'),
 '9d05e44b97bf210b4ccf425b00c7f2d0cfa75fc786e4351cd4aba3d2b76dd309': ('DK-6061', '孔底E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 'b587e448fcfb905ee91f0961e3ab2542b9d9575ecb2599d3b26fd4c30c1a1372': ('DK-6061', '孔粗', 'CylinderMillingBuilder', 'D10', '24:11082', '13'),
 'b9dc0a7ec89f286be43d25998256e475fc8368dea82173ac3c395078c4d46d15': ('DK-45', '孔底E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 'c2d078cc179d20ede999e1e8f6bb59a7b87faa86fd56db93d01c72e8acdd4389': ('DK-6061', '孔底E6', 'CylinderMillingBuilder', 'D6-精', '39:17995', '13'),
 'c562e737e0e171f6bfcdf18399e7ba885a912d7cccf0d8adcae4952e68199a75': ('DK-6061', '孔铣-精', 'CylinderMillingBuilder', 'D6-粗', '26:12007', '13'),
 'da6377ebd14e2d69b114947a1cdf412780d8dc70e457bca38ec4622e3b103ed2': ('DK-6061',
                                                                      '底面精',
                                                                      'VolumeBased25DMillingOperationBuilder',
                                                                      'D4-粗',
                                                                      '28:12927',
                                                                      '29'),
 'e09c57311912120c252e8fa4e853b864652aa56f0c2dbf604ad7a48bdf2c2d35': ('DK-6061', '孔粗', 'CylinderMillingBuilder', 'D10-粗', '24:11086', '13'),
 'eda2ad4e5d70a03d1048b7d11fe58e13e91ed0ff493b337cb6a88dbec63bd856': ('DK-6061', '孔铣-精', 'CylinderMillingBuilder', 'D6-粗', '26:12007', '13'),
 'f159440defc4a94dca009d9c1c3de9d42316f5759c62a00f8b230876b8ba82d5': ('DK-6061', '孔铣', 'CylinderMillingBuilder', 'D6-粗', '26:12007', '13'),
 'f562c3de2e15008461c6a58a45dead06f1d76c6b6097417a4a7ceaf52420b43d': ('DK-6061',
                                                                      '底面精',
                                                                      'VolumeBased25DMillingOperationBuilder',
                                                                      'D6-粗',
                                                                      '26:12007',
                                                                      '29'),
 'f56b96b10e9479f6e5be21592a3546b20a6f9434b8ca78aa324c31bf9474c767': ('DK-6061', '孔侧', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 'f58ad5081f01c8dc15e18de463874183802d8bfa812b404a5ef4309068a77ead': ('DK-45', '孔底E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 'f89714dd16727905523be73ab1440138f43247eb09598c1795a2a33efc805096': ('DK-6061', '孔粗D6', 'CylinderMillingBuilder', 'D6-粗', '26:12007', '13'),
 'ffa9d03e73f9c6dd667300e8f9ded040e497d49ccf8f5b385a379fc3e38150ad': ('DK-45', '孔侧E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13')}
PARTS={'DK-45': 'a22a5c0cec34ce72f2efd21d878a900aa65844a7ca34d95916f60a9994d51f22',
 'DK-6061': 'f5c3323af51c540de97eab5f64a558f99a5ef4fb32d8ef047aedc931c4e40a5a'}
MIXED=('f36095af4ffdf07574e77e8918fb54f0e6fb98c6786b165ce01f1c55555f5f52', '45e1f274037b2f594821a684d59916889b8336f81425fdbd8643889425e726d9')
OVERRIDE='4140ad4bc13a83984d0e9e67e6e5a67c71faeb3164339e5270ef8536f74646b6'
import WorkbenchCsvPilot as pilot
PAIRS.update(pilot.PAIRS)
RECORDS.update(pilot.RECORDS)
import WorkbenchCsvCycles as cycles
PAIRS.update(cycles.PAIRS)
RECORDS.update(cycles.RECORDS)
PARTS['ms_cam_hole2']=cycles.NATIVE
PARTS['ms_cam_hole9']=cycles.HOLE9

def notice():
    return '原孔表声明铝-自动钻孔刀库，当前单件实际采用已绑定的 FBSJ自动钻孔刀库，未跨库补刀'

def selected(ref,h):
    name,sha,_=PAIRS[h]
    return Path(ref['path']).name==name+'.ms' and ref['sha256']==sha

def library_policy(pol):
    import json
    # Use the pinned, path-free policy extract in the standalone payload.
    # Revalidate the source attestation, not an optional development directory.
    raw=Path(__file__).with_name('WorkbenchHolePolicy.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!='caef390b23b4e26b00721ecb831868f8eea204dc6e3c1b9a2e536e95105a2b44':return False
    data=json.loads(raw)
    return (pol['policy']==data['policy']=='captured_main_library_without_piece_override' and
            data['source_sha256']==pol['evidence']['sha256']=='29a9e1b9b1580363a69ea4e6c4b005337266a96115b9cffe92dd1eb9ea57f7ff')

def confirm(p):
    import xc_part_process_config as cfg
    ref=p['workbench_binding']['resources']
    q=p['process_lookup']
    h=ref['hole']['sha256']
    require(q['tool_library']==ref['tool_library'] and (selected(q['tool_library'],h) or
        (cycles.drills.al.selected(q['tool_library'],h) and independent(p)))
        and all(hashlib.sha256(Path(ref[k]['path']).read_bytes()).hexdigest()==ref[k]['sha256']
            for k in ('hole','tool_library')),'刀库或孔表绑定已变更')
    if h==OVERRIDE or h in pilot.TABLES:
        require(library_policy(cfg.MAIN_LIBRARY_POLICIES['hole']),
            '需重新核对主刀库选择依据')
    return True

def uid(a):
    if cycles.drills.bm.row(a):return cycles.drills.bm.uid(a)
    if cycles.drills.row(a):return cycles.drills.uid(a)
    raw=RECORDS[a['row_sha256']]
    require(a['nx_subtype'] and a['unique_tool'] and a['native_sha256']==PARTS[raw[0]] and
        (a['template'],a['subtype'],a['nx_builder'],a['tool'],a['process_type'])==raw[:4]+raw[5:],
        '原表工序或刀具发生变化')
    return PAIRS[a['csv_sha256']][1]+':'+raw[4]

def eligible(r):
    try:
        ref=r.get('source')or{}
        if cycles.drills.group(r):return cycles.drills.eligible(r)
        h=ref['sha256'];blocks=PAIRS[h][2];k=ref['line']
        if h in pilot.TABLES:return pilot.eligible(r)
        if h==cycles.TABLE:return cycles.eligible(r)
        if h==cycles.DEMO:return cycles.demo(r)
        start,keys=blocks[k]
        d=r['dimensions'];rows=r['stages'];thru=r['kind']=='through_bore'
        if not(r['level'] in ('P1','P2') and r['state']=='csv' and r['base_status']=='matched' and
            not r['thread_data'] and d['family']==(11 if thru else 15) and d['segments']==1 and
            not d['shoulder_face_tags'] and not d['cone_face_tags'] and
            len(d['axial_segments'])==1 and d.get('access_axis',[0.,0.,1.])==[0.,0.,1.] and
            len(r['face_tags'])==len(set(r['face_tags']))==(1 if thru else 2) and
            (h!=OVERRIDE or notice() in r['limits']) and len(rows)==len(keys) and
            all(a['line']==start+j and a['csv_sha256']==h and a['row_sha256']==keys[j] and uid(a)
                for j,a in enumerate(rows))):return False
        dia=d['diameter_mm'];depth=d['depth_mm']
        if h in MIXED:
            import WorkbenchCsvMilling as mill
            return mill.eligible(r) and 1<=depth<=50
        lo,hi=(12.01,18.)if k==min(blocks) else (19.9,100.)
        return r['kind']=='blind_bore' and lo<=dia<=hi and 1.<=depth<=5.9
    except (KeyError,TypeError,ValueError,IndexError):return False

def sequence(q):
    found=[r for r in q.get('items',[])if eligible(r) and (selected(q['tool_library'],r['source']['sha256']) or
        (cycles.drills.group(r) and cycles.drills.al.selected(q['tool_library'],r['source']['sha256'])))]
    if found and len(q['items'])==len(found)+1 and len({r['source']['sha256']for r in found})==1 and any(
        r['kind']=='exterior' and r['state']=='reference' and not r['stages'] for r in q['items']):return found
    return []

def check_plate(p,rows):
    q=p['process_lookup'];b=p['workbench_binding']['resources'];a=p['analysis'];cfg=p['config']
    require(rows and len(rows)<=12 and q['tool_library']==b['tool_library'] and
        a['units']=='mm' and cfg['mcs_origin']==cfg['setup_binding']['mcs_origin']==[0.,0.,0.] and
        all(cfg[k]==0. for k in ('stock_top','stock_side','stock_bottom')) and
        {id(r)for r in rows}=={id(r)for r in sequence(q)},'仅使用所选原表的单件净尺寸毛坯')
    if any(cycles.drills.group(r)for r in rows):return cycles.drills.check_plate(p,rows)
    if b['hole']['sha256'] in pilot.TABLES:return pilot.check_plate(p,rows)
    if b['hole']['sha256']==cycles.TABLE:return cycles.check_plate(p,rows)
    if b['hole']['sha256']==cycles.DEMO:cycles.plain(p,rows)
    x,y,z,X,Y,Z=a['bounds'];fs={f['tag']:f for f in a['faces']}
    require(len(fs)==len(a['faces'])==6+sum(len(r['face_tags'])for r in rows),'孔以外存在其他几何')
    used=set();top,=[r['face_tags'][0]for r in q['items']if r['kind']=='exterior']
    through=sum(r['kind']=='through_bore' for r in rows)
    bottom,=[f for f in a['faces']if f['uf_type']==22 and f['normal'][2]<-.99999 and abs(f['bounds'][2]-z)<1.e-6]
    for r in rows:
        d=r['dimensions'];seg,=d['axial_segments'];c=fs[seg['face_tag']]
        require(r['source']['sha256']==b['hole']['sha256'] and r['source']['path']==b['hole']['path'] and
            not used.intersection(r['face_tags']) and c['tag'] in r['face_tags'] and c['uf_type']==16 and
            c['sense']==-1 and abs(abs(c['direction'][2])-1)<1.e-6 and len(set(c['edge_tags']))==2
            and abs(c['uv_bounds'][1]-c['uv_bounds'][0]-2.*math.pi)<1.e-6 and
            len(set(c['edge_tags']).intersection(fs[top]['edge_tags']))==1 and d['seed_face_tags']==[c['tag']],
            '孔轴、整圆柱区域或所选表不符')
        used.update(r['face_tags'])
        u,v=c['point'][:2];rad=c['radius'];end=Z-d['depth_mm']
        require(min(u-x,v-y,X-u,Y-v)>rad and abs(2*rad-d['diameter_mm'])<1.e-6 and
            math.dist([seg['diameter'],seg['depth'],seg['top_z'],seg['bottom_z']],[2*rad,Z-end,Z,end])<1.e-6 and
            math.dist(c['bounds'],[u-rad,v-rad,end,u+rad,v+rad,Z])<1.e-6,'孔径、位置或深度不符')
        if r['kind']=='through_bore':
            require(abs(z-end)<1.e-6 and len(set(c['edge_tags']).intersection(bottom['edge_tags']))==1,'未贯通')
        else:
            base,=[fs[t]for t in r['face_tags']if t!=c['tag']]
            require(z<end<Z and base['uf_type']==22 and base['normal'][2]>.99999 and len(base['edge_tags'])==1 and
                set(base['edge_tags'])<set(c['edge_tags']) and math.dist(base['bounds'],
                    [u-rad,v-rad,end,u+rad,v+rad,end])<1.e-6,'平底孔底面不符')
        m,=[m for m in p['template_matches']if m['feature_id']==r['feature_id']]
        require(m['status']=='matched' and m['source']==b['hole'] and m['block_line']==r['source']['line'] and
            set(m['face_tags'])==set(r['face_tags']) and [(s['line'],s['row_sha256'])for s in m['rows']]==
            [(s['line'],s['row_sha256'])for s in r['stages']],'孔加工命中工序与原表不一致')
    for axis in range(3):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[axis]=sign
            box=list(a['bounds']);box[axis if sign>0 else axis+3]=box[axis+3 if sign>0 else axis]
            face,=[f for k,f in fs.items() if k not in used and f['uf_type']==22 and math.dist(f['normal'],normal)<1.e-6]
            require(math.dist(face['bounds'],box)<1.e-6 and (axis!=2 or sign<0 or face['tag']==top) and
                len(face['edge_tags'])==4+(0 if axis!=2 else len(rows) if sign>0 else through),'外表面不符')
    return True

def independent(p):
    try:
        rows=sequence(p['process_lookup'])
        return bool(rows) and check_plate(p,rows)
    except (KeyError,IndexError,TypeError,ValueError):return False

def inheritance(b,nx,ev):
    from WorkbenchCsvChamfer import feeds
    cam=nx.CAM;cp=b.CuttingParameters
    patterns=cam.CylinderMillingBuilder.CutPatternTypes
    circ=b.CutPattern in (patterns.Circular,patterns.Spiral)
    ev['prior'].update(step_type=str(b.AxialStepover.StepoverType),axial_step=b.AxialStepover.DistanceBuilder.Value,
        blank=str(b.BlankDiameter),pitch=b.AxialDistance.Value,side_stock=cp.PartStock.Value,floor_stock=cp.BottomStock.Value,
        spindle=b.FeedsBuilder.SpindleRpmBuilder.Value)
    if circ and b.AxialStepover.StepoverType==cam.StepoverBuilder.StepoverTypes.Number:
        n=ev['prior']['level_count']=b.AxialStepover.NumberOfStepovers
        ev['inherited']=dict(feeds(b,nx),side_stock=cp.PartStock.Value,floor_stock=cp.BottomStock.Value,level_count=n)
        return effective(ev)
    require((circ and b.AxialStepover.StepoverType==cam.StepoverBuilder.StepoverTypes.Constant) or
        (b.CutPattern in (patterns.Helical,patterns.HelicalAndSpiral) and
         b.DepthPerRevolution==cam.CylinderMillingBuilder.DepthPerRevolutionTypes.Distance),'原表切深定义待核对')
    ev['inherited']=dict(feeds(b,nx),side_stock=cp.PartStock.Value,floor_stock=cp.BottomStock.Value,
        depth_per_cut=b.AxialStepover.DistanceBuilder.Value if circ else b.AxialDistance.Value)
    return effective(ev)

def effective(ev):
    a=ev['source'];f=a['parameter_source'];prior=ev['prior'];v=ev['inherited']
    require(uid(a)==ev['tool'] and a['csv_sha256'] not in MIXED and a['process_type']=='13' and
        f['start_type']=='13' and f['depth_type'] in ('11','14') and float(f['top_offset'])==.5 and
        float(f['bottom_offset'])==0 and float(f['side_stock']) in (0.,-200.)
        and [float(f[k]) for k in ('floor_stock','depth_per_cut','spindle_rpm','cut_feed')]==[-200.,-2.,-1.,-1.],
        '孔铣原参数不符')
    require(v['floor_stock']==prior['floor_stock'] and v['side_stock']==prior['side_stock'] and
        0.<v['spindle_rpm']==prior['spindle'] and 0.<v['cut_feed']==prior['feed'] and
        ((prior['step_type']=='5' and v['level_count']==prior['level_count']==1)
            or (prior['step_type']!='5' and 0.<v['depth_per_cut']==(prior['pitch'] if prior['cut_pattern'] in ('1','2') else prior['axial_step']))) and v['floor_stock']>=0. and v['side_stock']>=0.,'孔铣母版参数错误')
    return dict(f,**{k:x for k,x in v.items()if k!='side_stock' or float(f[k])==-200.})

def step(b,nx,ev):
    from WorkbenchCsvChamfer import feeds
    p=ev['prior'];v=ev['inherited']
    require(feeds(b,nx)==dict(spindle_rpm=v['spindle_rpm'],cut_feed=v['cut_feed']) and
        str(b.BlankDiameter)==p['blank'] and str(b.CutPattern)==p['cut_pattern'] and
        str(b.DepthPerRevolution)==p['axial_mode'] and str(b.AxialStepover.StepoverType)==p['step_type']
        and b.AxialDistance.Value==p['pitch'] and b.AxialStepover.DistanceBuilder.Value==p['axial_step'],
        '孔母版参数被改变')
    ctl={'0':'Spiral','1':'AxialDistance','2':'HelicalAndSpiral','3':'AxialStepover'}[p['cut_pattern']]
    if p['step_type']=='5':
        require(ctl in ('Spiral','AxialStepover') and ev['depth_control']=='LevelCount' and
            b.AxialStepover.NumberOfStepovers==v['level_count']==1,'孔精加工切削层数变化')
        return v['level_count']
    require(ev['depth_control']==ctl,'孔铣模式不符')
    return b.AxialStepover.DistanceBuilder.Value if ctl in ('Spiral','AxialStepover') else b.AxialDistance.Value

def local_depth(r,ev,prior):
    from WorkbenchCsvFrame import require_guard
    i=len(prior)
    require(r['stages'][i]==ev['source'] and
        [e['source']for e in prior]==r['stages'][:i],'孔工序顺序变化')
    depth=ev['effective']['target_depth']
    if i==1:
        rough=prior[0]
        require_guard(rough)
        require(rough['feature']==ev['feature'] and rough['geom_tags']==ev['geom_tags'] and
            rough['segment']==ev['segment'] and rough['clsf_sha256'] and not rough['raw_diagnostics']
            and rough['effective']['target_diameter']>=ev['effective']['target_diameter']
            and ev['prior']['blank']=='2' and ev['prior']['cut_pattern']=='0' and ev['actual']['floor_stock']==0.,
            '清底缺少同一孔的开粗结果')
        ev['entry_from_rough']=dict(operation=rough['name'],hash=rough['clsf_sha256'],
            line=rough['source']['line'],starting_depth=rough['effective']['target_depth'])
        depth-=rough['effective']['target_depth']
        require(abs(depth-rough['actual']['floor_stock'])<1.e-6 and depth>0.,'粗铣底余量不符')
    return depth

def verify_depth(plan,ev):
    row,=[r for r in plan['process_lookup']['items']if r['feature_id']==ev['feature']]
    i=row['stages'].index(ev['source'])
    q=ev['effective'];d=row['dimensions']
    if ev['source']['csv_sha256'] in pilot.TABLES:
        s=d['axial_segments'][0]
        require(ev['segment']['face_tag']==s['face_tag'] and ev['geom_tags']==[s['face_tag']],'原孔表只能加工上段')
        d=dict(depth_mm=s['depth'],diameter_mm=s['diameter'])
    require(abs(q['target_depth']-(d['depth_mm']-ev['actual']['floor_stock']))<1.e-6 and
        abs(q['target_diameter']-(d['diameter_mm']-2*ev['actual']['side_stock']))<1.e-6,'孔加工尺寸改变')
    start=0.
    if i==1:
        start=ev['entry_from_rough']['starting_depth']
        require(ev['entry_from_rough']['line']==row['stages'][0]['line'] and 0.<start<q['target_depth'],'缺少开粗深度')
        require(math.dist(ev['floor_origin'],[ev['segment']['center'][0],ev['segment']['center'][1],
            ev['segment']['center'][2]-start])<1.e-6,'清底局部原点变化')
    require(abs(ev['hole']['depth']+start-q['target_depth'])<1.e-6 and
        abs(ev['hole']['diameter']-q['target_diameter'])<1.e-6,'孔加工区域不一致')

def verify_preceding(ev,entries,order):
    from WorkbenchCsvFrame import require_guard
    link=ev.get('entry_from_rough')
    is_floor=ev['source']['subtype'] in ('孔底','孔底E6')
    require(bool(link)==is_floor,'孔加工阶段记录不符')
    if not link:return
    prev=entries[link['operation']]
    require_guard(prev)
    require(ev['floor_origin'][:2]==ev['segment']['center'][:2] and
        abs(ev['floor_origin'][2]-min(prev['levels_mm']))<.0003 and order.index(prev['name'])+1==order.index(ev['name']) and link['hash']==prev['clsf_sha256'] and
        link['line']==prev['source']['line']==ev['source']['line']-1 and prev['retained'] and
        ev['segment']==prev['segment'] and prev['feature']==ev['feature'] and
        prev['source']['csv_sha256']==ev['source']['csv_sha256'] and uid(prev['source'])==prev['tool'] and
        link['starting_depth']==prev['effective']['target_depth'] and
        prev['effective']['target_diameter']>=ev['effective']['target_diameter'] and
        abs(ev['hole']['depth']-prev['actual']['floor_stock'])<1.e-6 and
        abs(ev['effective']['target_depth']-link['starting_depth']-ev['hole']['depth'])<1.e-6 and
        abs(ev['segment']['center'][2]-link['starting_depth']-min(prev['levels_mm']))<.0003,
        '清底未衔接前序实际开粗深度')
