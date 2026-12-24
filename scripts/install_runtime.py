"""Expand pinned wheels into the private interpreter. No pip, no network."""
import hashlib
import sys
import zipfile
import shutil
from pathlib import Path, PurePosixPath


SOURCE_ONLY = {'Install.cmd', 'Uninstall.cmd', 'scripts/install.ps1'}


def verified_files(root):
    files = {}
    for line in (root / 'payload.sha256').read_text('utf8').splitlines():
        digest, name = line.split('  ', 1)
        path = (root / name).resolve()
        if not path.is_relative_to(root) or name in files or not path.is_file():
            raise ValueError('Invalid or missing payload file ' + name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Re-extract the complete archive. Checksum mismatch ' + name)
        files[name] = path
    return files


def install(root, dest):
    files = verified_files(root)
    site = dest / 'runtime/python/Lib/site-packages'
    site.mkdir(parents=True, exist_ok=True)
    for name, path in files.items():
        if name in SOURCE_ONLY:
            continue
        if name.startswith('reproductions/'):
            if not name.endswith('.whl'):
                continue
            print('Expanding', path.name, flush=True)
            with zipfile.ZipFile(path) as archive:
                for entry in archive.infolist():
                    if entry.is_dir():
                        continue
                    parts = PurePosixPath(entry.filename).parts
                    if parts[0].endswith('.data'):
                        if parts[1] not in ('purelib', 'platlib'):
                            continue
                        parts = parts[2:]
                    target = site.joinpath(*parts).resolve()
                    if not target.is_relative_to(site):
                        raise ValueError(entry.filename)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as stream, target.open('xb') as dst:
                        shutil.copyfileobj(stream, dst)
            continue
        target = dest / name
        if name.startswith(('src/', 'bin/')):
            target = dest / 'dist/v0523' / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    (dest / 'runtime/python/python311._pth').write_text(
        'python311.zip\n.\nLib/site-packages\n../../dist/v0523\n../xc\n../../scripts\n', 'ascii')
    shutil.copyfile(root / 'payload.sha256', dest / 'payload.sha256')


if __name__ == '__main__':
    install(*(Path(x).resolve() for x in sys.argv[1:]))
