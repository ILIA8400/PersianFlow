"""Local media to subtitles, with bounded memory and no cloud requests."""
import io
import wave

import av
import requests


def stamp(ms):
    seconds, frac = divmod(ms, 1000)
    minutes, sec = divmod(seconds, 60)
    return f'{minutes // 60:02}:{minutes % 60:02}:{sec:02},{frac:03}'


def audio_chunks(path):
    with av.open(str(path)) as container:
        resample = av.AudioResampler(format='s16', layout='mono', rate=16000)
        pending = bytearray()
        size = 30 * 32000
        for frame in container.decode(audio=0):
            for sample in resample.resample(frame):
                pending.extend(sample.to_ndarray().tobytes())
            while len(pending) >= size:
                yield pending[:size]
                del pending[:size]
        for sample in resample.resample(None):
            pending.extend(sample.to_ndarray().tobytes())
        if pending:
            yield pending


def translate_file(url, path, report, paused):
    if path.suffix.lower() in ('.srt', '.vtt'):
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError('SRT/VTT > 2 MB')
        response = requests.post(url + '/api/translate/subtitles', timeout=3600,
                                 json={'content': path.read_text(encoding='utf-8-sig'),
                                       'format': path.suffix[1:].lower()})
        response.raise_for_status()
        return response.json()['content']
    lines = []
    offset = 0
    for pcm in audio_chunks(path):
        if paused():
            raise InterruptedError
        report(stamp(offset))
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as stream:
            stream.setparams((1, 2, 16000, 0, 'NONE', 'NONE'))
            stream.writeframes(pcm)
        result = requests.post(url + '/api/transcribe', files={'file': ('audio.wav', buffer.getvalue())},
                               data={'translate': 'true'}, timeout=600)
        result.raise_for_status()
        for item in result.json()['segments']:
            start = stamp(offset + round(item['start'] * 1000))
            end = stamp(offset + round(item['end'] * 1000))
            lines.append(f"{len(lines)+1}\n{start} --> {end}\n{item['translation']}\n")
        offset += len(pcm) // 32
    if not lines:
        raise ValueError('No speech')
    return '\n'.join(lines)
