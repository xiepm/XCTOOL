"""Exercise native-tree rendering without loading NX or mutating plan evidence."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

import WorkbenchLabels as labels
import WorkbenchStations as stations
import xc_part_autocam_ui as ui
from WorkbenchStationsTests import Tree, Node


def chain_plan(count=1):
    operations=[]
    prepared=[]
    for n in range(count):
        digest=('%08x'%(n+16))*8
        feature='H_%03d'%(n+1)
        group=dict(ready=True,feature_id=feature,binding_sha256=digest,specs=[])
        prepared.append(group)
        for index,(code,source) in enumerate(zip(('11','12','17'),('点孔','深钻孔','孔口倒角'))):
            key='XC_ENTRY_abcd0123_%s_%d'%(feature,866+index)
            kind='DRILLING' if index==1 else 'SPOT_DRILLING'
            group['specs'].append(dict(name=key))
            template=dict(type='hole_making',subtype=kind,source_template='ms_cam_hole9',
                          source_subtype=source,manifest=dict(source_hole=dict(sha256='e'*64),modern=dict(sha256='f'*64)))
            operations.append(dict(name=key.upper(),kind='hole_entry_sequence',entry_index=index,
                                   hole_sequence_id=digest,source_fields=dict(raw_fields=dict(process_type=code)),
                                   template=template['type'],subtype=kind,entry_template=template))
    return dict(operations=operations,hole_sequences=prepared,status='planned')


def populate(receipt, translate=True, part=None, automatic=True):
    before=deepcopy(receipt)
    rows=[]
    dialog=object.__new__(ui.PlanDialog)
    dialog.nodes={}
    dialog.blocks={'labelInfo':NS(),'label3':NS()}
    dialog.c=NS(part=part,automatic=automatic,executed=False,automatic_rough_family='mixed',
                automatic_hole_method='mixed',hole_strategy_profile='ms_hole_full_chain_v1')
    if translate:dialog.display_names=labels
    dialog.row=lambda key,title,detail:rows.append((key,title,detail))
    ui.PlanDialog._populate(dialog,receipt)
    assert receipt==before
    return [(title,detail) for key,title,detail in rows if key=='treeOper']


@pytest.mark.parametrize('taken,suffix', [
    ([], ''),
    (['OP10_SETUP（工件装夹）'], '_02'),
    ([' op10_setup（工件装夹） ', 'OP10_SETUP_02（工件装夹）'], '_03'),
])
def test_manual_setup_preview_matches_legacy_publication(taken,suffix):
    tree=Tree()
    user=Node(tree,'USER',tree.root)
    tree.setup.CAMGroupCollection=[tree.root,user]+[Node(tree,label,user) for label in taken]
    tree.setup.CAMOperationCollection=[]
    before=tree.state()
    op=dict(name='FACE_PASS',kind='face',template='mill_planar',subtype='FACE_MILLING')
    plan=dict(status='planned',operations=[op])
    rows=populate(plan,part=tree.part,automatic=False)
    title,detail=next((s,d) for s,d in rows if s.startswith('OP'))
    assert title=='OP10_SETUP'+suffix+'（工件装夹）'
    assert '未记录支承' in detail and '+Z' not in detail
    assert tree.state()==before
    protected={g.Tag for g in tree.setup.CAMGroupCollection}
    program=Node(tree,'XC_LEGACY_PROGRAM',tree.root)
    tree.setup.CAMGroupCollection.append(program)
    result=stations.publish(tree.part,tree.nx,tree.uf,[Node(tree,op['name'],program)],protected)
    assert result['stations'][0]['support'] is None
    assert title==program.Name==result['stations'][0]['label']
    assert [g.Name for g in user.GetMembers()]==taken


def test_legacy_and_chain_previews_both_reserve_operation_names():
    setup=NS(CAMGroupCollection=[],CAMOperationCollection=[NS(Name='OP10_SETUP（工件装夹）')])
    part=NS(CAMSetup=setup)
    rows=populate(chain_plan(2),part=part)
    assert [m for m,d in rows if m.startswith('OP')]==['OP10_SETUP_02（工件装夹）']
    assert stations.legacy_preview(part)=='OP10_SETUP_02（工件装夹）'
    assert stations.legacy_preview(NS(CAMSetup=None))==stations.legacy_preview(NS(CAMSetup=NS(Tag=0)))


def test_new_part_requires_null_setup_on_same_work_part(monkeypatch):
    import sys
    class NxError(Exception):pass
    class Fresh:
        Tag=31
        @property
        def CAMSetup(self):raise NxError('CAMSetup failure')
    part=Fresh()
    parts=NS(Work=part)
    state=NS(setup=0)
    uf=NS(UFSession=NS(GetUFSession=lambda:NS(Setup=NS(AskSetup=lambda:state.setup))))
    nx=NS(UF=uf,NXException=NxError,Session=NS(GetSession=lambda:NS(Parts=parts)))
    monkeypatch.setitem(sys.modules,'NXOpen',nx)
    monkeypatch.setitem(sys.modules,'NXOpen.UF',uf)
    assert stations.legacy_preview(part,chains=True)=='OP10_SETUP（工件装夹）'
    state.setup=481
    with pytest.raises(NxError):stations.legacy_preview(part)
    state.setup=0
    for parts.Work in (None,NS(Tag=94)):
        with pytest.raises(NxError):stations.legacy_preview(part)


def test_unreadable_group_tree_is_not_presented_as_an_unused_name():
    class Broken:
        @property
        def CAMSetup(self):
            raise RuntimeError('NX setup unavailable')
    rows=populate(chain_plan(),part=Broken())
    assert not any(s.startswith('OP') for s,_ in rows)
    assert any(s=='装夹名称待核' and 'NX setup unavailable' in d for s,d in rows)
    saved=populate(named(),part=Broken())
    assert [s for s,_ in saved if s.startswith('OP')]==['OP10_SETUP_02（工件装夹）']
    assert not any(s=='装夹名称待核' for s,_ in saved)


def named():
    receipt=chain_plan(2)
    rows=receipt['operations']
    ordinary=dict(name='FACE_PASS',kind='face',template='mill_planar',subtype='FACE_MILLING')
    rows.insert(3,ordinary)
    keys=[op['name'] for op in rows]
    display={'FACE_PASS':'FACE（面铣）'}
    children=[]
    for i,offset in enumerate((0,4),1):
        members=keys[offset:offset+3]
        for key,title in zip(members,('SPOTDRILL_%02d（定心）','DRILL_%02d（钻孔）','RIMCHAMFER_%02d（孔倒角）')):
            display[key]=title%i
        children.append(dict(id='XC_CHAIN_'+rows[offset]['hole_sequence_id'][:16].upper(),
                             label='CHAIN_%02d_02（孔工艺链）'%i,operations=members))
    group=dict(label='OP10_SETUP_02（工件装夹）',id='DEMO_PROGRAM',support=None,
               ordinal=1,operations=keys,chains=children)
    receipt.update(status='generated',xc_display=dict(labels=display,program=None,operations=keys,stations=[group]))
    return receipt


def test_source_chamfer_shares_spot_builder_but_not_spot_role():
    rows=populate(chain_plan())
    visible=[(title,detail) for title,detail in rows if 'XC_ENTRY_' in detail]
    assert [t for t,_ in visible]==['SPOTDRILL（定心）','DRILL（钻孔）','RIMCHAMFER（孔倒角）']
    last=visible[-1][1]
    assert 'SPOT_DRILLING' in last and '定心' not in last and '孔口倒角' in last
    assert 'MosmHole9（模圣孔加工9）' in last and '#EEEEEEEE' in last
    assert 'HoleMaking（孔加工）' in last and '#FFFFFFFF' in last
    assert last.endswith('XC_ENTRY_ABCD0123_H_001_868')
    assert sum('孔工艺链' in t and '预览' in d for t,d in rows)==1
    assert not any(detail.startswith('已生成') for _,detail in rows)


def test_completed_rows_use_received_group_and_parent_names_in_program_order():
    receipt=named()
    rows=populate(receipt)
    shown=receipt['xc_display']
    station,=shown['stations']
    first,second=station['chains']
    captions=[title for title,_ in rows]
    assert [s for s in captions if s.startswith('OP')]==[station['label']]
    children=[(s,d) for s,d in rows if s.startswith('CHAIN_')]
    assert [s for s,_ in children]==[first['label'],second['label']]
    for (_,detail),chain in zip(children,station['chains']):
        assert station['label'] in detail and chain['id'] in detail
    expected=[station['label'],first['label'],*[shown['labels'][k] for k in first['operations']],
              shown['labels']['FACE_PASS'],second['label'],*[shown['labels'][k] for k in second['operations']]]
    assert [s for s in captions if s in expected]==expected


@pytest.mark.parametrize('scope',['plan','generated'])
def test_mismatched_order_does_not_assign_a_chain(scope):
    receipt=chain_plan() if scope=='plan' else named()
    receipt['operations'].reverse()
    rows=populate(receipt)
    assert any(title=='孔工艺链归属待核' for title,_ in rows)
    assert not any(s.startswith(('CHAIN_','HoleChain（')) for s,_ in rows)
    if scope=='generated':
        assert not any(t.startswith('OP') for t,_ in rows)


def test_legacy_receipts_and_untranslated_batch_do_not_get_provisional_children():
    receipt=named()
    receipt['xc_display']['stations'][0].pop('chains')
    rows=populate(receipt)
    assert not any('孔工艺链' in title for title,_ in rows)
    assert any(t=='RIMCHAMFER_01（孔倒角）' for t,d in rows)
    raw=populate(chain_plan(),translate=False)
    assert any(t.endswith('_868') and 'SPOT_DRILLING' in d for t,d in raw)
    assert not any('孔工艺链' in title for title,_ in raw)


def test_absent_source_process_does_not_guess_spot_or_chamfer():
    receipt=chain_plan()
    receipt['operations'][-1].pop('source_fields')
    rows=populate(receipt)
    assert [t for t,d in rows if d.endswith('_868')]==['HOLECHAIN（孔工艺链）']


def test_a_stale_digest_is_not_an_independent_setup():
    receipt=named()
    receipt['operations'][1]['hole_sequence_id']='9'*64
    rows=populate(receipt)
    assert any(t=='孔工艺链归属待核' for t,d in rows)
    assert not any(t.startswith(('OP','CHAIN_')) for t,d in rows)


def test_original_selection_values_survive_translated_source_caption():
    choice=dict(domains=['hole'],selections=dict(tool_library='模圣零件自动编程示范刀库',hole='模圣零件-孔加工示范配置'))
    original=deepcopy(choice)
    controls={}
    dialog=object.__new__(ui.SelectDialog)
    dialog.c=NS(automatic=True,executed=False,process_selection=choice,hole_strategy_profile='ms_hole_full_chain_v1')
    dialog.display_names=labels
    dialog.blocks={'buttonProcessSelection':NS()}
    dialog.show=lambda key,text,*a:controls.setdefault(key,text)
    dialog.process_controls()
    assert labels.template(choice['selections']['hole']) in controls['labelProcessSelection']
    assert labels.template(choice['selections']['tool_library']) in controls['labelProcessSelection']
    assert choice==original


def test_repeated_drills_and_role_specific_milling_share_published_titles():
    operations=[dict(name='XC_01',template='ms_cam_hole',subtype='DRILLING'),
                dict(name='XC_02',template='ms_cam_hole',subtype='DRILLING'),
                dict(name='CUSTOM_1',template='mill_planar',kind='profile_finish',subtype='PLANAR_MILL')]
    existing=NS(Name=' drill_01（钻孔） ')
    part=NS(CAMSetup=NS(CAMGroupCollection=[],CAMOperationCollection=[existing]))
    rows=populate(dict(operations=operations),part=part,automatic=False)
    assert [title for title,desc in rows if desc.endswith(('XC_01','XC_02','CUSTOM_1'))]==[
        'DRILL_02（钻孔）','DRILL_03（钻孔）','FINISHOD（外形精修）']
    assert existing.Name==' drill_01（钻孔） '


def test_previewed_chain_names_reserve_existing_nested_objects_without_reordering():
    setup=NS(CAMGroupCollection=[NS(Name='CHAIN_01（孔工艺链）')],
             CAMOperationCollection=[NS(Name='CHAIN_01_02（孔工艺链）'),NS(Name='DRILL_01（钻孔）')])
    rows=populate(chain_plan(2),part=NS(CAMSetup=setup))
    assert [s for s,_ in rows if s.startswith('CHAIN_')]==['CHAIN_01_03（孔工艺链）','CHAIN_02（孔工艺链）']
    assert [s for s,_ in rows if s.startswith('DRILL_')]==['DRILL_02（钻孔）','DRILL_03（钻孔）']
    assert all('预览' in text for key,text in rows if key.startswith('CHAIN_'))
    assert all('MosmHole9（模圣孔加工9）' in text and 'HoleMaking（孔加工）' in text
               for key,text in rows if key=='整链原模板 / 原生路线')


def test_duplicate_preview_identity_never_claims_a_confirmed_name():
    a=dict(name='A',template='ms_cam_hole',subtype='DRILLING')
    rows=populate(dict(operations=[a,dict(a)]))
    assert any('标识' in text for key,text in rows if key=='装夹名称待核')
    assert len([s for s,d in rows if s.startswith('名称待核')])==2
    assert not any(s.startswith('OP') for s,d in rows)


def test_bilingual_file_choices_preserve_source_path_and_selection():
    import xc_process_selection_ui as selection
    def row(name,ext):
        return dict(name=name,filename=name+ext,source=dict(path='D:/Library/'+name+ext,sha256='ab'*32),
                    envelope=dict(version=dict(value=4)))
    tool=row('模圣零件自动编程示范刀库','.ms')
    hole=row('铝材反面','.csv')
    frame=row('模圣零件编程示范配置','.csv')
    c=NS(frame_catalog=dict(strategy=[frame],tool_library=[tool]))
    options=ui.Context.frame_options(c,labels)
    for category,item in [('strategy',frame),('tool_library',tool)]:
        choices=options[category]
        text=labels.resource(item['name'],'ab'*32)
        assert ui._choice_code(text,choices)==item['source']['path']
        assert ui.Context.frame_options(c)[category][item['source']['path']]==item['filename']
    dialog=object.__new__(selection.SelectionDialog)
    dialog.display_names=labels
    dialog.catalog=dict(tools=[tool],csv=dict(hole=[hole]))
    dialog.blocks={k:NS(SetEnumMembers=lambda values:None)
                   for k in ('enumSourceTool','enumSourceHole','enumSourceMode')}
    dialog.mode='hole'
    dialog.tool_name=tool['name']
    dialog.hole_name=hole['name']
    dialog._controls()
    assert dialog.blocks['enumSourceHole'].ValueAsString=='AluminumBackHoles（铝材反面） · #ABABABAB | v4'
    assert dialog._read()==selection.request(tool['name'],hole['name'])


def test_original_template_row_shows_digest_and_bilingual_name():
    row=dict(kind='through_bore',feature_id='H1',status='matched',block='原孔',rows=[],
             source=dict(path='D:/Library/铝材反面.csv',sha256='deecdc73'*8))
    receipt=dict(template_matches=[row],template_inventory=dict(row_count=0,verified_subtypes=0,named_tools=0))
    rows=[]
    dialog=NS(nodes={},blocks={'labelInfo':NS()}, c=NS(automatic=False,frame_strategy_profile=None),
              display_names=labels,row=lambda *record:rows.append(record))
    ui.PlanDialog._populate(dialog,receipt)
    assert any('AluminumBackHoles（铝材反面） · #DEECDC73' in text for _,_,text in rows)
