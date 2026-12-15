/**
 * PersianFlow extension — popup logic.
 *
 * Talks to three sources of truth:
 *   - chrome.storage.sync  : user settings (this file is the only writer
 *     while the popup is open; content scripts react via storage.onChanged);
 *   - the local backend    : /api/health + /api/models (CORS allows the
 *     extension origin);
 *   - the content script   : chrome.tabs.sendMessage pf-get-status and
 *     live "pf-status" runtime messages for the current tab.
 *
 * When opened outside Chrome (file preview), a small in-memory mock keeps
 * the page renderable so the UI can be inspected without installing the
 * extension. The banner makes that state unmistakable.
 */
(function () {
  "use strict";

  var BASE_URL = "http://127.0.0.1:8000";
  var english = false;
  function t(fa, en) { return english ? en : fa; }
  function localize() {
    if (english) { $('language').textContent = 'فارسی'; return; }
    document.documentElement.lang = 'fa';
    document.documentElement.dir = 'rtl';
    const labels = {
      'Persian subtitles for YouTube':'زیرنویس فارسی یوتیوب', Status:'وضعیت', Backend:'برنامه', Engine:'موتور ترجمه', Page:'ویدیو',
      'Transcript and history':'متن، دانلود و تاریخچه', Copy:'کپی', 'Clear history':'پاک کردن تاریخچه',
      'Save video history locally':'ذخیره تاریخچه روی این دستگاه', 'Audio mode':'ترجمه از صدا', '— no captions needed':'بدون نیاز به زیرنویس',
      'Capture tab audio and transcribe it locally (faster-whisper), then show Persian live.':'صدای همین تب روی دستگاه شما به متن تبدیل می‌شود و ترجمه فارسی نمایش داده می‌شود.',
      Audio:'صدا', Off:'خاموش', Translation:'ترجمه', 'Server default':'خودکار', 'Cloud API':'ترجمه ابری',
      'Ollama (TranslateGemma 4B)':'کیفیت بالا · Ollama', 'NLLB-600M (INT8, fast)':'سریع و سبک · NLLB',
      Provider:'سرویس', 'Chat model ID':'شناسه مدل', 'API key · stored on this computer':'کلید API · ذخیره روی این رایانه',
      'Test sends “Hello!”. Save & use sends subtitles and transcripts to the selected provider. Charges may apply.':'آزمون، پیام Hello! را ارسال می‌کند. با ذخیره و فعال‌سازی، متن زیرنویس و گفتار به سرویس انتخابی ارسال می‌شود و ممکن است هزینه داشته باشد.',
      Test:'آزمون', 'Save & use':'ذخیره و فعال‌سازی', 'Delete key':'حذف کلید', Overlay:'نمایش', 'Persian only':'فقط فارسی',
      'Persian + YouTube CC':'فارسی همراه با CC یوتیوب',
      'English + Persian':'دوزبانه', 'Re-translate this video':'ترجمه دوباره ویدیو', Appearance:'ظاهر و زمان‌بندی',
      'Delay (ms)':'تأخیر (میلی‌ثانیه)', Font:'قلم', 'System UI':'پیش‌فرض سیستم', Vazirmatn:'وزیرمتن',
      'Font size':'اندازه قلم', 'Distance from edge':'فاصله از لبه', 'Background opacity':'تیرگی زمینه', Anchor:'موقعیت',
      'Bottom (above the control bar)':'پایین', Top:'بالا', Text:'متن', Background:'زمینه', 'Reset settings':'بازنشانی تنظیمات',
      'Open PersianFlow':'اجرای برنامه', 'Preview mode — running outside Chrome with sample data.':'پیش‌نمایش با اطلاعات نمونه'
    };
    const nodes = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (nodes.nextNode()) {
      const key = nodes.currentNode.nodeValue.trim().replace(/\s+/g,' ');
      if (Object.hasOwn(labels,key)) nodes.currentNode.nodeValue = labels[key] + ' ';
    }
    Object.assign(PHASE_TEXT, {starting:'شروع…', 'not-watch-page':'ویدیویی باز نیست', disabled:'غیرفعال', locating:'در جست‌وجوی پخش‌کننده',
      capturing:'خواندن زیرنویس', translating:'در حال ترجمه', 'live-capture':'نمایش زنده، CC را روشن کنید', ready:'آماده',
      'backend-down':'برنامه را باز کنید', error:'خطا در ترجمه', 'audio-running':'تشخیص گفتار', 'audio-error':'خطای تشخیص گفتار',
      'audio-connecting':'اتصال صدا', 'audio-starting':'شروع ضبط', 'audio-stopped':'توقف ضبط', 'audio-backpressure':'پردازش صدا با تأخیر'});
  }

  var $ = function (id) { return document.getElementById(id); };

  var settingsMod = window.PersianFlow ? window.PersianFlow.settings : null;

  // ------------------------------------------------------------------ //
  // environment: real chrome APIs or the preview mock                    //
  // ------------------------------------------------------------------ //
  function createPreviewEnvironment() {
    var store = {};
    Object.keys(settingsMod.DEFAULTS).forEach(function (key) {
      store[key] = settingsMod.DEFAULTS[key];
    });
    return {
      preview: true,
      storage: {
        get: function () { return Promise.resolve(Object.assign({}, store)); },
        set: function (patch) { Object.assign(store, patch || {}); return Promise.resolve(); }
      },
      health: {
        status: "ok",
        version: "1.0.0",
        default_engine: "nllb",
        engines: ["ollama", "nllb", "mock"]
      },
      models: {
        default_engine: "nllb",
        engines: [
          { name: "mock", description: "Offline test double", loaded: true, active_default: false },
          { name: "nllb", description: "NLLB-600M via CTranslate2 INT8 (light, ~1.4 GB RAM)", loaded: true, active_default: true },
          { name: "ollama", description: "TranslateGemma 4B served by Ollama (higher quality, ~8 GB RAM)", loaded: false, active_default: false }
        ]
      },
      tabStatus: {
        phase: "ready",
        strategy: "timedtext",
        cached: false,
        videoId: "dQw4w9WgXcQ",
        engine: "nllb",
        counts: { source: 412, translated: 412 },
        progress: null,
        error: null
      },
      audioMode: false,
      audioPhase: null,
      sendToTab: function () { return Promise.resolve(null); },
      sendToWorker: function () { return Promise.resolve(null); },
      watchRuntimeMessages: function () {}
    };
  }

  function createChromeEnvironment() {
    return {
      preview: false,
      storage: window.chrome ? chrome.storage.sync : null,
      sendToTab: function (message) {
        return new Promise(function (resolve) {
          chrome.tabs.query({ active: true, currentWindow: true }, function (tabs) {
            var tab = tabs && tabs[0];
            if (!tab || !tab.id) { resolve(null); return; }
            chrome.tabs.sendMessage(tab.id, message, function (response) {
              void chrome.runtime.lastError; // absent content script
              resolve(response || null);
            });
          });
        });
      },
      sendToWorker: function (message) {
        return new Promise(function (resolve) {
          try {
            chrome.runtime.sendMessage(message, function (response) {
              void chrome.runtime.lastError;
              resolve(response || null);
            });
          } catch (err) { resolve(null); }
        });
      },
      queryActiveTab: function () {
        return new Promise(function (resolve) {
          chrome.tabs.query({ active: true, currentWindow: true },
            function (tabs) {
              void chrome.runtime.lastError;
              resolve(tabs && tabs[0] ? tabs[0] : null);
            });
        });
      },
      audioSession: {
        get: function (cb) {
          chrome.storage.session.get(["pfAudioMode"], function (stored) {
            void chrome.runtime.lastError;
            cb((stored && stored.pfAudioMode) || {});
          });
        }
      },
      watchRuntimeMessages: function (handler) {
        chrome.runtime.onMessage.addListener(function (msg) {
          if (msg && msg.type === "pf-status") { handler(msg.payload); }
          if (msg && msg.type === "pf-audio-status" && msg.phase) {
            handler({ phase: "audio-" + msg.phase });
          }
        });
      }
    };
  }

  var env = null;

  // ------------------------------------------------------------------ //
  // backend polling                                                     //
  // ------------------------------------------------------------------ //
  function fetchJson(url) {
    return fetch(url).then(function (res) {
      if (!res.ok) { throw new Error("HTTP " + res.status); }
      return res.json();
    });
  }

  function refreshBackend(envRef) {
    var done = function (data) { renderBackend(data ? { up: true, data: data } : { up: false }); };
    if (envRef.preview) {
      done({ health: envRef.health, models: envRef.models });
      return;
    }
    Promise.all([
      fetchJson(BASE_URL + "/api/health").catch(function () { return null; }),
      fetchJson(BASE_URL + "/api/models").catch(function () { return null; })
    ]).then(function (results) {
      var up = results[0] !== null;
      renderBackend({
        up: up,
        data: up ? { health: results[0], models: results[1] || results[0] } : null
      });
    });
  }

  // ------------------------------------------------------------------ //
  // rendering                                                           //
  // ------------------------------------------------------------------ //
  var PHASE_TEXT = {
    starting: "Starting…",
    "not-watch-page": "No YouTube watch page open",
    disabled: "Disabled",
    locating: "Looking for the player…",
    capturing: "Reading caption track…",
    translating: "Translating…",
    "live-capture": "Live caption capture (enable CC)",
    ready: "Ready",
    "backend-down": "Local server unreachable",
    error: "Error — see details below",
    "audio-running": "Audio mode: transcribing",
    "audio-connecting": "Audio mode: connecting…",
    "audio-backpressure": "Audio mode: backend busy — audio may lag",
    "audio-starting": "Audio mode: starting…",
    "audio-stopped": "Audio mode: stopped",
    "audio-error": "Audio mode error — is the local server up?"
  };

  var state = { backend: null, tabStatus: null, settings: null };

  function renderBackend(info) {
    state.backend = info;
    var dot = $("backend-dot");
    var text = $("backend-text");
    if (!info || !info.up) {
      dot.className = "dot down";
      text.textContent = t('برنامه را اجرا کنید', 'Open PersianFlow');
      return;
    }
    dot.className = "dot up";
    var health = info.data.health || {};
    text.textContent = t('متصل · ', 'Online · ') +
      (health.default_engine || "?");

    var models = info.data.models;
    if (models && Array.isArray(models.engines)) {
      var parts = models.engines.filter(e => e.loaded && e.name !== 'mock').map(function (engine) {
        return engine.name;
      });
      $("engine-text").textContent = parts.join(', ') || t('بارگذاری هنگام نیاز','On demand');
    }
  }

  function renderTabStatus(tabStatus) {
    state.tabStatus = tabStatus;
    var page = $("page-text");
    if (!tabStatus) {
      page.textContent = t('یک ویدیو باز یا صفحه را تازه کنید', 'Open a video or reload YouTube');
      return;
    }
    var phase = tabStatus.phase || "starting";
    page.textContent = PHASE_TEXT[phase] || phase;
    if (tabStatus.counts && tabStatus.counts.source) {
      page.textContent += " · " + tabStatus.counts.source + t(' بخش',' cues') +
        (tabStatus.counts.translated
          ? " · " + tabStatus.counts.translated + t(' ترجمه',' translated') : "");
    }
    if (phase === "ready" && tabStatus.cached) {
      page.textContent += t(' (ذخیره‌شده)',' (cached session)');
    }

    var progressWrap = $("progress-wrap");
    var progress = tabStatus.progress;
    if (progress && progress.total > 0) {
      progressWrap.hidden = false;
      $("progress-bar").style.width =
        Math.round((progress.done / progress.total) * 100) + "%";
      $("progress-text").textContent = progress.done + " / " + progress.total;
    } else {
      progressWrap.hidden = true;
    }

    var errorEl = $("error-text");
    if (tabStatus.error) {
      errorEl.hidden = false;
      errorEl.textContent = tabStatus.error;
    } else {
      errorEl.hidden = true;
    }
  }

  function renderSettings(settings) {
    state.settings = settings;
    $('delay').value = settings.delayMs;
    $('history').checked = settings.history;
    Object.assign($('sample').style, {fontSize: settings.fontSize+'px', color:settings.textColor,
      fontFamily:settingsMod.FONT_PRESETS[settings.fontPreset], backgroundColor:settings.bgColor+Math.round(settings.bgOpacity*255).toString(16).padStart(2,'0')});
    $("enabled").checked = settings.enabled;
    if (!$("cloud").hidden || (typeof settings.engine === "string" && settings.engine.startsWith("api:"))) {
      $("engine-select").value = "api";
    } else {
      $("engine-select").value = settings.engine;
    }
    $("overlay-mode").value = settings.overlayMode;
    $("font-preset").value = settings.fontPreset;
    $("position").value = settings.position;
    $("font-size").value = settings.fontSize;
    $("font-size-value").textContent = settings.fontSize + " px";
    $("offset-y").value = settings.offsetY;
    $("offset-y-value").textContent = settings.offsetY + " px";
    $("bg-opacity").value = Math.round(settings.bgOpacity * 100);
    $("bg-opacity-value").textContent =
      Math.round(settings.bgOpacity * 100) + " %";
    $("text-color").value = settings.textColor;
    $("bg-color").value = settings.bgColor;
    $("retranslate").disabled = !settings.enabled;
  }

  function save(patch) {
    var merged = Object.assign({}, state.settings, patch);
    renderSettings(settingsMod.validateSettings(merged));
    env.storage.set(patch).catch(function () { /* storage unavailable */ });
  }

  // ------------------------------------------------------------------ //
  // wiring                                                              //
  // ------------------------------------------------------------------ //
  function renderAudio(active, phase) {
    var box = $("audio-toggle");
    var text = $("audio-text");
    if (box) { box.checked = !!active; }
    if (!text) { return; }
    if (!active) {
      text.textContent = t('خاموش','Off');
      return;
    }
    var labels = {
      running: "On — transcribing",
      connecting: "On — connecting…",
      backpressure: "On — backend busy, may lag",
      error: "On — error, see status",
      stopped: "Stopping…"
    };
    text.textContent = t(PHASE_TEXT['audio-'+phase] || 'روشن', labels[phase] || 'On');
  }

  function refreshAudioState() {
    if (env.preview) {
      renderAudio(env.audioMode, env.audioPhase);
      return;
    }
    env.audioSession.get(function (map) {
      env.queryActiveTab().then(function (tab) {
        if (!tab) { renderAudio(false, null); return; }
        var entry = map[String(tab.id)];
        renderAudio(!!entry, (entry && entry.phase) || null);
      });
    });
  }

  function wireAudioToggle() {
    var box = $("audio-toggle");
    if (!box) { return; }
    box.addEventListener("change", function (event) {
      var opts = {
        baseUrl: BASE_URL,
        translate: true
      };
      if (state.settings && state.settings.engine &&
          state.settings.engine !== "default") {
        opts.engine = state.settings.engine;
      }
      env.queryActiveTab().then(function (tab) {
        if (!tab) { return null; }
        return env.sendToWorker({ type: "pf-audio-toggle", tabId: tab.id, opts: opts });
      }).then(function (reply) {
        if (reply && reply.error) { renderTabStatus({phase: "audio-error", error: reply.error}); }
        refreshAudioState();
      });
      // optimistic UI; corrected by the storage watcher within ~1s
      renderAudio(event.target.checked, null);
    });
  }

  function selectProvider() {
    var provider = $("provider").value;
    var prefix = "api:v1:" + provider + ":";
    var models = ["gpt-4o-mini", "gpt-4.1-mini"].map(function (id) {
      return provider === "openrouter" ? "openai/" + id : id;
    });
    $("model-options").replaceChildren(...models.map(function (id) { return new Option(id); }));
    $("model-id").value = (typeof state.settings.engine === "string" && state.settings.engine.startsWith(prefix))
      ? state.settings.engine.slice(prefix.length) : models[0];
    $("api-key").value = "";
    $("api-key").placeholder = t('کلید را وارد کنید','Enter key');
    cloudAction("status");
  }

  async function cloudAction(action) {
    var status = $("cloud-status");
    var provider = $("provider").value;
    var model = $("model-id").value.trim();
    var body = {provider: provider};
    if (action === "save" || action === "test") {
      body.model = model;
      body.key = $("api-key").value.trim();
    }
    var controls = document.querySelectorAll("#engine-select, #cloud button, #cloud input, #cloud select");
    controls.forEach(function (el) { el.disabled = true; });
    status.textContent = action === 'test' ? t('آزمون اتصال…','Testing connection…') : t('بررسی…','Checking…');
    try {
      var response = await fetch(BASE_URL + "/api/cloud/" + action, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body), redirect: "error", signal: AbortSignal.timeout(65000)
      });
      var data = await response.json();
      if (!response.ok) {
        status.textContent = response.status === 404 ? t('برنامه را به‌روزرسانی و دوباره اجرا کنید.','Update and restart PersianFlow.') : data.detail;
        return;
      }
      $("api-key").placeholder = data.configured ? t('برای تغییر، کلید جدید وارد کنید','Stored · enter to replace') : t('کلید را وارد کنید','Enter key');
      if (action === "save") {
        $("api-key").value = "";
        var engine = "api:v1:" + provider + ":" + model;
        await env.storage.set({engine: engine});
        state.settings.engine = engine;
        status.textContent = t('فعال · ','Active · ') + model;
      } else if (action === "delete") {
        $("api-key").value = "";
        status.textContent = t('کلید حذف شد. یک موتور دیگر انتخاب کنید یا کلید جدید وارد کنید.','Key deleted. Choose another engine or add a key.');
      } else if (action === "test") {
        status.textContent = t('متصل · ','Connected · ') + model;
      } else {
        status.textContent = data.configured ? t('کلید ذخیره شده است','Key stored') : t('کلیدی برای این سرویس ذخیره نشده است','No key stored for this provider');
      }
    } catch (err) {
      status.textContent = t('اتصال به برنامه را بررسی و دوباره تلاش کنید.','Could not complete request. Check the local server and try again.');
    } finally {
      controls.forEach(function (el) { el.disabled = false; });
    }
  }

  function wireControls() {
    $('history').onchange = e => save({history:e.target.checked});
    $('delay').onchange = e => save({delayMs:Number(e.target.value)});
    $('reset').onclick = () => { $('cloud').hidden = true; save({...settingsMod.DEFAULTS, english}); };
    $('language').onclick = async () => {
      if (env.preview) localStorage.setItem('english',String(!english));
      else await env.storage.set({english: !english});
      location.reload();
    };
    $("enabled").addEventListener("change", function (event) {
      save({ enabled: event.target.checked });
    });
    $("engine-select").addEventListener("change", function (event) {
      $("cloud").hidden = event.target.value !== "api";
      $("api-key").value = "";
      if (!$("cloud").hidden) { selectProvider(); return; }
      save({ engine: event.target.value });
    });
    $("provider").addEventListener("change", selectProvider);
    ["test", "save", "delete"].forEach(function (action) {
      $("cloud-" + action).addEventListener("click", function () { cloudAction(action); });
    });
    $("overlay-mode").addEventListener("change", function (event) {
      save({ overlayMode: event.target.value });
    });
    $("font-preset").addEventListener("change", function (event) {
      save({ fontPreset: event.target.value });
    });
    $("position").addEventListener("change", function (event) {
      save({ position: event.target.value });
    });
    $("font-size").addEventListener("input", function (event) {
      save({ fontSize: Number(event.target.value) });
    });
    $("offset-y").addEventListener("input", function (event) {
      save({ offsetY: Number(event.target.value) });
    });
    $("bg-opacity").addEventListener("input", function (event) {
      save({ bgOpacity: Number(event.target.value) / 100 });
    });
    $("text-color").addEventListener("input", function (event) {
      save({ textColor: event.target.value });
    });
    $("bg-color").addEventListener("input", function (event) {
      save({ bgColor: event.target.value });
    });
    $("retranslate").addEventListener("click", function () {
      env.sendToTab({ type: "pf-retranslate" });
    });
  }

  async function init() {
    if (settingsMod === null) {
      document.body.textContent = "Settings module failed to load.";
      return;
    }
    var hasChrome = typeof chrome !== "undefined" && chrome.storage &&
      chrome.storage.sync;
    env = hasChrome ? createChromeEnvironment() : createPreviewEnvironment();
    english = hasChrome ? !!(await env.storage.get('english')).english : localStorage.getItem('english') === 'true';
    localize();
    wireLibrary(env, t);
    if (hasChrome) { BASE_URL = await discoverPersianFlow(); }
    if (env.preview) { $("preview-banner").hidden = false; }

    var store = {
      get: function () {
        return env.preview
          ? env.storage.get()
          : new Promise(function (resolve) {
              chrome.storage.sync.get(null, function (raw) {
                resolve(raw || {});
              });
            });
      },
      set: function (patch) {
        return env.preview
          ? env.storage.set(patch)
          : new Promise(function (resolve, reject) {
              chrome.storage.sync.set(patch, function () {
                if (chrome.runtime.lastError) {
                  reject(new Error(chrome.runtime.lastError.message));
                } else { resolve(); }
              });
            });
      }
    };

    wireControls();
    renderBackend(null);

    var refreshTab = function () {
      if (env.preview) {
        renderTabStatus(env.tabStatus);
        return;
      }
      env.sendToTab({ type: "pf-get-status" }).then(renderTabStatus);
    };
    if (!env.preview) {
      env.watchRuntimeMessages(renderTabStatus);
    }

    store.get().then(function (raw) {
      renderSettings(settingsMod.validateSettings(raw));
      if (typeof state.settings.engine === "string" && state.settings.engine.startsWith("api:")) {
        $("cloud").hidden = false;
        $("provider").value = state.settings.engine.split(":")[2];
        selectProvider();
      }
      refreshBackend(env);
      refreshTab();
      wireAudioToggle();
      refreshAudioState();
      setInterval(async function () {
        if (hasChrome) { BASE_URL = await discoverPersianFlow(); }
        refreshBackend(env);
        refreshTab();
        refreshAudioState();
      }, 1500);
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
