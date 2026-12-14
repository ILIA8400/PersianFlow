"""Build from a clean Windows x64 virtual environment containing desktop/requirements.txt."""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image
from assets import FILES, download, install, valid

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build'
APP = BUILD / 'app'
DIST = ROOT / 'dist'


def copy(source, dest, *exclude):
    shutil.copytree(source, dest, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', *exclude))


def stage():
    if sys.prefix == sys.base_prefix or sys.platform != 'win32':
        raise RuntimeError('Use a clean Windows virtual environment')
    if APP.exists():
        shutil.rmtree(APP)
    runtime = APP / 'runtime'
    base = Path(sys.base_prefix)
    copy(base / 'Lib', runtime / 'Lib', 'site-packages', 'test', 'idlelib', 'ensurepip')
    copy(base / 'DLLs', runtime / 'DLLs')
    if (base / 'tcl').exists():
        copy(base / 'tcl', runtime / 'tcl')
    for path in [*base.glob('*.dll'), base / 'pythonw.exe', base / 'python.exe', base / 'LICENSE.txt']:
        shutil.copy2(path, runtime)
    copy(Path(sys.prefix) / 'Lib/site-packages', runtime / 'Lib/site-packages', 'pip', 'pip-*.dist-info')
    copy(ROOT / 'backend/app', APP / 'backend/app')
    subprocess.run([sys.executable, 'extension/tools/make_icons.py'], check=True)
    copy(ROOT / 'extension', APP / 'extension', 'tests', 'tools', '*.md', '.gitkeep')
    copy(ROOT / 'desktop', APP / 'desktop', 'build.py', '*.iss', '*.cs', 'tests')
    Image.open(APP / 'extension/icons/icon128.png').save(BUILD / 'icon.ico')
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([compiler, '/nologo', '/target:winexe', r'/win32icon:build\icon.ico',
                    r'/out:build\app\PersianFlow.exe', r'desktop\launcher.cs'], check=True)
    shutil.make_archive(str(DIST / 'PersianFlow-Extension'), 'zip', APP / 'extension')


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument('--iscc', default='ISCC.exe')
    parser.add_argument('--stage-only', action='store_true')
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    DIST.mkdir(exist_ok=True)
    stage()
    if args.stage_only:
        return
    lang = BUILD / 'Farsi.isl'
    digest = '9d8c569388478d71702ac9e17461f24f1842b9ac1ee6cc146ba6d14964e66520'
    if not valid(lang, digest):
        download('https://raw.githubusercontent.com/jrsoftware/issrc/2e0e2d7abff09c81de67daf4c2dcba10c5ff32ab/Files/Languages/Unofficial/Farsi.isl',
                 lang, digest, print, lambda: False)
    subprocess.run([args.iscc, '/Q', 'desktop/setup.iss'], check=True)
    if args.offline:
        for name in FILES:
            install(BUILD / 'models' / name, name)
        subprocess.run([args.iscc, '/Q', '/DOffline', 'desktop/setup.iss'], check=True)
    marker = APP / 'portable.flag'
    marker.touch()
    try:
        shutil.make_archive(str(DIST / 'PersianFlow-Portable'), 'zip', APP)
    finally:
        marker.unlink()


if __name__ == '__main__':
    main()
