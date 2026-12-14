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
      text.textContent = "Offline — run: python scripts\\run_server.py";
      return;
    }
    dot.className = "dot up";
    var health = info.data.health || {};
    text.textContent = "Online · default engine: " +
      (health.default_engine || "?");

    var models = info.data.models;
    if (models && Array.isArray(models.engines)) {
      var parts = models.engines.map(function (engine) {
        return engine.name + (engine.loaded ? " (loaded)" : "");
      });
      $("engine-text").textContent = parts.join(", ");
    }
  }

  function renderTabStatus(tabStatus) {
    state.tabStatus = tabStatus;
    var page = $("page-text");
    if (!tabStatus) {
      page.textContent = "No content script response";
      return;
    }
    var phase = tabStatus.phase || "starting";
    page.textContent = PHASE_TEXT[phase] || phase;
    if (tabStatus.counts && tabStatus.counts.source) {
      page.textContent += " · " + tabStatus.counts.source + " cues" +
        (tabStatus.counts.translated
          ? " · " + tabStatus.counts.translated + " translated" : "");
    }
    if (phase === "ready" && tabStatus.cached) {
      page.textContent += " (cached session)";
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
      text.textContent = "Off";
      return;
    }
    var labels = {
      running: "On — transcribing",
      connecting: "On — connecting…",
      backpressure: "On — backend busy, may lag",
      error: "On — error, see status",
      stopped: "Stopping…"
    };
    text.textContent = labels[phase] || "On";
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
    $("api-key").placeholder = "Enter key";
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
    status.textContent = action === "test" ? "Testing connection…" : "Checking…";
    try {
      var response = await fetch(BASE_URL + "/api/cloud/" + action, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body), redirect: "error", signal: AbortSignal.timeout(65000)
      });
      var data = await response.json();
      if (!response.ok) {
        status.textContent = response.status === 404 ? "Update and restart PersianFlow." : data.detail;
        return;
      }
      $("api-key").placeholder = data.configured ? "Stored · enter to replace" : "Enter key";
      if (action === "save") {
        $("api-key").value = "";
        var engine = "api:v1:" + provider + ":" + model;
        await env.storage.set({engine: engine});
        state.settings.engine = engine;
        status.textContent = "Active · " + model;
      } else if (action === "delete") {
        $("api-key").value = "";
        status.textContent = "Key deleted. Choose another engine or add a key.";
      } else if (action === "test") {
        status.textContent = "Connected · " + model;
      } else {
        status.textContent = data.configured ? "Key stored" : "No key stored for this provider";
      }
    } catch (err) {
      status.textContent = "Could not complete request. Check the local server and try again.";
    } finally {
      controls.forEach(function (el) { el.disabled = false; });
    }
  }

  function wireControls() {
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

  function init() {
    if (settingsMod === null) {
      document.body.textContent = "Settings module failed to load.";
      return;
    }
    var hasChrome = typeof chrome !== "undefined" && chrome.storage &&
      chrome.storage.sync;
    env = hasChrome ? createChromeEnvironment() : createPreviewEnvironment();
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
      setInterval(function () {
        refreshBackend(env);
        refreshTab();
        refreshAudioState();
      }, 1500);
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
