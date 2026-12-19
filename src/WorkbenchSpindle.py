"""Independent NX CLSF speed comparison for reopened verification copies. Produces no NC."""
import json,re,math
from pathlib import Path
from WorkbenchP4Recheck import sha

def blocks(lines,names,advanced):
    result={}
    block=None
    for text in lines:
        s=text.rstrip()
        if not s:continue
        if s.startswith('TOOL PATH/'):
            if block is not None:raise ValueError('刀位段未结束')
            name=s.split('/',1)[1].split(',',1)[0]
            if not name or name in result or ',TOOL,'not in s:raise ValueError('重复或缺失工序')
            block=result[name]=dict(core=[],rpm=[],spindle=[],motion=False,rapid=False,cut=False)
        if block is None:raise ValueError('未归属的刀位记录 '+s[:80])
        if s.startswith('SPINDL/'):
            # Standard CLSF may restate an identical RPM between levels. Its first
            # statement must precede cutting. Advanced must precede all motion.
            if (advanced and block['motion']) or (not block['spindle'] and block['cut']):
                raise ValueError('首次主轴指令晚于对应运动 '+name)
            match=re.fullmatch(r'SPINDL/RPM,([0-9]+(?:\.[0-9]+)?),(CLW|CCLW)',s)
            if not match:raise ValueError('无法核对转速或旋向 '+s[:80])
            block['rpm'].append(float(match[1]))
            block['spindle'].append(s)
        elif advanced and re.fullmatch('SELECT/TOOL,[0-9]+',s):
            if block['motion']:raise ValueError('预选刀具位置异常')
        else:
            block['core'].append(s)
            if s=='RAPID':block['rapid']=True
            if s.startswith('FEDRAT/'):block['rapid']=False
            if s.startswith(('GOTO/','CYCLE/','FROM/','CIRCLE/')):
                block['motion']=True
                if not (s.startswith('GOTO/') and block['rapid']):block['cut']=True
                block['rapid']=False
            if s=='END-OF-PATH':
                if not block['motion']:raise ValueError('缺少运动 '+name)
                block=None
    if not names or block is not None or list(result)!=names:raise ValueError('刀位顺序或数量不符')
    return result

def compare(standard,advanced,records):
    names=[r['name']for r in records]
    std=blocks(standard,names,False)
    adv=blocks(advanced,names,True)
    for r in records:
        name=r['name']
        a=std[name];b=adv[name]
        if b['core']!=a['core']:raise ValueError('两种刀位文件的刀具或运动记录不一致 '+name)
        if len(b['rpm'])!=1 or any(word!=b['spindle'][0]for word in a['spindle']):
            raise ValueError('主轴记录缺失或冲突 '+name)
        if not (r['mode']==0 and r['toggle']==1 and math.isfinite(r['rpm'])and r['rpm']>0 and abs(b['rpm'][0]-r['rpm'])<1.e-6):
            raise ValueError('NX 工序转速与主轴记录不符 '+name)
        if r['csv_rpm'] is not None and (not math.isfinite(r['csv_rpm'])or abs(r['rpm']-r['csv_rpm'])>1.e-6):
            raise ValueError('原表执行记录与重开转速不符 '+name)
        r['statement']=b['spindle'][0]
    return len(records)

def tool_plan(rec,reopened):
    """Read the saved tool identity independently of any tool-change instruction."""
    by_name={}
    by_number={}
    for t in rec['tools']:
        k=t['name'].upper()
        params=t['parameters']
        n=params['TlNumberBuilder']
        adjust=params['TlAdjRegBuilder']
        if (type(n)not in (int,float) or type(adjust)not in (int,float) or not 0<n<math.inf
                or not 0<adjust<math.inf or n!=int(n) or adjust!=int(adjust)or k in by_name or n in by_number):
            raise ValueError('刀具编号或补偿号无效，或存在重名、重号')
        by_name[k]=(int(n),int(adjust))
        by_number[n]=k
    if not reopened['persisted'] or [q['name']for q in reopened['checks']]!=rec['operations']:
        raise ValueError('未取得逐道重开刀具清单')
    result=[]
    for x in reopened['checks']:
        k=x['tool'].upper()
        if not x['tool_matches'] or not x['valid'] or k not in by_name or by_name[k][0]!=x['number']:
            raise ValueError('重开刀号与生成时不符 '+x['name'])
        result.append((x['name'],k,*by_name[k]))
    return result

def check_tools(standard,advanced,plan):
    """Compare every active LOAD and ADVANCED next-tool SELECT, including wrap-around."""
    if not plan:raise ValueError('没有可核对换刀的工序')
    names=[q[0]for q in plan]
    blocks(standard,names,False)
    blocks(advanced,names,True)
    for is_advanced,lines in ((False,standard),(True,advanced)):
        current=None
        groups=[]
        for line in lines:
            s=line.rstrip()
            if s.startswith('TOOL PATH/'):
                name,key,n,adj=plan[len(groups)]
                if s.upper()!=('TOOL PATH/'+name+',TOOL,'+key).upper():
                    raise ValueError('刀位文件引用了其他刀具 '+name)
                groups.append((name,key,n,adj,[],[]))
                moved=False
            if s.startswith(('FROM/','RAPID','GOTO/','CIRCLE/','CYCLE/')):moved=True
            if s.startswith(('LOAD/','SELECT/')):
                if moved:raise ValueError('运动后发现换刀或预选刀 '+name)
                groups[-1][4 if s.startswith('LOAD/')else 5].append(s)
        changes=[]
        for name,key,n,adj,loads,selects in groups:
            if loads:
                if loads!=['LOAD/TOOL,%d,ADJUST,%d'%(n,adj)]:
                    raise ValueError('换刀或补偿与 NX 刀具不一致 '+name+' 期望 %d/%d'%(n,adj))
                current=(key,n,adj)
                changes.append((name,n,selects))
            elif current!=(key,n,adj) or selects:
                raise ValueError('未换至当前刀具或存在孤立预选 '+name)
        for i,(name,n,selects)in enumerate(changes):
            nxt=changes[(i+1)%len(changes)][1]
            expected=['SELECT/TOOL,%d'%nxt] if is_advanced else []
            if selects!=expected and not (is_advanced and len(changes)==1 and not selects):
                raise ValueError('下一把预选刀与 NX 刀具不一致 '+name)
    return len(groups)

def verify_changes(dest,rec,standard,advanced):
    reopen=json.loads((dest/'reopen.json').read_bytes())
    if reopen['native_sha256']!=sha(dest.parent/'stages.json') or reopen['sha256']!=sha(dest.parent/'P4_TEST.prt'):
        raise ValueError('刀号复查期间副本或源记录已改变')
    return check_tools(standard,advanced,tool_plan(rec,reopen))

def check(nx,setup,ops,rec,standard,dest):
    if not nx.Session.GetSession().IsBatch:raise ValueError('仅适用于批处理验证副本')
    import complex_cam as cc
    dest=Path(dest)
    advanced=dest/'advanced.cls';end=dest/'after_advanced.cls'
    target=dest/'spindle.json'
    if any(p.exists() for p in (advanced,end,target)):raise FileExistsError('已有主轴核对记录')
    expected=rec[rec['final_verification']]['clsf_sha256']
    if sha(standard)!=expected or [op.Name for op in ops]!=rec['operations']:raise ValueError('原刀位或工序顺序发生变化')
    original={a['name']:a['actual']['spindle_rpm']for a in rec.get('csv_frame',{}).get('steps',[])if a.get('retained')}
    if not set(original)<=set(rec['operations']):raise ValueError('原表工序缺失')
    records=[]
    for op in ops:
        with cc._core._builder(setup.CAMOperationCollection.CreateBuilder(op))as b:
            fb=b.FeedsBuilder
            records.append(dict(name=op.Name,rpm=float(fb.SpindleRpmBuilder.Value),mode=int(fb.SpindleModeBuilder.Value),
                        toggle=int(fb.SpindleRpmToggle),csv_rpm=original.get(op.Name)))
    try:setup.OutputClsf(ops,'CLSF_ADVANCED',str(advanced),nx.CAM.CAMSetup.OutputUnits.Metric)
    finally:
        setup.OutputClsf(ops,'CLSF_STANDARD',str(end),nx.CAM.CAMSetup.OutputUnits.Metric)
        if sha(end)!=expected:raise ValueError('转速核对后的标准刀位发生变化')
    count=compare(standard.read_text('gb18030').splitlines(),advanced.read_text('gb18030').splitlines(),records)
    verify_changes(dest,rec,standard.read_text('gb18030').splitlines(),advanced.read_text('gb18030').splitlines())
    proof=dict(schema='xc.clsf_rpm.v1',standard_sha256=expected,advanced_sha256=sha(advanced),
               repeated_sha256=sha(end),operations=records,count=count,production_release=False)
    with target.open('x',encoding='utf8') as f:json.dump(proof,f,ensure_ascii=False,indent=1,allow_nan=False)
    return proof

def summary(dest,receipt,rec):
    dest=Path(dest)
    if not __debug__:return '主轴复查需要启用校验。'
    try:
        if (dest/'spindle_error.txt').exists():raise ValueError('请查看主轴核对失败记录')
        p=json.loads((dest/'spindle.json').read_bytes())
        assert p['schema']=='xc.clsf_rpm.v1' and p['production_release'] is False
        assert p['standard_sha256']==p['repeated_sha256']==receipt['clsf']==sha(dest/'reopened.cls')==sha(dest/'after_advanced.cls')
        assert p['advanced_sha256']==sha(dest/'advanced.cls')
        assert [r['name']for r in p['operations']]==rec['operations']
        expected={a['name']:a['actual']['spindle_rpm']for a in rec.get('csv_frame',{}).get('steps',[])if a.get('retained')}
        assert {r['name']:r['csv_rpm']for r in p['operations']if r['csv_rpm'] is not None}==expected
        again=[dict(r)for r in p['operations']]
        count=compare((dest/'reopened.cls').read_text('gb18030').splitlines(),
                     (dest/'advanced.cls').read_text('gb18030').splitlines(),again)
        assert again==p['operations'] and count==p['count']
        if 'tools'in rec:
            assert count==verify_changes(dest,rec,(dest/'reopened.cls').read_text('gb18030').splitlines(),
                                      (dest/'advanced.cls').read_text('gb18030').splitlines())
    except Exception:
        return '主轴转速、刀号、补偿和预选刀未核实，请查看复查记录。'
    extra='换刀、长度补偿号和预选刀已核对。' if 'tools'in rec else ''
    return extra+'重开后 %d 道工序转速与 NX 高级刀位文件一致，其中原表 %d 道。机床主轴输出未验证。'%(count,len(expected))
