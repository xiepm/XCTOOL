"""Native R1 whole-part matching UI; offline-importable controller.

Uses qualified product executors and existing copied templates. No source
config writes, implicit Save, rollback or automatic repeated generation.
"""
from pathlib import Path
import copy,datetime,json,math,sys,threading,traceback,hashlib,uuid
ROOT=Path(__file__).resolve().parent
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
import xc_part_process_config as config
import xc_part_source_native as native
DLX=ROOT/'Application/dlxs/XCPartSourceAutoCam.dlx'
ROLES={'shape':'外形工艺','frame':'框工艺','hole':'孔工艺','tool_library':'刀库'}
BLOCKS={'shape':'enumShape','frame':'enumFrame','hole':'enumHole','tool_library':'enumTool'}
PROCESS={101:'飞顶面',602:'外形倒角',103:'外形精加工',301:'框粗加工',303:'框精加工',501:'平面倒角',11:'打点',12:'钻孔',13:'铣孔',22:'孔侧面精加工',17:'钻孔倒角',18:'铣孔倒角'}
LAST_DIALOG=None

def write(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 temp=path.with_suffix(path.suffix+'.next');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),'utf8');temp.replace(path)

def choices(root=config.REFERENCE_ROOT):
 root=config._root(root)
 return {role:sorted([p.stem for p in (root/folder).iterdir() if p.is_file() and p.suffix.lower()==suffix])
  for role,folder,suffix in [('tool_library',config.TOOL_FOLDER,'.ms')]+[(k,v,'.csv') for k,v in config.FOLDERS.items()]}

def normalized(selections,distance,mcs_tag):
 if type(selections) is not dict or set(selections)!=set(ROLES):raise ValueError('请完整选择外形、框、孔工艺和刀库。')
 for value in selections.values():config._name(value)
 if type(distance) not in (int,float) or not math.isfinite(distance) or distance<0:raise ValueError('方向毛坯距离必须是非负有限数值。')
 if type(mcs_tag) is not int or mcs_tag<=0:raise ValueError('请选择当前零件的加工坐标系。')
 return dict(selections=copy.deepcopy(selections),blank_distance=float(distance),mcs_tag=mcs_tag)

def same_match(a,b):
 # Preserve both raw seals and reuse XC's established NX measurement identity.
 if a.get('schema')!='xc.part_source.matching.v1' or b.get('schema')!=a['schema']:
  return a['sha256']==b['sha256'] and a.get('schema')==b.get('schema')
 import xc_frame_source_program as frame
 def verified(plan):
  data=copy.deepcopy(plan);seal=data.pop('sha256')
  if native.digest(data)!=seal:return None
  context=data['context'];analysis=context.pop('analysis')
  if context.pop('frame_source_analysis_evidence')!=frame.analysis_evidence(analysis):return None
  context['analysis']=frame.analysis_digest(analysis)
  return native.digest(data)
 left=verified(a)
 return left is not None and left==verified(b)

class Controller:
 def __init__(self,part,*,prefix,record,reference_root=config.REFERENCE_ROOT,planner=native.matching_preview,generator=native.generate,template_paths=None):
  self.part=part;self.prefix=prefix;self.record=record;self.reference_root=reference_root
  self.planner=planner;self.generator=generator;self.plan=None;self.request=None;self.result=None;self.attempted=False;self.busy=False
  self.template_paths=template_paths or {role:ROOT/'Application/templates'/name for role,name in [('frame_template','xc_ms_frame_v1.prt'),('hole_template','xc_ms_hole_v1.prt'),('tool_template','xc_ms_base_v1.prt')]}
 def invalidate(self):self.plan=None;self.request=None
 def match(self,request):
  if self.attempted or self.busy:raise ValueError('本窗口已经开始生成，请关闭后检查结果。')
  self.invalidate();request=normalized(**request)
  selected=config.resolve(reference_root=self.reference_root,selections=request['selections'])
  result=self.planner(self.part,selected,blank_distance=request['blank_distance'],name_prefix=self.prefix)
  self.request=copy.deepcopy(request);self.plan=result
  self.record(dict(kind='matched',request=self.request,plan=self.plan));return result
 def apply(self,request,mcs):
  if self.attempted or self.busy:raise ValueError('本窗口已经开始生成，不能重复创建。')
  request=normalized(**request)
  if self.plan is None or request!=self.request:
   self.invalidate();raise ValueError('选项已变化，请重新自动匹配。')
  if not self.plan.get('generation_ready',True):raise ValueError('已完成匹配，但部分孔工序暂不支持生成；请查看匹配结果。')
  if int(mcs.Tag)!=request['mcs_tag'] or mcs.OwningPart!=self.part:raise ValueError('加工坐标系已变化，请重新匹配。')
  original=self.plan;self.plan=None
  config.assert_current(original['selection'])
  # assert_current validates the supplied contract, with no fallback selections.
  fresh=self.planner(self.part,original['selection'],blank_distance=request['blank_distance'],name_prefix=self.prefix)
  if not same_match(original,fresh):raise ValueError('零件或工艺已变化，请重新自动匹配。')
  self.attempted=True;self.busy=True
  try:
   self.record(dict(kind='generation_started',request=request,plan_sha256=fresh['sha256']))
   def receipt(r):self.result=r;self.record(dict(kind='generation',request=request,result=r))
   r=self.generator(self.part,original['selection'],mcs=mcs,blank_offsets=[0.]*6,
    blank_distance=request['blank_distance'],name_prefix=self.prefix,
    **self.template_paths,record=receipt)
   self.result=r;self.record(dict(kind='generation_finished',request=request,result=r));return r
  except Exception as exc:
   self.record(dict(kind='generation_exception',error=str(exc),traceback=traceback.format_exc(),result=self.result));raise
  finally:self.busy=False

def result_status(result):
 if (result or {}).get('xc_display_error'):return result['xc_display_error']
 if not (result or {}).get('ok'):return '生成未完成；请检查当前零件及生成回执。'
 if result.get('toolpaths_complete') is False:
  return '流程已结束，但有 %s 道工序缺少刀具、未生成刀路；请检查并另行保存。'%len(result.get('incomplete_operations',[]))
 if result.get('skipped_geometry_operations'):
  return '已生成其余刀路；%s 道埋头钻工序因无锥口已略过，匹配刀具保留。请检查并另行保存。'%len(result['skipped_geometry_operations'])
 return '刀路已生成；请检查加工结果并另行保存。'


def plan_rows(plan):
 rows=[]
 for key,label,member in [('shape_batch','外形','operations'),('frame_batch','框','groups'),('hole_batch','孔','operations')]:
  batch=plan[key]
  for op in batch[member]:
   step=op['step'];fields=op.get('fields') or step.get('raw_fields',{})
   tool='未匹配（将保留无刀路工序）' if op.get('no_candidate') else op.get('tool_name') or fields.get('tool_name') or ''
   if op.get('source_geometry_rejected'):tool=str(tool)+'（无锥口，工序将略过；刀具保留）'
   title=fields.get('name') or PROCESS.get(op['process_type'],'加工工序')
   rows.append((label+' / '+title,op['name']+'；刀具 '+str(tool)))
 return rows

class Dialog:
 def __init__(self,nx,*,receipt_directory=None,prefix=None):
  self.nx=nx;self.session=nx.Session.GetSession();self.part=self.session.Parts.Work;self.thread=threading.get_ident()
  if self.part is None:raise ValueError('请先打开待加工零件。')
  self.prefix=prefix or 'XC_R1_'+datetime.datetime.now().strftime('%H%M%S_%f')
  self.directory=Path(receipt_directory) if receipt_directory else ROOT/'reports'/self.prefix
  if self.directory.exists():raise ValueError('本次回执目录已存在，请使用新窗口。')
  self.directory.mkdir(parents=True)
  self.history=[];assets=self.directory/'templates';assets.mkdir();paths={};proof={};token=uuid.uuid4().hex
  for role,stem in [('frame_template','frame'),('hole_template','hole'),('tool_template','base')]:
   source=ROOT/'Application/templates'/('xc_ms_'+stem+'_v1.prt');target=assets/('xc_r1_'+token+'_'+stem+'.prt');data=source.read_bytes();target.write_bytes(data)
   paths[role]=target;proof[role]=dict(source=str(source),copy=str(target),sha256=hashlib.sha256(data).hexdigest())
  write(self.directory/'TEMPLATES.json',proof)
  self.control=Controller(self.part,prefix=self.prefix,record=self.record,template_paths=paths)
  self.blocks={};self.syncing=True;self.ready=False;self.closing=False;self.tooltip={};self.last_error=None;self.display_plan=None;self.ui_events=[]
  self.dialog=nx.UI.GetUI().CreateDialog(str(DLX))
  for name,fn in [('Initialize',self.initialize),('DialogShown',self.shown),('Update',self.update),('Apply',self.apply),('Ok',self.apply),('EnableOKButton',self.enable_ok)]:getattr(self.dialog,'Add'+name+'Handler')(fn)
 def record(self,r):
  self.history.append(dict(at=datetime.datetime.now().astimezone().isoformat(),kind=r['kind']))
  write(self.directory/'LATEST.json',r);write(self.directory/'HISTORY.json',self.history)
  if r['kind']=='matched':write(self.directory/'PLAN.json',r)
 def check(self):
  if threading.get_ident()!=self.thread or self.session.Parts.Work!=self.part:raise ValueError('工作部件已变化，请关闭并重新打开。')
 def ui_event(self,stage):
  self.ui_events.append(dict(stage=stage,attempted=self.control.attempted,at=datetime.datetime.now().astimezone().isoformat()))
  write(self.directory/'UI_EVENTS.json',self.ui_events)
 def completed_controls(self):
  for key in list(BLOCKS.values())+['enumMcs','doubleDistance','buttonMatch']:self.blocks[key].Enable=False
  self.blocks['labelStatus'].Label=result_status(self.control.result)
 def initialize(self):
  try:
   self.ui_event('initialize');self.syncing=True
   import xml.etree.ElementTree as E
   for x in E.parse(DLX).getroot().iter('item'):
    if x.get('type')=='uicomp':self.blocks[x.get('id')]=self.dialog.TopBlock.FindBlock(x.get('id'))
   defaults=(self.control.request['selections'] if self.control.attempted else config.resolve()['config']['settings']);catalog=choices()
   for role,key in BLOCKS.items():
    b=self.blocks[key];b.Label=ROLES[role];b.SetEnumMembers(catalog[role]);b.ValueAsString=defaults[role];b.BalloonTooltipText=defaults[role]
   self.mcs={g.Name:g for g in self.part.CAMSetup.CAMGroupCollection if type(g).__name__=='OrientGeometry'}
   allmcs=[g for g in self.part.CAMSetup.CAMGroupCollection if type(g).__name__=='OrientGeometry']
   if not self.mcs or len(self.mcs)!=len(allmcs):raise ValueError('加工坐标系缺失或重名，请先整理坐标系。')
   b=self.blocks['enumMcs'];b.Label='加工坐标系';b.SetEnumMembers(list(self.mcs));b.ValueAsString=next(iter(self.mcs))
   self.blocks['doubleDistance'].Label='方向毛坯距离 (mm)';self.blocks['doubleDistance'].Value=self.control.request['blank_distance'] if self.control.attempted else 0.
   if self.control.attempted:self.blocks['enumMcs'].ValueAsString=next(k for k,g in self.mcs.items() if int(g.Tag)==self.control.request['mcs_tag'])
   for key,label in {'groupSelection':'工艺与加工范围','groupSources':'匹配工序','buttonMatch':'自动匹配',
    'labelScope':'当前支持单实体、绝对 +Z、零毛坯偏置。应用 / 确定立即计算，零件需另行保存。',
    'labelStatus':'选择工艺和坐标系后，点击自动匹配。'}.items():self.blocks[key].Label=label
   self.initial_values=self.read();self.ready=True
   if self.control.attempted:self.completed_controls()
  except Exception as exc:self.error(exc)
 def shown(self):
  try:
   self.ui_event('shown')
   if not self.ready:return
   # NX restores dialog memory after Initialize; restore exactly displayed defaults.
   for role,key in BLOCKS.items():self.blocks[key].ValueAsString=self.initial_values['selections'][role]
   self.blocks['doubleDistance'].Value=self.initial_values['distance']
   self.blocks['enumMcs'].ValueAsString=next(k for k,g in self.mcs.items() if int(g.Tag)==self.initial_values['mcs_tag'])
   tree=self.blocks['treeSources'];tree.InsertColumn(0,'工序',200);tree.InsertColumn(1,'名称 / 刀具',520)
   tree.SetColumnResizePolicy(1,self.nx.BlockStyler.Tree.ColumnResizePolicy.ResizeWithTree)
   tree.ShowToolTips=True;tree.SetToolTipTextHandler(self.tip)
   if self.control.attempted:
    if self.display_plan:self.render(plan_rows(self.display_plan))
    self.completed_controls()
  except Exception as exc:self.error(exc)
  finally:self.syncing=False
 def read(self):
  return dict(selections={r:self.blocks[k].ValueAsString for r,k in BLOCKS.items()},distance=self.blocks['doubleDistance'].Value,mcs_tag=int(self.mcs[self.blocks['enumMcs'].ValueAsString].Tag))
 def tip(self,tree,node,column):
  if self.syncing or self.closing:return ''
  try:return self.tooltip.get(int(node.Tag),{}).get(column,'')
  except Exception:return ''
 def render(self,rows):
  self.tooltip.clear();tree=self.blocks['treeSources'];null=self.nx.BlockStyler.Node.Null;tree.Redraw(False)
  try:
   for count in range(10000):
    node=tree.RootNode
    if node is None or node==null:break
    tree.DeleteNode(node)
   else:raise ValueError('工序列表未能刷新。')
   for title,detail in rows:
    n=tree.CreateNode(title);tree.InsertNode(n,null,null,self.nx.BlockStyler.Tree.NodeInsertOption.Last);n.SetColumnDisplayText(1,detail);self.tooltip[int(n.Tag)]={0:title,1:detail}
  finally:tree.Redraw(True)
 def update(self,block):
  if self.syncing or not self.ready:return 0
  if self.control.attempted:return 0
  try:
   self.syncing=True;self.check();self.control.invalidate()
   for key in BLOCKS.values():self.blocks[key].BalloonTooltipText=self.blocks[key].ValueAsString
   if block==self.blocks['buttonMatch']:
    p=self.control.match(self.read());self.display_plan=p;self.render(plan_rows(p));self.last_error=None
    status='请核对后生成。' if p.get('generation_ready',True) else '部分孔工序暂不支持生成。'
    if p.get('missing_tool_operations'):status='有 %s 道工序未匹配刀具，生成后将保留无刀路工序。'%len(p['missing_tool_operations'])
    if p.get('skipped_geometry_operations'):status+=' %s 道埋头钻工序因无锥口将略过，匹配刀具保留。'%len(p['skipped_geometry_operations'])
    self.blocks['labelStatus'].Label='已匹配 %s 道工序 / %s 把刀具；%s'%(p['operation_count'],len(p['tool_names']),status)
   else:
    self.display_plan=None;self.render([]);self.blocks['labelStatus'].Label='选项已变化，请重新自动匹配。'
   return 0
  except Exception as exc:self.error(exc);return 1
  finally:self.syncing=False
 def enable_ok(self):
  # NX restores block values after the Apply callback. Reconcile the display
  # only when its native values differ, after that restore, with a reentry guard.
  if self.ready and not self.syncing and not self.control.busy and self.control.attempted:
   expected=result_status(self.control.result)
   if self.blocks['labelStatus'].Label!=expected or self.blocks['buttonMatch'].Enable:
    self.syncing=True
    try:
     for role,key in BLOCKS.items():self.blocks[key].ValueAsString=self.control.request['selections'][role]
     self.blocks['doubleDistance'].Value=self.control.request['blank_distance']
     self.blocks['enumMcs'].ValueAsString=next(k for k,g in self.mcs.items() if int(g.Tag)==self.control.request['mcs_tag'])
     if self.display_plan:self.render(plan_rows(self.display_plan))
     self.completed_controls();self.ui_event('post_apply_display_reconciled')
    finally:self.syncing=False
  available=self.control.plan is not None and self.control.plan.get('generation_ready',True)
  return self.ready and not self.syncing and not self.control.busy and (available or self.control.attempted)
 def apply(self):
  self.ui_event('apply')
  if self.control.attempted:return 0
  try:
   self.syncing=True;self.check();r=self.control.apply(self.read(),self.mcs[self.blocks['enumMcs'].ValueAsString])
   self.blocks['labelStatus'].Label=result_status(r)
   if not r['ok'] or r.get('toolpaths_complete') is False:self.record(dict(kind='generation_partial',result=r))
   return 0 if r['ok'] else 1
  except Exception as exc:self.error(exc);return 1
  finally:
   self.syncing=False
   if self.control.attempted:
    self.completed_controls()
 def error(self,exc):
  self.control.invalidate();self.last_error=str(exc)
  write(self.directory/'ERROR.json',dict(error=str(exc),traceback=traceback.format_exc()))
  if 'labelStatus' in self.blocks:
   reason=('当前尚未支持所选外形工艺；已验证“外形加工-示范配置-虎钳”。' if 'SOURCE_SHAPE_STRATEGY_NOT_QUALIFIED' in str(exc) else
    '所选刀具已存在，当前暂不支持复用；请检查已有工序。' if 'EXISTING_TOOL_POLICY_UNBOUND' in str(exc) else
    '无法完成，请核对所选工艺、零件及加工范围；详情已记录。')
   self.blocks['labelStatus'].Label=reason
 def run(self):
  try:return self.dialog.Launch()
  finally:
   self.closing=True;self.tooltip.clear();self.dialog.Dispose()
   write(self.directory/'CLOSED.json',dict(attempted=self.control.attempted,error=self.last_error,result_ok=(self.control.result or {}).get('ok'),part_modified=self.part.IsModified,whole_R1_complete=False))

def launch(*,receipt_directory=None,prefix=None):
 import NXOpen,NXOpen.BlockStyler,NXOpen.CAM
 global LAST_DIALOG
 LAST_DIALOG=None
 if NXOpen.Session.GetSession().Parts.Work is None:
  message='请先打开待加工零件，再启动零件自动编程。'
  NXOpen.UI.GetUI().NXMessageBox.Show('零件自动编程',NXOpen.NXMessageBox.DialogType.Warning,message)
  return json.dumps(dict(attempted=False,ok=False,error=message,code='NO_WORK_PART',receipt_directory=None),ensure_ascii=False)
 def run(kind):
  global LAST_DIALOG
  LAST_DIALOG=kind(NXOpen,receipt_directory=receipt_directory,prefix=prefix)
  LAST_DIALOG.run()
 if NXOpen.Session.GetSession().IsBatch:
  run(Dialog)
 else:
  import xc_direct_names
  with xc_direct_names.workbench(ROOT) as (_,live,_process):
   run(live.direct_source_dialog(Dialog,NXOpen,ROLES,BLOCKS))
 result=LAST_DIALOG.control.result or {}
 error=LAST_DIALOG.last_error or result.get('xc_display_error')
 return json.dumps(dict(attempted=LAST_DIALOG.control.attempted,ok=False if error else result.get('ok'),
  error=error,receipt_directory=str(LAST_DIALOG.directory)),ensure_ascii=False)

def main():return launch()
if __name__=='__main__':main()
