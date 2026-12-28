"""Check the unmodified public kit, not files borrowed from the developer's NX install."""
import hashlib
import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from install_runtime import SOURCE_ONLY, verified_files
from make_manifest import payload


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ('href', 'src') and not v.startswith('#'):
                self.targets.append(v.split('#')[0])


def test_manifest_has_installer_examples_and_all_linked_assets():
    files = verified_files(ROOT)
    assert sorted(files) == payload()
    assert {'Install.cmd', 'Uninstall.cmd', 'Check.cmd', 'scripts/install.ps1',
            'scripts/check_package.ps1', 'scripts/package_hash.ps1', 'scripts/register.ps1',
            'docs/RESOURCES.html', 'docs/XCTOOL_GUIDE.html'} <= files.keys()
    assert len([f for f in files if f.startswith('examples/') and f.endswith('.step')]) == 19
    assert all('examples/regions/'+k+'.step' in files for k in ('PORT','RAIL','TWIN_YOKE'))
    assert 'examples/regions/CROSS.step' in files
    assert len([f for f in files if f.startswith('examples/') and f.endswith('.prt')]) == 8
    assert len([f for f in files if f.endswith('.whl')]) == 11
    assert 'schemas/xc_fixture_replay.schema.json' in files
    for name, path in files.items():
        if not name.endswith('.html'):
            continue
        links = Links()
        links.feed(path.read_text('utf8'))
        for ref in links.targets:
            rel = (path.parent / ref).resolve().relative_to(ROOT).as_posix()
            assert rel == 'payload.sha256' or (
                rel in files and rel not in SOURCE_ONLY and
                not rel.startswith(('src/', 'bin/', 'reproductions/'))), (name, ref)


def test_github_catalog_links_all_workbench_entries():
    data = (ROOT/'docs/CATALOG.md').read_text('utf8')
    links = re.findall(r'\]\((\.\./runtime/[^)]+)\)', data)
    assert len(links) == len(set(links)) == 31 + 49
    allowed = set(payload())
    for link in links:
        assert link[3:] in allowed
    assert data.count('**默认**') == 4


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows installation preflight')
@pytest.mark.parametrize('damaged', [False, True])
def test_preflight_rejects_missing_or_corrupt_library_before_setup(tmp_path, damaged):
    scripts = tmp_path/'scripts'
    scripts.mkdir()
    for file in ('check_package.ps1', 'package_hash.ps1'):
        shutil.copyfile(ROOT/'scripts'/file, scripts/file)
    name = 'XCWB_V9_Complex.ms'
    original = next((ROOT/'runtime/installed').rglob(name))
    entry = hashlib.sha256(original.read_bytes()).hexdigest() + '  ' + name
    (tmp_path/'payload.sha256').write_bytes(entry.encode())
    if damaged:
        (tmp_path/name).write_bytes(b'damaged')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'RemoteSigned',
                             '-File', str(scripts/'check_package.ps1'), '-SourceOnly'],
                            capture_output=True, timeout=30)
    assert result.returncode != 0
    assert name.encode() in result.stderr
