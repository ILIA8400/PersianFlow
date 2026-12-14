"""Run against staged app with preinstalled models and an English speech fixture."""
import sys
import time
from pathlib import Path

import requests

build = Path(__file__).resolve().parents[2] / 'build'
sys.path.insert(0, str(build / 'app/desktop'))
from main import Desktop, TkinterDnD
from media import translate_file

root = TkinterDnD.Tk()
desktop = Desktop(root, build)
try:
    root.update()
    for _ in range(100):
        if desktop.service.server.started:
            break
        time.sleep(.05)
    url = desktop.service.url
    assert requests.get(url+'/desktop', timeout=5).json()['whisper']
    result = requests.post(url+'/api/translate', json={'text':'Hello world'}, timeout=120).json()
    assert 'سلام' in result['translation'], result
    sample = build / 'sample.srt'
    sample.write_text('1\n00:00:01,000 --> 00:00:04,500\nHello world\n', 'utf-8')
    for source in [sample, Path(sys.argv[1])]:
        text = translate_file(url, source, print, lambda:False)
        print(ascii(text[:150]))
        assert ' --> ' in text and any('آ' <= c <= 'ی' for c in text)
    print('Desktop, model, SRT and speech passed')
finally:
    desktop.quit()
    root.destroy()
