import asyncio
import os
import socket
import sys
import threading
import time
from pathlib import Path

import psutil
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ['HF_HUB_OFFLINE'] = '1'
from app.core.config import AppConfig
from app.server.main import create_app
from assets import ready

VERSION = '0.7.0'


class Activity:
    """Track HTTP and WebSocket lifetimes on the server loop, including audio."""
    def __init__(self, app):
        self.app = app
        self.active = 0
        self.last = time.monotonic()
        self.extension = 0

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            return await self.app(scope, receive, send)
        if dict(scope['headers']).get(b'origin', b'').startswith(b'chrome-extension://'):
            self.extension = time.monotonic()
        if scope['path'] in ('/api/health', '/api/models', '/desktop'):
            return await self.app(scope, receive, send)
        self.active += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1
            self.last = time.monotonic()

    async def idle(self, seconds=300):
        while True:
            await asyncio.sleep(10)
            if not self.active and time.monotonic() - self.last > seconds:
                self.app.state.registry.unload_all()
                self.app.state.asr_registry.get('whisper').unload()
                self.last = time.monotonic()


class Service:
    def __init__(self, data, prefs):
        self.models = data / 'models'
        cfg = self.config = AppConfig()
        cfg.default_engine = prefs.get('engine', 'nllb')
        cfg.nllb.model_path = str(self.models / 'nllb')
        cfg.nllb.tokenizer_fallback_repo = None
        cfg.asr.model_dir = str(self.models / 'whisper')
        cfg.asr.whisper_model = cfg.asr.model_dir
        cfg.cache.enabled = prefs.get('cache', True)
        cfg.cache.sqlite_path = str(data / 'translations.sqlite')
        battery = psutil.sensors_battery()
        eco = prefs.get('eco', False) or (battery and not battery.power_plugged)
        cfg.nllb.intra_threads = 1 if eco else min(4, max(1, (os.cpu_count() or 2) // 2))
        cfg.asr.cpu_threads = min(2, cfg.nllb.intra_threads)
        self.app = create_app(cfg)
        self.activity = Activity(self.app)

        @self.app.get('/desktop')
        def desktop():
            return {'persianflow': VERSION, **{m: ready(self.models / m, m) for m in ('whisper', 'nllb')}}

        self.server = None

    def start(self):
        for port in range(17870, 17874):
            sock = socket.socket()
            try:
                sock.bind(('127.0.0.1', port))
                break
            except OSError:
                sock.close()
        else:
            raise OSError('17870–17873 unavailable')
        self.url = f'http://127.0.0.1:{port}'
        self.server = uvicorn.Server(uvicorn.Config(self.activity, host='127.0.0.1', port=port,
                                                    log_config=None, access_log=False))

        async def run():
            task = asyncio.create_task(self.activity.idle())
            try:
                await self.server.serve(sockets=[sock])
            finally:
                task.cancel()
                sock.close()

        self.thread = threading.Thread(target=asyncio.run, args=(run(),), daemon=True)
        self.thread.start()

    def stop(self):
        if self.server:
            self.server.should_exit = True
            self.thread.join(timeout=4)
