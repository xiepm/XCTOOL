"""Regression for the explicit single-copy batch option, no NX object construction."""
from pathlib import Path
import ast
import json
from types import SimpleNamespace as NS
import pytest


def option():
    # Load just the journal's pure option parser, independent of NXOpen.
    path = Path(__file__).with_name('NxCouponCam.py')
    module = ast.parse(path.read_bytes())
    module.body = [f for f in module.body if isinstance(f, ast.FunctionDef) and f.name == 'bore_options']
    ns = dict(json=json)
    exec(compile(module, path, 'exec'), ns)
    return ns['bore_options']


def example(tmp_path, mode):
    test = dict(key='abcdef012345_5', target='abcdef012345'+'6'*52, bore_feed=dict(mode=mode,line=5))
    out = tmp_path/'current'/'output'
    out.mkdir(parents=True)
    request=dict(part_sha256='a'*64,argv=['']*7+['0','1','save-review-copy'])
    (out.parent/'input.json').write_text(json.dumps(request),'utf8')
    return test,out,dict(part_sha256=request['part_sha256'])


def check(t,out,log,batch=None,is_batch=True,count=1):
    suite=[t]*count
    (out.parent/'suite.json').write_text(json.dumps(suite),'utf8')
    return option()(NS(IsBatch=is_batch),suite,t,out,batch,log)


def test_explicit_probe_never_changes_normal_calls(tmp_path):
    assert option()(None,None,{},None,None,None)=={}
    t,out,log=example(tmp_path,'probe')
    args=check(t,out,log)['bore_diagnostic']['args']
    assert args['mode']=='probe' and args['selection']==(t['target'],5)
    for kw in (dict(batch=out),dict(is_batch=False),dict(count=2)):
        with pytest.raises(ValueError):check(t,out,log,**kw)
    with pytest.raises(ValueError):check(t,out,dict(part_sha256='b'*64))
    t['bore_feed']['line']=6
    with pytest.raises(ValueError):check(t,out,log)


def test_sync_requires_a_separate_sealed_peer(tmp_path):
    t,out,log=example(tmp_path,'sync')
    spec=t['bore_feed']
    spec.update(probe_batch='control',probe_sha256='e'*64)
    base=tmp_path/'control'/'output'/t['key']/'reports'/'Current'
    with pytest.raises(ValueError):check(t,out,log)
    seal=base/'XC_one'/'bore_feed'/'sealed.json'
    seal.parent.mkdir(parents=True)
    seal.write_text('{"batch":1}',encoding='utf8')
    args=check(t,out,log)['bore_diagnostic']['args']
    assert args['expected_sha256']=='e'*64 and args['control']=={'batch':1}
    for bad in ('current','../control','control/../control',''):
        spec['probe_batch']=bad
        with pytest.raises(ValueError):check(t,out,log)
    spec['probe_batch']='control'
    other=base/'XC_two'/'bore_feed'/'sealed.json'
    other.parent.mkdir(parents=True)
    other.write_bytes(seal.read_bytes())
    with pytest.raises(ValueError):check(t,out,log)
