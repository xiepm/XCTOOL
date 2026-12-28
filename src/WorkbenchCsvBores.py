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
    if any(cycles.drills.group(r)for r in rows):
        cycles.drills.check_plate(p,rows)
        for row in rows:
            if row['kind']=='countersunk_through_bore' and cycles.drills.ream.sequence(
                    row['source']['sha256'],row['source']['line']):
                bottom,top=a['bounds'][2::3]
                _ream_depths(dict(depth=top-bottom,diameter=row['dimensions']['diameter_mm']),row)
        return True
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
    fields=dict(f,**{k:x for k,x in v.items()if k!='side_stock' or float(f[k])==-200.})
    if 'derived_from' in ev:
        from WorkbenchBoreFinish import override
        return override(ev,fields)
    return fields

def _active_control(prior):
    mode={'0':'Spiral','1':'AxialDistance','2':'HelicalAndSpiral','3':'AxialStepover'}.get(prior['cut_pattern'])
    require(mode and (prior['step_type']!='5' or mode in ('Spiral','AxialStepover')),'孔铣分层方式错误')
    return 'LevelCount' if prior['step_type']=='5' else mode


def step(b,nx,ev):
    from WorkbenchCsvChamfer import feeds
    p=ev['prior'];v=ev['inherited']
    require(feeds(b,nx)==dict(spindle_rpm=v['spindle_rpm'],cut_feed=v['cut_feed']) and
        str(b.BlankDiameter)==p['blank'] and str(b.CutPattern)==p['cut_pattern'] and
        str(b.DepthPerRevolution)==p['axial_mode'] and str(b.AxialStepover.StepoverType)==p['step_type']
        and b.AxialDistance.Value==p['pitch'] and b.AxialStepover.DistanceBuilder.Value==p['axial_step'],
        '孔母版参数被改变')
    ctl=_active_control(p)
    require(ev['depth_control']==ctl,'孔铣模式不符')
    if ctl=='LevelCount':
        require(b.AxialStepover.NumberOfStepovers==v['level_count']==1,'孔精加工切削层数变化')
        return v['level_count']
    return b.AxialStepover.DistanceBuilder.Value if ctl in ('Spiral','AxialStepover') else b.AxialDistance.Value

def _cut_geometry(row,ev):
    """The native machining feature may contain a floor or shoulder too.
    Only the selected cylinder is a cutting area for this original row.
    """
    d=row['dimensions']
    require(d.get('axial_segments') and row.get('face_tags') and ev.get('segment',{}).get('face_tag'),
        '孔铣需原表对应的轴向孔段和目标面')
    s=d['axial_segments'][0]
    upper=ev['source']['csv_sha256'] in pilot.TABLES
    seg=ev['segment'];tags=ev['hole']['tags'];tag=s['face_tag']
    require(row['feature_id']==ev['feature'] and seg['face_tag']==tag and ev['geom_tags']==[tag]
        and seg['axis']==[0.,0.,1.] and tag in tags and len(tags)==len(set(tags))
        and set(tags)<=set(row['face_tags']) and len(seg['center'])==3
        and all(math.isfinite(v) for v in seg['center'])
        and pilot.same([seg['center'][2],seg['diameter'],seg['depth']],[s['top_z'],s['diameter'],s['depth']])
        and pilot.close(s['top_z']-s['depth'],s['bottom_z']),'孔铣圆柱、入口或孔段不符')
    if upper:
        low=d['axial_segments'][1]
        require(row['kind']=='stepped_through_bore' and pilot.dimensions(d,row['source']['line'])
            and ev['source']['parameter_source']['hole_segment']=='1'
            and pilot.close(s['bottom_z'],low['top_z']) and s['diameter']>low['diameter']>0.,
            '原孔表只能加工台肩以上的上段')
    else:
        require(len(d['axial_segments'])==1 and pilot.close(s['depth'],d['depth_mm'])
            and pilot.close(s['diameter'],d['diameter_mm']),'孔铣尺寸与独立柱段不一致')


def _cut_settings(ev,*,completed):
    fields=effective(ev)
    actual=ev['actual']
    require(all(pilot.close(actual[k],float(fields[k])) for k in
                ('spindle_rpm','cut_feed','side_stock','floor_stock','top_offset','bottom_offset'))
        and actual['floor_stock']>=0. and actual['side_stock']>=0.,'孔加工继承值或余量改变')
    # Milling.make calls local_depth before replacing the provisional axial
    # distance with the active drive. Only the completed readback has this field.
    if not completed:return
    ctl=_active_control(ev['prior'])
    key='level_count' if ctl=='LevelCount' else 'depth_per_cut'
    require(ev['depth_control']==ctl and set(actual).intersection(('depth_per_cut','level_count'))=={key}
        and set(ev['inherited']).intersection(('depth_per_cut','level_count'))=={key}
        and type(actual[key]) in (int,float) and pilot.close(actual[key],fields[key])
        and (key!='level_count' or all(type(q[key]) is int and q[key]==1
                                       for q in (actual,ev['prior'],ev['inherited']))),
        '孔铣回读与原生切深驱动不符')


def _cut_area(row,ev,*,completed):
    _cut_geometry(row,ev)
    _cut_settings(ev,completed=completed)
    s=row['dimensions']['axial_segments'][0]
    actual=ev['actual']
    require(0.<ev['effective']['target_depth']<=s['depth']
        and 0.<ev['effective']['target_diameter']<=s['diameter']
        and pilot.close(ev['effective']['target_depth'],s['depth']-actual['floor_stock'])
        and pilot.close(ev['effective']['target_diameter'],s['diameter']-2.*actual['side_stock']),
        '孔加工继承值、余量或尺寸改变')


def _same_cut(ev,previous):
    return (previous['feature']==ev['feature'] and previous['segment']==ev['segment']
        and previous['geom_tags']==ev['geom_tags'] and previous['source']['csv_sha256']==ev['source']['csv_sha256']
        and len(previous['hole']['tags'])==len(set(previous['hole']['tags']))
        and set(previous['hole']['tags'])==set(ev['hole']['tags']))


def _cut_levels(ev):
    levels=ev.get('levels_mm')
    require(levels and all(math.isfinite(v) for v in levels)
        and abs(min(levels)-ev['segment']['center'][2]+ev['effective']['target_depth'])<.0003,
        '孔铣未到终层或越过目标底面')


def _original_cut(ev):
    return not any(k in q for q in (ev,ev['source']) for k in ('derived_from','parent_clsf_sha256'))


def _cut_record(ev):
    from WorkbenchCsvFrame import require_guard
    require_guard(ev)
    require(ev['clsf_sha256'] and not ev['raw_diagnostics'] and not ev.get('error')
        and not ev.get('rolled_back') and _original_cut(ev) and uid(ev['source'])==ev['tool']
        and ('source' not in ev['full'] or ev['full']['source']==ev['name']),
        '孔铣前序无独立有效刀位或原表刀具')
    _cut_settings(ev,completed=True)
    _cut_levels(ev)


def local_depth(r,ev,prior):
    i=len(prior)
    require(_original_cut(ev) and i<len(r['stages']) and r['stages'][i]==ev['source'] and
        [e['source']for e in prior]==r['stages'][:i],'孔工序顺序变化')
    _cut_area(r,ev,completed=False)
    for prev in prior:
        # Retention is assigned to the whole chain after its last operation.
        _cut_record(prev)
        require(_same_cut(ev,prev),'原孔铣前序属于其他孔或孔段')
    if i==2:
        _floor_link(prior[1],prior[0])
    depth=ev['effective']['target_depth']
    if i==1:
        rough=prior[0]
        require(rough['effective']['target_diameter']>=ev['effective']['target_diameter']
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
    child='derived_from' in ev
    require(not any(k in ev['source'] for k in ('derived_from','parent_clsf_sha256'))
        and child==('parent_clsf_sha256' in ev)
        and (not child or (i==len(row['stages'])-1 and ev.get('parent_clsf_sha256')
            and ('face_tags' not in ev or ev['face_tags']==ev['geom_tags'])))
        and ('entry_from_rough' in ev)==('floor_origin' in ev)==(i==1),
        '原孔铣、清底和派生精修身份冲突')
    _cut_area(row,ev,completed=True)
    q=ev['effective']
    require(plan.get('analysis',{}).get('faces'),'缺少原工件分析面，无法核对孔铣深度')
    face,=[f for f in plan['analysis']['faces'] if f['tag']==ev['segment']['face_tag']]
    require(face['uf_type']==16 and pilot.same(face['point'][:2],ev['segment']['center'][:2])
        and pilot.close(2.*face['radius'],ev['segment']['diameter'])
        and pilot.same(face['bounds'][2::3],[ev['segment']['center'][2]-ev['segment']['depth'],
                                             ev['segment']['center'][2]]),'孔铣偏离原柱面或台肩')
    if 'levels_mm' in ev or ev.get('retained'):_cut_levels(ev)
    if ev['source']['csv_sha256'] not in pilot.TABLES:
        d=row['dimensions']
        require(pilot.close(q['target_depth'],d['depth_mm']-ev['actual']['floor_stock'])
            and pilot.close(q['target_diameter'],d['diameter_mm']-2.*ev['actual']['side_stock']),
            '原孔加工尺寸改变')
    start=0.
    if i==1:
        start=ev['entry_from_rough']['starting_depth']
        require(ev['entry_from_rough']['line']==row['stages'][0]['line'] and 0.<start<q['target_depth'],'缺少开粗深度')
        require(math.dist(ev['floor_origin'],[ev['segment']['center'][0],ev['segment']['center'][1],
            ev['segment']['center'][2]-start])<1.e-6,'清底局部原点变化')
    require(abs(ev['hole']['depth']+start-q['target_depth'])<1.e-6 and
        abs(ev['hole']['diameter']-q['target_diameter'])<1.e-6,'孔加工区域不一致')

def verify_preceding(ev,entries,order):
    """The catalog must be complete even if motion replay only saw a prefix."""
    src=ev['source'];line=src['line']
    require(src.get('csv_sha256') in PAIRS and src.get('row_sha256') and type(line) is int,
        '缺少可核对的原孔表、工序行或原行摘要')
    start,keys=next(((n,k) for n,k in PAIRS[src['csv_sha256']][2].values()
                     if n<=line<n+len(k)),(None,None))
    require(start is not None and len(order)==len(set(order)) and ev['name'] in order
        and entries.get(ev['name'])==ev,'原孔铣工序重复、丢失或来源不明')
    family=[e for e in entries.values() if e.get('feature')==ev['feature']]
    require(len(family)==len(keys) and all(e.get('retained') is True and _original_cut(e)
        and not e.get('rolled_back') and not e.get('error') and _same_cut(ev,e) for e in family)
        and {(e['source']['line'],e['source']['row_sha256']) for e in family}==set(enumerate(keys,start)),
        '本孔粗、底、侧原行或末刀未整组留存')
    family.sort(key=lambda e:e['source']['line'])
    end=order.index(ev['name']);count=line-start+1
    require(end+1>=count,'孔铣前序不完整')
    first=end+1-count
    # Motion verification passes an order prefix. If a later operation is
    # already present it cannot split the current feature or replace its wall.
    names=[e['name'] for e in family]
    require(list(order[first:first+len(names)])==names[:len(order)-first]
        and all(entries.get(e['name'])==e for e in family),'同孔原行目录、后序或顺序不符')
    for other in entries.values():
        if 'inherited' not in other or other.get('feature')==ev['feature']:continue
        require(set(other['hole']['tags']).isdisjoint(ev['hole']['tags'])
            and set(other['geom_tags']).isdisjoint(ev['geom_tags'])
            and other['segment']['face_tag']!=ev['segment']['face_tag']
            and other['clsf_sha256']!=ev['clsf_sha256']
            and all(other['full'][k]==ev['full'][k] for k in ('part_tags','guard_tags')),
            '同装夹其他孔借用本孔面、刀位或改变工件、夹具')
    group=[]
    for i,name in enumerate(order[end+1-count:end+1]):
        prev=entries.get(name)
        require(prev and prev['name']==name and prev.get('retained') is True and _same_cut(ev,prev)
            and prev['source']['line']==start+i and prev['source']['row_sha256']==keys[i]
            and bool(prev.get('entry_from_rough'))==(i==1),'孔铣前序未留存、错序或跨孔')
        _cut_record(prev)
        require(all(prev['full'][k]==ev['full'][k] for k in ('part_tags','guard_tags')),
            '孔铣工件或夹具发生变化')
        group.append(prev)
    if count>=2:_floor_link(group[1],group[0])


def _floor_link(ev,prev):
    link=ev.get('entry_from_rough')
    require(link and all(prev['full'][k]==ev['full'][k] for k in ('part_tags','guard_tags'))
        and link['operation']==prev['name'] and ev['floor_origin'][:2]==ev['segment']['center'][:2] and
        abs(ev['floor_origin'][2]-min(prev['levels_mm']))<.0003 and link['hash']==prev['clsf_sha256'] and
        link['line']==prev['source']['line']==ev['source']['line']-1 and
        link['starting_depth']==prev['effective']['target_depth'] and
        prev['effective']['target_diameter']>=ev['effective']['target_diameter'] and
        abs(ev['hole']['depth']-prev['actual']['floor_stock'])<1.e-6 and
        abs(ev['effective']['target_depth']-link['starting_depth']-ev['hole']['depth'])<1.e-6 and
        abs(ev['segment']['center'][2]-link['starting_depth']-min(prev['levels_mm']))<.0003,
        '清底未衔接前序实际开粗深度')


def _ream_depths(origin,row):
    """Keep the finished bore diameter separate from the G83 cutter."""
    drills=cycles.drills
    drill,=[a for a in row['stages'] if a['process_type']=='12']
    ream,=[a for a in row['stages'] if a['process_type']=='14']
    d,fl=drills.ream.DIM[drills.common(drill),drill['tool']]
    finish,reach=drills.ream.DIM[drills.common(ream),ream['tool']]
    tip=d*.5/math.tan(drills.half_angle(drill))
    through=origin['depth']
    pilot_depth=through+float(drill['parameter_source']['bottom_offset'])+tip
    finish_depth=through+float(ream['parameter_source']['bottom_offset'])
    require(0.<d<finish and pilot.close(finish,origin['diameter']) and 0.<through
        and through+tip<=pilot_depth<=fl and through<=finish_depth<=reach
        and pilot.close(cycles.target(origin,drill)['depth'],pilot_depth)
        and pilot.close(cycles.target(origin,ream)['depth'],finish_depth),
        '预钻刀径、含钻尖总深或原表铰孔深度不符')
    return d,pilot_depth,finish,finish_depth


def _retained_groups(rows,state):
    """Verify occurrences in program order, even when two bores reuse a block."""
    group=state['csv_frame'];steps=group['steps']
    order=state['original_operations']
    require(not state.get('rows') and not group.get('failures') and not state.get('auxiliary')
        and group['planned']==len(steps)==sum(len(r['stages']) for r in rows)
        and [e['name'] for e in steps]==order==state['operations'] and len(set(order))==len(order),
        '独立孔板原工序丢失、重复、错序或混入派生刀')
    groups=[];offset=0
    for r in rows:
        end=offset+len(r['stages'])
        cuts=steps[offset:end]
        for a,e in zip(r['stages'],cuts):
            require(e['feature']==r['feature_id'] and e['source']==a and e.get('retained') is True
                and not e.get('rolled_back') and not e.get('error') and 'derived_from' not in e
                and 'derived_from' not in a and e['tool']==uid(a) and e['builder']==a['nx_builder'],
                '%s 原行 %s 缺失、跨孔或未留存'%(r['feature_id'],a['line']))
        groups.append((r,cuts))
        offset=end
    return groups


def _recorded_origin(plan,row):
    """Reconstruct the full through depth from the mouth, not the cylindrical length."""
    item,=[m for m in plan['template_matches'] if m['feature_id']==row['feature_id']]
    ref=plan['workbench_binding']['resources']['hole']
    candidate=cycles.drills.candidate(plan,item,ref)
    d=row['dimensions']
    require(row['kind']=='countersunk_through_bore' and cycles.dimensions(d,group=True)
        and item['descriptor']==d and item['face_tags']==row['face_tags']
        and row['source']==dict(ref,line=candidate['source']['line']),'孔径、原表块或柱面来源不一致')
    s,=d['axial_segments']
    mouth=plan['original_hole_matches'][row['feature_id']]['feature']['source']['conical_entry']
    width=cycles.drills.prep.width(plan,item)
    center=mouth['large_center']
    bottom,top=plan['analysis']['bounds'][2::3]
    require([mouth['face_tag']]==d['cone_face_tags'] and pilot.same(mouth['small_center'],center[:2]+[s['top_z']])
        and pilot.same([mouth['depth'],mouth['small_diameter'],mouth['large_diameter']],
                       [width,s['diameter'],s['diameter']+2.*width])
        and pilot.same([center[2],s['top_z'],s['bottom_z']],[top,top-width,bottom]),
        '通孔孔口、倒角或柱段底深不符')
    native,=[o['parameters'] for g in item['nx_features'] if set(g['face_tags'])==set(row['face_tags'])
             for o in g['observations'] if o['mode']=='Parametric' and o['type']=='STEP1HOLE']
    vals=native['values']
    require(not native['errors'] and pilot.same([vals['DEPTH'],vals['DIAMETER_1']],[top-bottom,s['diameter']])
        and pilot.same([vals[k+'_POSITION'] for k in 'XYZ'],center)
        and pilot.same([vals[k+'_ORIENTATION_D'] for k in 'XYZ'],[0.,0.,-1.]),
        '原生孔口中心、入口方向、孔径或总深未核实')
    return dict(face_tag=s['face_tag'],rim=mouth['face_tag'],center=center,axis=[0.,0.,1.],
                depth=top-bottom,diameter=s['diameter']),mouth


def _cycle_record(ev,tool,origin,mouth):
    a=ev['source'];f=a['parameter_source'];kind=a['process_type']
    target=cycles.target(origin,a)
    planar=cycles.drills.ream.planar(a)
    actual=ev['actual']
    require(ev['cycle_origin']==origin and ev.get('segment')==target
        and ev['geom_tags']==[mouth['small_edge_tag' if planar else 'large_edge_tag']]
        and actual['toggle']==1 and pilot.same([actual['spindle_rpm'],actual['feed']],
                                               [float(f['spindle_rpm']),float(f['cut_feed'])]),
        ev['name']+' 原孔口、刀轴、目标深度或进给不符')
    if planar:
        require(kind=='18' and ev['nominal_rim']==dict(center=origin['center'],radius_mm=origin['diameter']*.5)
            and pilot.same([actual['floor'],actual['side_stock'],actual['floor_stock']],
                [origin['center'][2]-float(f['bottom_offset']),float(f['side_stock']),float(f['floor_stock'])]),
            '原表平面倒角孔口或底面不符')
        return
    deep=kind in ('12','14')
    p=tool['parameters']
    motion=ev['full']['cycle']
    require(kind in ('11','12','14','17') and actual['cycle']==cycles.applied_cycle(a)
        and ev['prior']['cycle']==cycles.template_cycle(a) and actual['depth_type']==int(not deep)
        and pilot.close(actual['depth'],0. if deep else target['depth'])
        and pilot.close(actual['cut_feed'],actual['feed']) and 0.<target['depth']<=p['TlFluteLnBuilder']
        and motion and math.dist(motion['entry'],origin['center'])<=.0002
        and pilot.same(motion['axis'],origin['axis']) and abs(motion['feedto']+target['depth'])<.00015
        and pilot.close(motion['rate'],actual['feed'])
        and ev['solid_tool']['loaded'] is True and ev['solid_tool']['clsf_sha256']==ev['clsf_sha256'],
        ev['name']+' 原生循环、深度模式或实体刀具不符')
    if cycles.template_cycle(a)==5:
        require(ev.get('rear_cycle_adjustment')==cycles.adapt_cycle(a),'反面原表循环调整记录不符')
    else:
        require('rear_cycle_adjustment' not in ev,'非反面循环不得继承反面调整')
    if deep:
        d,fl=cycles.drills.ream.DIM[cycles.drills.common(a),a['tool']]
        require(pilot.same([p['TlDiameterBuilder'],p['TlFluteLnBuilder']],[d,fl]),'预钻或铰刀实测尺寸与原刀库不符')
        if kind=='12':
            require(pilot.close(p['TlPointAngBuilder'],2.*math.degrees(cycles.drills.half_angle(a)))
                and pilot.close(actual['peck'],float(f['depth_per_cut'])) and actual['peck_mode']==1,
                '原表钻尖角或分步深度不符')
        else:
            require(tool.get('reamer') and actual['peck_mode']==ev['prior']['peck_mode']
                and actual['peck']==ev['prior']['peck'],'铰刀型式或继承值不符')


def verify_hole_chain(plan,state):
    """Read-only verification of retained rows. No NX call or dimensional release.

    The caller still verifies physical CSV rows, individual CLSF files and
    native stock measurements. Hidden front Tooling Boxes need NX on reopen.
    """
    import WorkbenchCsvFrame as frame,WorkbenchMatch as match
    q=plan['process_lookup'];bound=plan['workbench_binding']['resources']
    rows=sequence(q)
    require(rows and len(rows)<=12 and plan['analysis']['units']=='mm'
        and plan['config']['mcs_origin']==plan['config']['setup_binding']['mcs_origin']==[0.,0.,0.]
        and all(plan['config'][k]==0. for k in ('stock_top','stock_side','stock_bottom'))
        and cycles.net_block(plan) and all(r['kind'] in ('countersunk_through_bore','stepped_through_bore')
        for r in rows) and plan['config']['automatic_sources']==bound and q['tool_library']==bound['tool_library']
        and len({r['feature_id'] for r in rows})==len(rows),'要求独立孔板原表链与原刀库')
    match._plate_binding(plan,rows)
    ordered=frame.ordered(plan)
    require(len(ordered)==len(rows) and all(r in rows for r in ordered),'独立孔板排序后工序不全')
    groups=_retained_groups(ordered,state)
    guard=state['csv_frame']['steps'][0]['full']['guard_tags']
    entries={e['name']:e for e in state['csv_frame']['steps']}
    for row,cuts in groups:
        h=row['source']['sha256']
        for e in cuts:
            frame.require_guard(e)
            require(e['full']['part_tags']==[plan['analysis']['body_tag']] and e['full']['guard_tags']==guard
                and not e['raw_diagnostics'] and e['length']>0.,'同一装夹的工件、夹具或独立回放发生变化')
        if row['kind']=='stepped_through_bore':
            require(h in pilot.TABLES and len(groups)==1,'预钻两段孔仅支持独立单孔板')
            check_plate(plan,rows)
            for e in cuts:
                verify_depth(plan,e)
                verify_preceding(e,entries,state['operations'])
            continue
        origin,mouth=_recorded_origin(plan,row)
        if h in pilot.REAR:
            require(len(cuts)==1 and cuts[0]['source']['process_type'] in ('17','18'),'反面原表仅核孔口')
            cycles.drills.check_pilot(plan,origin)
        else:
            require(cycles.drills.ream.sequence(h,row['source']['line']) and len(cuts)==4,
                    '仅支持已确认的独立四道铰孔链')
            _ream_depths(origin,row)
        for e in cuts:
            tool,=[t for t in state['tools'] if t['source_id']==e['tool']]
            _cycle_record(e,tool,origin,mouth)
    return groups
