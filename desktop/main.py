"""PersianFlow Windows desktop and tray entry point."""
import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
import winreg
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import psutil
import pystray
import requests
from packaging.version import Version
from PIL import Image
from tkinterdnd2 import DND_FILES, TkinterDnD

from assets import download, install, ready
from media import translate_file
from service import ROOT, VERSION, Service

PORTABLE = (ROOT / 'portable.flag').exists()
DATA = ROOT / 'data' if PORTABLE else Path(os.environ['LOCALAPPDATA']) / 'PersianFlow'
RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'
RELEASES = 'https://github.com/ILIA8400/PersianFlow/releases'
EXE = ROOT / 'PersianFlow.exe'


def preferences(path):
    try:
        raw = json.loads(path.read_text('utf-8'))
        if isinstance(raw, dict):
            return {k: v for k, v in raw.items() if
                    (k in ('dark', 'english', 'cache', 'eco', 'updates') and isinstance(v, bool)) or
                    (k == 'engine' and v in ('nllb', 'ollama'))}
    except (ValueError, OSError):
        pass
    return {}


class Desktop:
    def __init__(self, root, data):
        self.root, self.data = root, data
        self.prefs = preferences(data / 'settings.json')
        self.jobs = queue.SimpleQueue()
        self.cancel = threading.Event()
        self.busy = False
        self.service = Service(data, self.prefs)
        self.service.start()
        self.process = psutil.Process()
        self.notice = tk.StringVar()
        self.stats = tk.StringVar()
        self.status = tk.StringVar()
        self.last_restart = 0
        root.title('PersianFlow')
        root.geometry('620x565')
        root.minsize(570, 540)
        root.protocol('WM_DELETE_WINDOW', root.withdraw)
        root.drop_target_register(DND_FILES)
        root.dnd_bind('<<Drop>>', lambda ev: self.file(root.tk.splitlist(ev.data)[0]))
        icon = ROOT / 'extension/icons/icon128.png'
        self.image = tk.PhotoImage(file=icon)
        root.iconphoto(True, self.image)
        self.draw()
        item = pystray.MenuItem
        self.tray = pystray.Icon('PersianFlow', Image.open(icon), 'PersianFlow', pystray.Menu(
            item('PersianFlow', lambda: self.jobs.put(self.show), default=True),
            item(self.t('راه‌اندازی دوباره', 'Restart'), lambda: self.jobs.put(self.restart)),
            item(self.t('خروج', 'Exit'), lambda: self.jobs.put(self.quit))))
        self.tray.run_detached()
        self.tick()
        self.refresh()
        if '--tray' in sys.argv:
            root.withdraw()
        elif not ready(self.service.models / 'nllb', 'nllb') and not (data / 'settings.json').exists():
            self.tabs.select(1)
            self.notice.set(self.t('برای شروع، مدل سریع را دریافت کنید یا حالت ابری را در افزونه انتخاب کنید.',
                                   'Download the fast model or choose cloud translation in the extension.'))
        if self.prefs.get('updates'):
            self.update_check(silent=True)

    def t(self, fa, en):
        return en if self.prefs.get('english') else fa

    def draw(self):
        for child in self.root.winfo_children():
            child.destroy()
        t = self.t
        bg, panel, text, accent = (('#101928', '#19273d', '#f3f8ff', '#60e7d0') if self.prefs.get('dark', True)
                                    else ('#eff4fa', '#ffffff', '#13253b', '#05675d'))
        self.root.configure(bg=bg)
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('.', font=('Segoe UI', 11), background=panel, foreground=text, borderwidth=0)
        style.configure('TNotebook', background=bg)
        style.configure('TNotebook.Tab', padding=(16, 10), background=bg)
        style.map('TNotebook.Tab', background=[('selected', panel)], foreground=[('selected', accent)])
        style.configure('TButton', background='#175e68', foreground='white', padding=(14, 8))
        style.map('TButton', background=[('active', '#227987')])
        style.map('TCheckbutton', background=[('active', panel)])
        tk.Label(self.root, text='PersianFlow   /   '+VERSION, bg=bg, fg=accent,
                 font=('Segoe UI', 17, 'bold')).pack(pady=12)
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill='both', expand=True, padx=18)
        home, models, files, settings, help_page = [ttk.Frame(self.tabs, padding=12) for _ in range(5)]
        for page, label in zip((home, models, files, settings, help_page),
                               (t('خانه','Home'), t('مدل‌ها','Models'), t('فایل','Files'),
                                t('تنظیمات','Settings'), t('راهنما','Help'))):
            self.tabs.add(page, text=label)

        def label(page, value):
            ttk.Label(page, text=value, wraplength=500, justify='center').pack(pady=6)

        def row(page, *actions):
            frame = ttk.Frame(page)
            frame.pack(pady=6)
            for title, action in actions:
                ttk.Button(frame, text=title, command=action).pack(side='left', padx=4)

        ttk.Label(home, textvariable=self.status, foreground=accent, justify='center',
                  font=('Segoe UI', 13, 'bold')).pack(pady=16)
        ttk.Label(home, textvariable=self.stats).pack(pady=6)
        row(home, (t('باز کردن یوتیوب','Open YouTube'), lambda: webbrowser.open('https://www.youtube.com')),
            (t('تست ترجمه','Test translation'), self.test))
        row(home, (t('نصب افزونه','Install extension'), lambda: self.tabs.select(help_page)),
            (t('راه‌اندازی دوباره','Restart'), self.restart), (t('خروج','Exit'), self.quit))
        label(home, t('با بستن پنجره، برنامه کنار ساعت ویندوز فعال می‌ماند.', 'Closing the window keeps PersianFlow in the tray.'))
        for model, title in [('nllb', t('ترجمه سریع','Fast translation')+' · NLLB · 654 MB'),
                             ('whisper', t('تشخیص گفتار','Speech recognition')+' · Whisper · 148 MB')]:
            label(models, title)
            row(models, (t('دریافت یا تعمیر','Download / repair'), lambda m=model: self.model(m)),
                (t('از پوشه','Import folder'), lambda m=model: self.import_model(m)))
        label(models, 'TranslateGemma 4B  ·  Ollama  ·  3.3 GB')
        row(models, (t('دریافت مدل','Get model'), self.ollama),
            (t('توقف دانلود','Pause download'), self.cancel.set))
        label(models, t('برای ادامه دانلود، دوباره «دریافت» را بزنید. مجوز NLLB غیرتجاری است.',
                        'Click Download again to resume. NLLB is licensed for non-commercial use.'))
        label(files, t('فایل را روی این پنجره بکشید یا آن را انتخاب کنید.', 'Drop a file on this window or select it below.'))
        label(files, 'SRT  ·  VTT  ·  MP4  ·  MKV  ·  WebM  ·  WAV  ·  MP3')
        label(files, t('برای صدا و ویدیو، ابتدا مدل تشخیص گفتار را دریافت کنید.', 'Install Whisper before translating audio or video.'))
        row(files, (t('انتخاب فایل','Choose file'), lambda: self.file(filedialog.askopenfilename())),
            (t('توقف پردازش رسانه','Stop media job'), self.cancel.set))
        label(files, t('ترجمه فایل روی همین دستگاه انجام می‌شود.', 'File translation stays on this device.'))
        self.flags = {}
        for key, title in [('dark', t('حالت تاریک','Dark theme')), ('english','English'),
                           ('eco', t('مصرف کم پردازنده','Low CPU usage')), ('cache', t('ذخیره ترجمه روی دیسک','Save translations on disk')),
                           ('updates', t('بررسی نسخه جدید هنگام اجرا','Check for updates on startup')),
                           ('ollama', t('استفاده از ترجمه با کیفیت بالا (Ollama)','Use Ollama by default'))]:
            default = self.prefs.get('engine') == 'ollama' if key == 'ollama' else key in ('dark','cache')
            self.flags[key] = tk.BooleanVar(value=self.prefs.get(key, default))
            ttk.Checkbutton(settings, text=title, variable=self.flags[key]).pack(pady=2)
        if not PORTABLE and EXE.exists():
            self.startup = tk.BooleanVar(value=self.autostart())
            ttk.Checkbutton(settings, text=t('اجرا با ویندوز','Start with Windows'), variable=self.startup).pack()
        row(settings, (t('ذخیره و اجرا','Apply'), self.apply), (t('پاک کردن کش','Clear cache'), self.clear_cache),
            (t('به‌روزرسانی','Updates'), self.update_check))
        row(settings, (t('پشتیبان تنظیمات','Back up settings'), self.backup), (t('بازیابی','Restore'), self.restore))
        label(help_page, t('۱. پوشه افزونه را باز کنید و مسیر آن را کپی کنید.', '1. Open the extension folder and copy its path.'))
        row(help_page, (t('پوشه افزونه','Extension folder'), lambda: os.startfile(ROOT/'extension')))
        label(help_page, t('۲. در مرورگر وارد مدیریت افزونه‌ها شوید. برای کپی آدرس، مرورگر را انتخاب کنید.',
                           '2. Click a browser to copy its extensions address. Paste it into the address bar.'))
        row(help_page, *((browser, lambda b=browser: self.copy(b.lower()+'://extensions/')) for browser in ['Chrome','Edge','Brave','Opera']))
        label(help_page, t('۳. Developer mode را روشن کنید و با Load unpacked پوشه extension را انتخاب کنید. تب یوتیوب را تازه کنید.',
                           '3. Enable Developer mode, choose Load unpacked and select the extension folder. Reload YouTube.'))
        label(help_page, t('برای روشن یا خاموش کردن از دکمه «فا» یا Alt+Shift+P استفاده کنید.', 'Toggle subtitles with the فا button or Alt+Shift+P.'))
        row(help_page, (t('ویدیوی آزمایشی','Test video'), lambda: webbrowser.open('https://www.youtube.com/watch?v=kYB8IZa5AuE')),
            (t('بررسی و تعمیر مدل','Check & repair model'), lambda: self.model('nllb')))
        tk.Label(self.root, textvariable=self.notice, wraplength=555, height=3, bg=bg, fg=accent,
                 font=('Segoe UI', 10)).pack(pady=4)

    def copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.notice.set(self.t('کپی شد','Copied') + '   ' + text)

    def show(self):
        self.root.deiconify()
        self.root.lift()

    def tick(self):
        while not self.jobs.empty():
            self.jobs.get_nowait()()
            if not self.root.winfo_exists():
                return
        self.root.after(120, self.tick)

    def refresh(self):
        srv = self.service
        if not srv.thread.is_alive() and time.monotonic() - self.last_restart > 15:
            self.last_restart = time.monotonic()
            srv.start()
        active = srv.server.started and srv.thread.is_alive()
        model = 'Ollama' if srv.config.default_engine == 'ollama' else 'NLLB '+('✓' if ready(srv.models/'nllb','nllb') else '—')
        audio = 'Whisper '+('✓' if ready(srv.models/'whisper','whisper') else '—')
        recent = srv.activity.extension and time.monotonic() - srv.activity.extension < 60
        self.status.set((self.t('سرویس فعال','Service running') if active else self.t('در حال اتصال','Connecting')) +
                        f'   ·   {model}   ·   {audio}\n' + (self.t('افزونه متصل است','Extension connected') if recent else
                                                           self.t('برای بررسی اتصال، افزونه را باز کنید','Open the extension to check connection')))
        self.stats.set(f'RAM   {self.process.memory_info().rss/1048576:.0f} MB    ·    CPU   {self.process.cpu_percent()/max(1,os.cpu_count() or 1):.1f}%    ·    {srv.config.nllb.intra_threads} threads')
        self.root.after(2000, self.refresh)

    def report(self, text):
        self.jobs.put(lambda: self.notice.set(text))

    def run(self, action):
        if self.busy:
            return
        self.busy = True
        self.cancel.clear()
        self.notice.set(self.t('در حال پردازش…','Working…'))

        def work():
            try:
                self.report(action() or self.t('انجام شد','Done'))
            except InterruptedError:
                self.report(self.t('متوقف شد','Stopped'))
            except Exception as exc:
                self.report(type(exc).__name__+' · '+self.t('مدل، فضای دیسک و اتصال را بررسی کنید و دوباره تلاش کنید.',
                                                         'Check the model, disk space and connection, then retry.'))
            finally:
                self.jobs.put(lambda: setattr(self, 'busy', False))
        threading.Thread(target=work, daemon=True).start()

    def model(self, name, folders=()):
        self.run(lambda: install(self.service.models/name, name, folders, self.report, self.cancel.is_set))

    def import_model(self, name):
        folder = filedialog.askdirectory()
        if folder:
            self.model(name, [folder])

    def ollama(self):
        if not shutil.which('ollama'):
            webbrowser.open('https://ollama.com/download/windows')
            return
        self.run(lambda: subprocess.check_call(['ollama','pull','translategemma:4b'], creationflags=subprocess.CREATE_NO_WINDOW))

    def test(self):
        def check():
            result = requests.post(self.service.url+'/api/translate', json={'text':'Welcome to PersianFlow!'}, timeout=300)
            result.raise_for_status()
            return result.json()['translation']
        self.run(check)

    def file(self, name):
        if not name or self.busy:
            return
        source = Path(name)
        suffix = '.vtt' if source.suffix.lower() == '.vtt' else '.srt'
        dest = filedialog.asksaveasfilename(initialfile=source.stem+'.fa'+suffix, defaultextension=suffix)
        if not dest or Path(dest).resolve() == source.resolve():
            return

        def convert():
            content = translate_file(self.service.url, source, self.report, self.cancel.is_set)
            Path(dest).write_text(content, 'utf-8-sig')
            return dest
        self.run(convert)

    def autostart(self, enabled=None):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            if enabled:
                winreg.SetValueEx(key, 'PersianFlow', 0, winreg.REG_SZ, f'"{EXE}" --tray')
            try:
                if enabled is False:
                    winreg.DeleteValue(key, 'PersianFlow')
                    return False
                return str(EXE).lower() in winreg.QueryValueEx(key,'PersianFlow')[0].lower()
            except FileNotFoundError:
                return False

    def apply(self):
        if self.busy or self.service.activity.active:
            self.notice.set(self.t('پس از پایان ترجمه دوباره تلاش کنید.', 'Retry after translation finishes.'))
            return
        self.prefs = {k:v.get() for k,v in self.flags.items()}
        self.prefs['engine'] = 'ollama' if self.prefs.pop('ollama') else 'nllb'
        if hasattr(self,'startup'):
            self.autostart(self.startup.get())
        (self.data/'settings.json').write_text(json.dumps(self.prefs), 'utf-8')
        self.restart()
        self.draw()

    def backup(self):
        path = filedialog.asksaveasfilename(initialfile='PersianFlow.json', defaultextension='.json')
        if path:
            Path(path).write_text(json.dumps(self.prefs), 'utf-8')

    def restore(self):
        path = filedialog.askopenfilename(filetypes=[('Settings','*.json')])
        if path and preferences(Path(path)):
            self.prefs = preferences(Path(path))
            self.draw()
            self.apply()

    def clear_cache(self):
        if self.busy or self.service.activity.active:
            return
        if messagebox.askyesno('PersianFlow', self.t('ترجمه‌های ذخیره شده پاک شوند؟','Delete saved translations?')):
            cache = self.service.app.state.persistent_cache
            if cache is not None:
                cache.clear()
            else:
                (self.data/'translations.sqlite').unlink(missing_ok=True)
            self.restart()

    def update_check(self, silent=False):
        def check():
            res = requests.get('https://api.github.com/repos/ILIA8400/PersianFlow/releases/latest', timeout=15)
            if res.status_code == 404 or (res.ok and Version(res.json()['tag_name']) <= Version(VERSION)):
                return 'PersianFlow '+VERSION if silent else self.t('نسخه جدیدتری منتشر نشده است.', 'No newer release available.')
            res.raise_for_status()
            release = res.json()
            asset = next((a for a in release['assets'] if a['name']=='PersianFlow-Setup.exe'), None)
            self.jobs.put(lambda: self.offer_update(release, asset))
        self.run(check)

    def offer_update(self, release, asset):
        if not messagebox.askyesno('PersianFlow '+release['tag_name'], str(release['body'] or '')[:450]+'\n'+self.t('به‌روزرسانی شود؟','Update now?')):
            return
        if PORTABLE or not asset or not (asset.get('digest') or '').startswith('sha256:'):
            webbrowser.open(RELEASES)
            return
        def fetch():
            dest = self.data / 'PersianFlow-Setup.exe'
            download(asset['browser_download_url'], dest, asset['digest'][7:], self.report, self.cancel.is_set)
            self.jobs.put(lambda: self.quit(dest))
        self.root.after(200, lambda: self.run(fetch))

    def restart(self):
        if self.busy:
            return
        self.service.stop()
        self.service = Service(self.data, self.prefs)
        self.service.start()

    def quit(self, installer=None):
        self.cancel.set()
        self.tray.stop()
        self.service.stop()
        self.root.quit()
        if installer:
            self.installer = installer


def main():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, 'Local\\PersianFlowDesktop')
    if ctypes.get_last_error() == 183:
        if DATA.exists():
            (DATA/'show.request').touch()
        hwnd = ctypes.windll.user32.FindWindowW(None, 'PersianFlow')
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        return
    DATA.mkdir(parents=True, exist_ok=True)
    root = TkinterDnD.Tk()
    reveal = DATA / 'show.request'
    def show_requested():
        if reveal.exists():
            reveal.unlink(missing_ok=True)
            app.show()
        root.after(600, show_requested)
    app = Desktop(root, DATA)
    root.after(600, show_requested)
    root.mainloop()
    root.destroy()
    kernel.CloseHandle(ctypes.c_void_p(mutex))
    if hasattr(app, 'installer'):
        os.startfile(app.installer)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, str(exc), 'PersianFlow', 16)
        raise
