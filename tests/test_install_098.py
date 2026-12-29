"""Installer compatibility checks. Never run install.ps1 or use a live NX profile."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
WINDOWS = pytest.mark.skipif(sys.platform != 'win32', reason='Windows PowerShell required')


def _run(file, *args):
    return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                           '-ExecutionPolicy', 'RemoteSigned', '-File', str(file), *args],
                          cwd=file.parent, capture_output=True, timeout=30)


def test_release_paths_and_retry_guard():
    data = (SCRIPTS/'install.ps1').read_text(encoding='utf-8-sig')
    assert "'XC_NX_098'" in data and "'XC_NX_098_'" in data
    assert 'NX 2412 - XCTOOL 0.9.8.lnk' in data
    assert "if($f -in 'NXBIN/ugraf.exe','NXBIN/libufun_cam.dll')" in data
    assert data.index('::GetVersionInfo($file)') < data.index('::ExtractToDirectory')
    guard = data[data.index('$retry='):data.index('::ExtractToDirectory')]
    assert '-Isolated -Destination' in guard and '-LiteralPath $receipt -PathType Leaf' in guard
    assert '$old.Manifest' in guard and '$old.Isolated' in guard
    assert 'Remove-Item' not in data[data.index('$retry='):]


@WINDOWS
@pytest.mark.parametrize('product,file_major,minor,allowed', [
    (2412, 2412, 1700, True), (2412, 2412, 1900, True), (0, 2412, 1700, True),
    (2412, 0, 1700, True), (0, 0, 0, True), (2406, 2406, 1700, False),
    (2412, 2506, 1700, False), (2506, 2412, 1700, False),
])
def test_version_guard_only(tmp_path, product, file_major, minor, allowed):
    data = (SCRIPTS/'install.ps1').read_text(encoding='utf-8-sig')
    helper = re.search(r'^function Assert-XcNxVersion\b.*?^}', data, re.M | re.S).group()
    script = tmp_path/'version_only.ps1'
    script.write_text(helper + '\n$info=[pscustomobject]@{'
                      f'ProductMajorPart={product};FileMajorPart={file_major};FileMinorPart={minor}'
                      '}\nAssert-XcNxVersion $info "fixture.exe"\n', encoding='utf-8-sig')
    result = _run(script)
    assert (result.returncode == 0) is allowed, result.stderr
    if not allowed:
        assert b'fixture.exe' in result.stderr


@pytest.fixture
def profile(tmp_path):
    if not str(tmp_path).isascii():
        pytest.skip('Menu DLL path must be ASCII. Set pytest --basetemp to a short ASCII path.')
    script = tmp_path/'scripts'/'register.ps1'
    script.parent.mkdir()
    shutil.copyfile(SCRIPTS/script.name, script)
    dist = tmp_path/'dist'/'v0523'
    dist.mkdir(parents=True)
    for filename in ('XCtoolWorkbench.dll', 'XCToolAuto.py'):
        (dist/filename).touch()
    user = tmp_path/'mock_profile'
    menu = user/'startup'/'xcwb_portable.men'
    menu.parent.mkdir(parents=True)
    menu.write_text('! XCTOOL Portable v0.9.7\n'
                    '    BUTTON XCWB_PORTABLE_OPEN\n    LABEL 工作台\n    ACTIONS C:/old/panel.dll\n'
                    '    BUTTON XCWB_PORTABLE_AUTO\n    ACTIONS C:/old/auto.py\n'
                    '    BUTTON SHOP_LOCAL\n    ACTIONS C:/shop/local.py\n', encoding='gbk')
    ribbon = user/'application'/'profiles'/'UG_APP_MODELING'/'xcwb_portable.rtb'
    ribbon.parent.mkdir(parents=True)
    ribbon.write_text('! XCTOOL Portable v0.9.7\nBEGIN_GROUP XCWB_PortableLaunch\n'
                      '    BUTTON XCWB_PORTABLE_OPEN\n    BUTTON XCWB_PORTABLE_AUTO\n'
                      '    BUTTON SHOP_LOCAL\nEND_GROUP\n', encoding='gbk')
    return script, user, menu, ribbon, dist


@WINDOWS
def test_migrate_097_and_repeat_without_losing_local_buttons(profile):
    script, user, menu, ribbon, dist = profile
    for _ in range(2):
        result = _run(script, '-NxUserDir', str(user))
        assert result.returncode == 0, result.stderr
        for path in (menu, ribbon):
            data = path.read_text(encoding='gbk')
            assert data.startswith('! XCTOOL Portable v0.9.8\n')
            assert data.count('BUTTON SHOP_LOCAL') == 1
        text = menu.read_text(encoding='gbk')
        assert 'C:/old/' not in text and 'ACTIONS C:/shop/local.py' in text
        for filename in ('XCtoolWorkbench.dll', 'XCToolAuto.py'):
            assert 'ACTIONS ' + (dist/filename).as_posix() in text


@WINDOWS
@pytest.mark.parametrize('case', ['uninstall', 'unknown_layout', 'foreign_header'])
def test_reject_before_writing_profile(profile, case):
    script, user, menu, ribbon, _ = profile
    args = ['-NxUserDir', str(user)]
    if case == 'uninstall':
        args.append('-Uninstall')
    elif case == 'unknown_layout':
        ribbon.write_bytes(b'! XCTOOL Portable v0.9.7\r\nCUSTOM\r\n')
    else:
        ribbon.write_bytes(b'! Another plugin\r\n')
    before = {p: p.read_bytes() for p in (menu, ribbon)}
    result = _run(script, *args)
    assert result.returncode != 0
    assert {p: p.read_bytes() for p in user.rglob('*') if p.is_file()} == before
