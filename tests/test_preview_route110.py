"""Exercise the Workbench dialog paths without loading NX or customer data."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

import WorkbenchAutoCam as auto
import WorkbenchCsv as csv
import WorkbenchCsvBores as bores
import WorkbenchCsvCycles as cycles
import WorkbenchCsvFrame as frame
import WorkbenchCsvPocket as pocket
import WorkbenchCsvTools as tools
import WorkbenchCurrent as current
import WorkbenchLive as live
import WorkbenchMatch as match
import WorkbenchP4Batch as batch
import WorkbenchPlanar as planar
import WorkbenchRegions as regions
import WorkbenchWhole as whole
import WorkbenchXctool as xc


def _source(monkeypatch,drilling=False):
    # Only isolate the input layer. Exercise the real schedule, preflight, naming,
    # occupied-name handling, conditionals and the dialog's scope dispatch.
    name='hole' if drilling else 'frame'
    ref=dict(path=name+'.csv',sha256='a'*64)
    stages=[];records={}
    data=([('G81','11','DJ6'),('G83','12','{自动}'),('DRILL_CHAMFER','17','DJ6_1')]
          if drilling else [('台阶粗','301','D10'),('底面精','503','E6'),('底侧精','503','E6')])
    for line,(subtype,ptype,tool) in enumerate(data,2):
        key='ms_cam_hole2' if drilling else 'FBSJ-6061'
        fields=dict(tool_name=tool,process_type=ptype,side_stock='-200',floor_stock='-200',
                    spindle_rpm='3000' if drilling else '-1',cut_feed='100' if drilling else '-1')
        stages.append(dict(subtype=subtype,template=key,tool=tool,process_type=ptype,
                           title={'11':'打点','12':'钻孔','17':'钻倒角'}.get(ptype,subtype),
                           nx_builder='PointToPointBuilder' if drilling else 'CavityMillingBuilder',
                           line=line,csv_sha256=ref['sha256'],row_sha256=str(line),native_sha256='b'*64,
                           parameter_source=fields))
        records[line]=dict(source=dict(block_line=1,row_sha256=str(line)),fields=deepcopy(fields),key=(key,subtype))
    item=dict(kind='blind_bore' if drilling else 'rounded_rectangular_pocket',source=dict(ref,line=1),
              feature_id='F1',stages=stages)
    q=dict(tool_library={},items=[dict(level='REF'),item],context={})
    plan=dict(workbench_binding=dict(resources={name:ref}),process_lookup=q,analysis=dict(units='mm'),
              config=dict(setup_binding=dict(mcs_name='MCS_MAIN')))
    def read(key):
        return dict(name=key,selected_id='ID_'+key,sourcekind='drill' if drilling else 'flat',
                    dimensions_mm=dict(D=10. if key=='D10' else 3.5 if key=='ZT3.5' else 6.,R=0.,FL=22.,L=72.),
                    teeth=2,fields={'230':dict(value=118)},reasons=[])
    monkeypatch.setattr(bores,'independent',lambda p:drilling)
    monkeypatch.setattr(pocket,'independent',lambda p:not drilling)
    monkeypatch.setattr(bores,'check_plate',lambda *_:True)
    monkeypatch.setattr(pocket,'validate_volume',lambda *_:True)
    monkeypatch.setattr(frame,'ordered',lambda p:[p['process_lookup']['items'][1]])
    monkeypatch.setattr(frame,'bound_finishes',lambda *_:[dict(name='REST_FLOOR_01',
                       derived_from='CV_01_03',feature='F1',tool='ID_E6',region='型腔底侧零余量精修')])
    monkeypatch.setattr(match,'source_table',lambda *_:{})
    monkeypatch.setattr(match,'checked',lambda *_:b'')
    monkeypatch.setattr(csv,'validate_rows',lambda *_:records)
    monkeypatch.setattr(csv,'native_key',lambda r:r['key'])
    monkeypatch.setattr(tools,'Library',lambda ref:NS(read=read))
    monkeypatch.setattr(pocket,'uid',lambda a:'ID_'+a['tool'])
    monkeypatch.setattr(bores,'uid',lambda a:'ID_'+a['tool'].replace('{自动}','ZT3.5'))
    monkeypatch.setattr(cycles,'source',lambda row,a,*_:read(a['tool'].replace('{自动}','ZT3.5')))
    monkeypatch.setattr(cycles,'segment',lambda *_:dict(depth=8.,diameter=3.5))
    monkeypatch.setattr(cycles,'target',lambda seg,a:seg)
    return plan


def _dialog(monkeypatch,plan):
    """Capture the nested Plan class at run(), before opening any NX window."""
    class Stop(Exception):pass
    class Select:
        def __init__(self,ctx):self.error=None
        def run(self):return 'ok'
    found=[]
    class Dialog:
        def __init__(self,ctx):
            self.c=ctx;self.nodes={'treeFeat':[],'treeOper':[]}
            self.dialog=NS(Launch=self.capture,LaunchInDialogMode=self.capture,Dispose=lambda:None)
            self.blocks={k:NS(DeleteNode=lambda n:None) for k in self.nodes}
            self.blocks.update(buttonOperAll=NS(),labelInfo=NS(),label3=NS(),enumGenerateType=NS(
                SetEnumMembers=lambda modes:None,SetEnumSensitivity=lambda flags:None))
            self.busy=False
        def refresh_queue_control(self):pass
        def populate(self,p):self._populate(p)
        def _populate(self,p):self.row('treeOper','wrong','generic')
        def row(self,k,title,text):self.nodes[k].append((title,text))
        def capture(self,*args):
            found.append(self)
            raise Stop
    nx=NS(BlockStyler=NS(BlockDialog=NS(DialogResponse=NS(Ok='ok'),DialogMode=NS(Edit='edit'))),UF=NS())
    for k,v in [('NXOpen',nx),('NXOpen.BlockStyler',nx.BlockStyler),('NXOpen.UF',nx.UF)]:
        monkeypatch.setitem(sys.modules,k,v)
    ctx=NS(automatic_sources={'tool_library':{}},api=NS(p4_config={}),plan=plan,frame_strategy_profile=None,executed=False)
    ui=NS(SelectDialog=Select,PlanDialog=Dialog,plan_diagnostics=lambda p:[],ROOT=Path('.'),GENERATE_MODES=['立即计算'])
    monkeypatch.setattr(auto,'make_context',lambda *_:(ui,ctx))
    monkeypatch.setattr(xc,'selections',lambda *_:{'tool_library':'offline'})
    monkeypatch.setattr(auto.strategy,'report',lambda q:[])
    monkeypatch.setattr(planar,'preview',lambda p:None)
    monkeypatch.setattr(whole,'eligible',lambda p:False)
    with pytest.raises(Stop):auto._dialog(None,{},None,nx,None,{})
    return found[0]


def test_closed_slot_uses_projected_plan_not_whole_stock(monkeypatch):
    plan=_source(monkeypatch)
    unprojected=deepcopy(plan)
    unprojected['process_lookup']['items'].append(dict(level='P5'))
    unprojected['face_review']={'note':'review'}
    monkeypatch.setattr(current,'scope',lambda p:'平面')
    monkeypatch.setattr(planar,'project',lambda p:plan)
    monkeypatch.setattr(regions,'plan',lambda p:pytest.fail('whole schedule used for standalone slot'))
    dialog=_dialog(monkeypatch,unprojected)
    dialog._populate(unprojected)
    rows=dialog.nodes['treeOper']
    assert rows[0][0]=='OP10_FRONT（正面装夹）'
    assert [k for k,v in rows[-4:]]==['STEPROUGH（台阶开粗）','FLOORFINE（底面精修）',
                                       'FINEWALLS（底壁精修）','RESTBOTH（底侧补铣）']
    assert 'CV_01_01 · D10' in rows[-4][1] and '原表第 2 行' in rows[-4][1]
    assert '工艺表 · frame（自定义模板） · #AAAAAAAA' in rows[-4][1]
    assert 'NX 原生模板 · Frame6061（6061铝框槽） · #BBBBBBBB' in rows[-4][1]
    assert '按余量决定 · REST_FLOOR_01 · E6' in rows[-1][1]
    assert '派生自 FINEWALLS（底壁精修） [CV_01_03]' in rows[-1][1]
    assert '原表第' not in rows[-1][1]
    assert not any(k in str(rows) for k in ['SRC_STOCK','REST_TOP','REST_WALLS','wrong'])
    assert not dialog.csv_batch_only and len(unprojected['process_lookup']['items'])==3


def test_ptp_resolves_drill_and_limits_only_the_proven_copy_chain(monkeypatch):
    plan=_source(monkeypatch,True)
    monkeypatch.setattr(current,'scope',lambda p:'匹配工序')
    plan['face_review']={'note':'review'}
    dialog=_dialog(monkeypatch,plan)
    dialog._populate(plan)
    assert dialog.csv_batch_only
    rows=dialog.nodes['treeOper']
    assert [k for k,v in rows[-3:]]==['SPOTDRILL（定心）','DRILL（钻孔）','RIMCHAMFER（孔倒角）']
    assert 'CV_01_02 · ZT3.5' in rows[-2][1] and '仅独立副本' in rows[0][1]
    plan['process_lookup']['items'][1]['stages'].pop()
    assert auto._csv_preview(None,plan) is None


@pytest.mark.parametrize('action',['ok','apply','clear_pending'])
def test_ptp_confirm_uses_isolated_original_batch(monkeypatch,action):
    plan=_source(monkeypatch,True)
    plan['face_review']={'note':'review'}
    monkeypatch.setattr(current,'scope',lambda p:'匹配工序')
    monkeypatch.setattr(current,'generate',lambda *_:pytest.fail('PTP cannot run in an interactive part'))
    monkeypatch.setattr(batch,'standalone',lambda p:True)
    calls=[]
    monkeypatch.setattr(batch,'launch',lambda *args,**kw:calls.append(kw) or Path('mock'))
    monkeypatch.setattr(os,'startfile',lambda p:None,raising=False)
    dialog=_dialog(monkeypatch,plan)
    dialog.check_current=lambda:calls.append('verify')
    dialog.populate(plan)
    dialog.planar_controls()
    assert dialog.blocks['enumGenerateType'].ValueAsString=='独立副本 · 孔加工原表'
    assert dialog.blocks['buttonOperAll'].Enable
    assert getattr(dialog,action)()==0
    assert calls==['verify',{'original':True}] and not dialog.blocks['buttonOperAll'].Enable
    assert dialog.ok()==0 and len(calls)==2


def test_changed_source_fails_visibly_no_other_preview(monkeypatch):
    plan=_source(monkeypatch)
    plan['process_lookup']['items'][1]['stages'][0]['parameter_source']['cut_feed']='888'
    monkeypatch.setattr(current,'scope',lambda p:'匹配工序')
    dialog=_dialog(monkeypatch,plan)
    dialog._populate(plan)
    assert '第 2 行' in dialog.preview_error and not dialog.enable_ok()
    assert dialog.nodes['treeOper']==[('未能核对预览',dialog.preview_error)]


def test_copy_modes_override_default_scope(monkeypatch):
    monkeypatch.setattr(current,'scope',lambda p:pytest.fail('copy mode lost'))
    monkeypatch.setattr(whole,'route',lambda p:{'whole':True})
    monkeypatch.setattr(planar,'project',lambda p:{'planar':True})
    assert auto._preview_route({},'整件')==('整件',{'whole':True})
    assert auto._preview_route({},'平面')==('平面',{'planar':True})
    assert auto._preview_route({},'原表')==('原表',{})


def test_playback_preserves_user_groups_order_and_selection():
    part=NS(Tag=1)
    ops=[NS(Tag=11,Name='DRILL（钻孔）',GetStringUserAttribute=lambda k,i:'CV_01_02'),
         NS(Tag=12,Name='手工修边')]
    groups=[NS(Tag=3,Name='OP10_FRONT（正面装夹）'),NS(Tag=4,Name='自建组')]
    entries=[(g,[op],0,op) for g,op in zip(groups,ops)]
    records=[dict(tag=op.Tag,name=op.Name,tool='D6',valid=i==0,length=2.) for i,op in enumerate(ops)]
    rows=xc._playback_rows(live,part,entries,records)
    assert 'OP10_FRONT（正面装夹） · DRILL（钻孔） · CV_01_02' in rows[1]
    assert '自建组 · 手工修边' in rows[2] and '需重算' in rows[2]
    assert [s.split('\t')[0] for s in rows[1:]]==[live.token(part,g,m,op) for g,m,_,op in entries]
    for bad in [records[::-1],records[:1],[dict(records[0],name='过期'),records[1]]]:
        with pytest.raises(ValueError,match='重新读取'):xc._playback_rows(live,part,entries,bad)
    with pytest.raises(ValueError,match='程序组'):
        xc._playback_rows(live,part,entries,records,{3:groups[0].Name})


def test_playback_uses_real_ancestors_for_chains_and_keeps_native_selection(monkeypatch):
    class Operation(NS):pass
    class Group:
        def __init__(self,tag,name,*members):
            self.Tag,self.Name,self.members=tag,name,list(members)
        def GetMembers(self):return self.members

    direct=Operation(Tag=11,Name='手工原名')
    first=Operation(Tag=12,Name='DRILL（钻孔）',GetStringUserAttribute=lambda k,i:'XC_HO_01')
    other=Operation(Tag=13,Name='用户孔')
    loose=Operation(Tag=14,Name='未分配')
    chain='CHAIN_01（孔工艺链）'
    a=Group(3,chain,first)
    b=Group(4,chain,other)
    front=Group(5,'OP10_SETUP（工件装夹）',direct,a)
    manual=Group(6,'旧件 · 二装',b)
    root=Group(7,'NC_PROGRAM',front,Group(8,'用户工程',manual),loose)
    cam=NS(Operation=Operation,NCGroup=Group,CAMSetup=NS(View=NS(ProgramOrder=1)))
    part=NS(Tag=1,CAMSetup=NS(GetRoot=lambda view:root))
    session=NS(IsCamSessionInitialized=lambda:True)
    nx=NS(CAM=cam,UF=NS(UFSession=NS(GetUFSession=lambda:None)))
    monkeypatch.setitem(sys.modules,'NXOpen',nx)
    monkeypatch.setitem(sys.modules,'NXOpen.UF',nx.UF)
    monkeypatch.setattr(xc,'inventory',lambda *args:(None,{}))
    monkeypatch.setattr(xc.m,'inspect',lambda ops,*args:[
        dict(tag=op.Tag,name=op.Name,tool='D6',valid=True,length=1.) for op in ops])
    _,entries=live.program(session,part,cam)
    expected=[live.token(part,g,m,op) for g,m,_,op in entries]
    rows=xc.operations(live,None,{},nx,session,part)[1:]
    assert [r.split('\t')[0] for r in rows]==expected
    assert 'OP10_SETUP（工件装夹） · 手工原名' in rows[0]
    assert 'OP10_SETUP（工件装夹） / '+chain+' · DRILL（钻孔） · XC_HO_01' in rows[1]
    assert '用户工程 / 旧件 · 二装 / '+chain+' · 用户孔' in rows[2]
    assert 'NC_PROGRAM · 未分配' in rows[3]
    assert all('NC_PROGRAM' not in r for r in rows[:3])

    # A stale tree must not attach a second station to the same chain tag.
    manual.members.append(a)
    with pytest.raises(ValueError,match='程序组重复'):
        xc.operations(live,None,{},nx,session,part)
