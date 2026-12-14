"""Exercise the user-facing offline installer and launcher in a disposable directory."""
import os
import subprocess
import tempfile
import time
from pathlib import Path

import psutil
import requests

root = Path(__file__).resolve().parents[2]
installer = root / 'dist/PersianFlow-Offline.exe'


def processes(folder):
    return [p for p in psutil.process_iter(['exe']) if p.info['exe'] and
            Path(p.info['exe']) == folder / 'runtime/pythonw.exe']


def verify(folder):
    subprocess.run([installer, '/PORTABLE=1', '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES',
                    '/LANG=fa', '/DIR=' + str(folder)], check=True, timeout=300)
    assert (folder / 'portable.flag').exists()
    assert (folder / 'data/models/whisper/model.bin').stat().st_size > 100000000
    assert (folder / 'extension/fonts/Vazirmatn-Regular.woff2').read_bytes().startswith(b'wOF2')
    exe = folder / 'PersianFlow.exe'
    subprocess.run([exe, '--tray'], check=True)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        for proc in processes(folder):
            for conn in proc.net_connections(kind='tcp'):
                if conn.status == psutil.CONN_LISTEN and conn.laddr.ip == '127.0.0.1':
                    url = 'http://127.0.0.1:' + str(conn.laddr.port)
                    result = requests.post(url+'/api/translate', json={'text':'Hello world'}, timeout=120)
                    assert 'سلام' in result.json()['translation'], result.status_code
                    subprocess.run([exe], check=True)
                    time.sleep(8)
                    assert len(processes(folder)) == 1
                    print('Offline installation, launcher, real translation and single instance passed')
                    return
        time.sleep(.25)
    raise TimeoutError('Desktop did not start')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='PF test ', dir=root / 'build') as tmp:
        folder = Path(tmp)
        try:
            verify(folder)
        finally:
            for proc in processes(folder):
                proc.terminate()
                proc.wait(10)
