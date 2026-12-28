"""Offline parameter review covers every source row and never blesses an unknown code."""
from collections import Counter
import hashlib
import importlib.util
import json
from pathlib import Path
import re

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('parameter_catalog',ROOT/'scripts/parameter_catalog.py')
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)


@pytest.fixture(scope='module')
def data():
    text=(ROOT/'docs/PARAMETER_CATALOG.html').read_text(encoding='utf8')
    packed=text.partition('id="source">')[2].partition('</script>')[0]
    assert packed and '<' not in packed
    decoded=json.loads(packed)
    assert pc.render(decoded)==text
    return decoded


def test_reproducible_with_runtime_selectors(data):
    assert pc.render(pc.catalog())==pc.render(data)


def test_source_identity_and_all_columns(data):
    assert len(data['tables'])==40 and len(data['blocks'])==1588
    assert len(data['rows'])==5273 and len(data['fields'])==42
    files=[]
    for t in data['tables']:
        for path in [t['path'],*t['aliases']]:
            assert not Path(path).is_absolute() and '..' not in Path(path).parts
            raw=(ROOT/path).read_bytes()
            assert hashlib.sha256(raw).hexdigest()==t['digest']
        files.append(raw.splitlines())
    ids=set()
    assert sum(r['mismatch'] for r in data['rows'])==310
    widths=Counter()
    for row in data['rows']:
        tid,line=row['t'],row['l']
        table=data['tables'][tid]
        raw=files[tid][line-1]
        assert hashlib.sha256(raw).hexdigest()==row['h']
        assert ','.join(row['a']).encode('gb18030')==raw
        assert len(row['a'])==len(row['s'])==len(table['keys'])
        assert set(row['s'])<=set(data['tags']) and set(table['keys'])<=set(data['fields'])
        if row['mismatch']:assert len(table['header'])==18 and len(row['a'])==19
        widths[len(row['a'])]+=1
        ids.add((table['digest'],line))
    assert len(ids)==5273 and widths=={33:2154,30:141,22:2353,19:456,17:169}


def test_native_mapping_and_tools(data):
    for original,target,builder in data['maps']:
        for label in (original,target):
            assert all(re.search(r'[A-Za-z].*（.+）',part) for part in label.split(' / '))
        assert builder
    assert sum(data['maps'][r['n']][0]!=data['maps'][r['n']][1] for r in data['rows'])==14
    libs=data['libs']
    assert len(libs)==len({lib['digest'] for lib in libs})==17
    assert len({lib['name'] for lib in libs})<17
    assert sum(len(lib['tools']) for lib in libs)==1972
    children=0
    for lib in libs:
        assert hashlib.sha256((ROOT/lib['path']).read_bytes()).hexdigest()==lib['digest']
        for tool in lib['tools']:
            for _,raw,values in tool['children']:
                children+=1
                if values is not None:
                    assert lib['version']==6 and len(bytes.fromhex(raw))==76
                    assert set(values)=={'spindle_rpm','cut_feed'} and min(values.values())>0
    assert children==2139


def test_titles_distinguish_files_and_rows(data):
    resources=data['tables']+data['libs']
    assert len(set(r['display'] for r in resources))==57
    assert len(set(r['digest'][:8] for r in resources))==57
    for r in resources:
        assert re.fullmatch(r'[A-Za-z][A-Za-z0-9]*（.+） · #[A-F0-9]{8}',r['display'])
        assert r['display'].endswith(r['digest'][:8].upper())
    ids=set()
    for row in data['rows']:
        src,dest,_=data['maps'][row['n']]
        for title in (src,dest):
            assert '自定义' not in title and ' / Process（' not in title
        if '登高往复' in src:
            assert 'SourceZOpen（登高往复）' in src and 'ZOpen（等高开放往复）' in dest
        ids.add(data['tables'][row['t']]['display']+'-L'+str(row['l']))
    assert len(ids)==5273


def test_unresolved_values_stay_separate():
    assert pc.field_status('spindle_rpm','-1')=='unknown'
    assert pc.field_status('side_stock','-200')=='warning'
    assert pc.field_status('stepover','75')=='step'
    assert pc.field_status('cut_feed','0',dict(action='blocked',rule='child'))=='child'
    assert pc.field_status('depth_per_cut','0',dict(action='preserve',rule='negative_selects_child'))=='hold'
    with pytest.raises(ValueError):pc.field_status('cut_feed','inf')
    with pytest.raises(ValueError):pc.check_row({'cells':['a'],'fields':{'name':'b'}},b'a')


def test_no_private_paths_or_script_breakout():
    for path in ['C:/private/fixture.prt',r'D:\user\model.step',r'\\host\share']:
        with pytest.raises(ValueError):pc.render({'source':path})
    html=pc.render({'note':'</script><script>bad</script>'})
    assert '<script>bad' not in html


def test_catalog_row_captions_are_unique_and_traceable(data):
    assert len({r['title'].casefold() for r in data['rows']}) == 5273
    for r in data['rows']:
        t = data['tables'][r['t']]
        title, sep, ref = r['title'].partition(' · #')
        assert sep and ref == t['digest'][:8].upper() + '-L' + str(r['l'])
        assert title.partition('（')[0] == r['short'].partition('（')[0]
        for caption in [title, r['short']]:
            assert re.fullmatch(r'[a-zA-Z].*（.*[一-龥].*）', caption)


def test_catalog_search_exact_reference_and_name():
    """Run only the local page script with an in-memory list of controls."""
    import shutil
    import subprocess
    exe=shutil.which('node')
    if not exe:
        pytest.skip('Node.js needed for the offline page interaction test')
    javascript=r"""
const {readFileSync}=require("node:fs"), assert=require("node:assert/strict")
const html=readFileSync('docs/PARAMETER_CATALOG.html','utf8')
const tags=Array.from(html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/gi))
const elements={source:{textContent:tags[0][1]}}
const doc={getElementById(id){return elements[id]??={value:'',parentElement:{},replaceChildren(){}}}}
const code=tags[1][1]+ `
check.equal(results.length,5273)
for(const [key,n] of Object.entries({'#BBDA19D6-L27':1,'bbda19d6-l27':1,'#DEECDC73':151,'#BBDA19D6':146,'AluminumBackHoles':297,'SourceZOpen':1,'#BBDA19D6-L99999':0})){
 $('query').value=key;search()
 console.log(key,results.length)
 check.equal(results.length,n)
}
{
const first=all[0].r
for(const term of [first.short, first.title]){
 $('query').value=term;search()
 check.ok(results.some(({r})=>r===first))
 check.ok($('detail').innerHTML.includes(first.title))
 check.ok($('list').innerHTML.includes(first.short))
}
check.equal(results.length,1)
const link='#row=' +tables[first.t].digest+'-L'+first.l+'-'+first.h
check.ok(fromReport(link))
check.equal(results.length,1)
check.equal(selected.r,first)
for(const bad of [link.slice(0,-1),link.slice(0,-64)+'a'.repeat(64),link.replace('-L'+first.l,'-L99999')]){
 check.ok(fromReport(bad))
 check.equal(results.length,0)
 check.ok($('stats').textContent.includes('不一致'))
}
}
for(const f of tables)check.ok($('table').innerHTML.includes(f.display))
for(const lib of libs)check.ok($('lib').innerHTML.includes(lib.display))
`
new Function("document","check",code)(doc,assert)
"""
    subprocess.run([exe, '-'],input=javascript.encode('utf8'),cwd=ROOT,check=True)
