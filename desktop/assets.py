"""Pinned model files used by both the offline builder and desktop installer."""
import hashlib
import shutil
import time
from pathlib import Path

import requests

CT2 = 'mydubber-org/nllb-200-distilled-600M-ct2-int8/resolve/9e63a771e9ec358ef812d2ea149d97e16d5f8cee'
TOK = 'facebook/nllb-200-distilled-600M/resolve/f8d333a098d19b4fd9a8b18f94170487ad3f821d'
ASR = 'Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c'
FILES = {
    'nllb': {
        'config.json': (CT2, '72901FBD8ABD89FB5CF4A388F26FC681F5C4C58A1E1A88B30B879F107270E7EE'),
        'shared_vocabulary.json': (CT2, '768AA4170693765CB4C62FC485EA4FD954CD3E5A44BC645D11D83F41F2393776'),
        'LICENSE': (CT2, '41003D4A74749C0220E33DD415042164B5A1093ED401F36277234F772D22D3D0'),
        'sentencepiece.bpe.model': (CT2, '14BB8DFB35C0FFDEA7BC01E56CEA38B9E3D5EFCDCB9C251D6B40538E1AAB555A'),
        'tokenizer.json': (TOK, 'E316B82DE11D0F951F370943B3C438311629547285129B0B81DADABD01BCA665'),
        'tokenizer_config.json': (TOK, 'D1AA8C3697D3E35674F97B5B7E9C99D22B010F528E80140257D97316BE90D044'),
        'special_tokens_map.json': (TOK, '992BD4ED610D644D6823081937BCC91BB8878DD556CEA4AE5327F2480361330E'),
        'model.bin': (CT2, '2DD4860E679616FF223F46B7D8262D816996A7F25AEA0ADC39836131B1EF8558'),
    },
    'whisper': {
        'config.json': (ASR, 'F3BC3821E9FC76A27BAE538E11AE5B677DCDD352B4600429CE7951D398569AEB'),
        'tokenizer.json': (ASR, '929C5252409436DCE1B38A75D1ABBCB5E132D170D8E324E4E04ED915FA2D22DF'),
        'vocabulary.txt': (ASR, 'FF77588746D3A2595D32AB5B69FFD7B95CE2441AC57533CB66FC3EB575A115CF'),
        'model.bin': (ASR, '2A166925539A16005F14FF328359F9B9ADB9DC4FB631BB3B227526862E93E2EF'),
    },
}


def valid(path, digest):
    if not path.is_file():
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest().upper() == digest.upper()


def ready(directory, model):
    return all((directory / name).is_file() for name in FILES[model])


def download(url, dest, digest, report, paused):
    part = dest.with_name(dest.name + '.part')
    for attempt in range(4):
        if paused():
            raise InterruptedError
        offset = part.stat().st_size if part.exists() else 0
        try:
            headers = {'Accept-Encoding': 'identity'}
            if offset:
                headers['Range'] = f'bytes={offset}-'
            with requests.get(url, stream=True, timeout=(10, 30), headers=headers) as res:
                if res.status_code == 416:
                    part.unlink(missing_ok=True)
                    continue
                res.raise_for_status()
                if res.status_code != 206:
                    offset = 0
                length = int(res.headers.get('Content-Length', 0))
                if length > shutil.disk_usage(dest.parent).free:
                    raise OSError('Insufficient disk space')
                start = time.monotonic()
                with part.open('ab' if offset else 'wb') as out:
                    for chunk in res.iter_content(512 * 1024):
                        if paused():
                            raise InterruptedError
                        out.write(chunk)
                        mb = out.tell() / 1e6
                        speed = (out.tell() - offset) / 1e6 / max(.1, time.monotonic() - start)
                        report(f'{dest.name}   {mb:.1f} / {(offset + length)/1e6:.1f} MB    {speed:.1f} MB/s')
            if valid(part, digest):
                part.replace(dest)
                return
            part.unlink(missing_ok=True)
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    raise ValueError(f'Checksum mismatch: {dest.name}')


def install(directory, model, sources=(), report=print, paused=lambda: False):
    sources = tuple(sources)
    directory.mkdir(parents=True, exist_ok=True)
    for name, (repo, digest) in FILES[model].items():
        dest = directory / name
        if paused():
            raise InterruptedError
        if valid(dest, digest):
            continue
        for source in sources:
            candidate = Path(source) / name
            if valid(candidate, digest):
                temp = directory / (name + '.copy')
                shutil.copyfile(candidate, temp)
                temp.replace(dest)
                break
        else:
            download(f'https://huggingface.co/{repo}/{name}', dest, digest, report, paused)
