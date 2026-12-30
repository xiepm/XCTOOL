from pathlib import Path
import hashlib
ROOT = Path(__file__).resolve().parents[1]
PATTERNS = ['src/*.py', 'src/*.json', 'schemas/*.json', 'bin/XCtoolWorkbench.dll', 'runtime/xc/*.py',
    'runtime/xc/validation/*.py','runtime/xc/Application/dlxs/*.dlx','runtime/xc/Application/templates/*.prt',
    'runtime/xc/reference/**/*','runtime/installed/**/*','runtime/p08/**/*.py',
    'runtime/xc/workbench/XCWB_supplements/**/*','runtime/xc/workbench/XCWB_dedicated/**/*',
    'runtime/xc/workbench/XCWB_pilotpacks/**/*','runtime/xc/reports/xc534_native_templates.json',
    'runtime/xc/reports/ms_frame_template_native_20261126.json',
    'examples/PROFILES_XC_RELIEF_TEST.prt','examples/THREAD_XC_RELIEF_TEST.prt',
    'examples/CONTROL.prt','examples/PROFILES.prt','examples/THREAD.prt','examples/SLOTS.prt','examples/FREEFORM.prt','docs/XCTOOL_GUIDE.html','docs/xc061/*.png','docs/xc062/*.png','docs/xc063/*.png','docs/xc063/*.html','docs/xc064/*.png','docs/xc065/*.png','docs/xc065/*.html',
    'examples/XC067_REAR.prt','examples/quick/*.step','examples/regions/*.step','docs/xc066/*.html','docs/xc066/*.png','reproductions/win64/*.whl','reproductions/win64/embed.zip',
    'scripts/*.py','scripts/register.ps1','scripts/check_package.ps1','scripts/package_hash.ps1','Check.cmd',
    'Install.cmd','Uninstall.cmd','scripts/install.ps1','docs/RESOURCES.html','docs/INTERSECTIONS.md','docs/PROCESS_REVIEW.md','docs/ROADMAP_011.md','docs/PARAMETER_SOURCES.md','docs/PARAMETER_CATALOG.html','docs/xc092/*.jpg']
def payload():
    return sorted({p.relative_to(ROOT).as_posix() for pattern in PATTERNS for p in ROOT.glob(pattern)
                   if p.is_file() and '__pycache__' not in p.parts})
if __name__ == '__main__':
    from resource_catalog import write_catalog
    write_catalog()
    files = payload()
    with (ROOT/'payload.sha256').open('w', encoding='utf8', newline='\n') as out:
        for name in files:
            out.write(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()+'  '+name+'\n')
    print(len(files), 'files in payload.')
