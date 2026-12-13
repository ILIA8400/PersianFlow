/**
 * PersianFlow extension — audio mode relay (service worker side, Phase 5).
 *
 * The service worker never touches audio itself (MV3 workers cannot keep
 * an audio graph): it
 *
 *   - creates the offscreen document on first use;
 *   - asks chrome.tabCapture for a stream id for the target tab;
 *   - forwards it to the offscreen document, which captures and streams
 *     PCM to the local /ws/transcribe WebSocket;
 *   - relays recognized cues from the offscreen document to the tab's
 *     content script (chrome.tabs.sendMessage);
 *   - keeps the per-tab audio state in chrome.storage.session so the popup
 *     can show it (and survives worker restarts without losing state).
 */
(function (root, factory) {
  "use strict";
  // Dependencies are resolved HERE, in the environment-aware wrapper —
  // the only place where `root`, `module` and `require` are in scope —
  // and are passed into the factory as parameters, so the factory body
  // never references environment globals (canonical UMD-with-deps form).
  if (typeof module === "object" && module.exports) {
    module.exports = factory(null);
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.audioRelay = factory(null);
})(typeof self !== "undefined" ? self : this, function (_unused) {
  "use strict";

  var OFFSCREEN_URL = "../offscreen/offscreen.html";
  var STORAGE_KEY = "pfAudioMode";   // chrome.storage.session map tabId->bool

  /**
   * AudioRelay — one instance per service worker.
   *
   * deps (injectable for tests):
   *   offscreen  chrome.offscreen (createDocument/hasDocument)
   *   runtime    chrome.runtime  (sendMessage)
   *   tabs       chrome.tabs     (sendMessage)
   *   storage    chrome.storage.session wrapper: {get(key,cb), set(obj)}
   *   tabCapture chrome.tabCapture (getMediaStreamId)
   */
  function AudioRelay(deps) {
    deps = deps || {};
    this._offscreen = deps.offscreen || null;
    this._runtime = deps.runtime || null;
    this._tabs = deps.tabs || null;
    this._storage = deps.storage || null;
    this._tabCapture = deps.tabCapture || null;
    // In-memory session so a worker restart cannot orphan a capture: the
    // offscreen document holds the real capture and re-reports its state.
    this._active = {};   // tabId -> {baseUrl, translate, engine}
  }

  AudioRelay.prototype.isActive = function (tabId) {
    return Object.prototype.hasOwnProperty.call(this._active, String(tabId))
      ? !!this._active[String(tabId)] : false;
  };

  /** Ensure the offscreen document exists (idempotent). */
  AudioRelay.prototype.ensureOffscreen = function () {
    var self = this;
    if (!this._offscreen) {
      return Promise.reject(new Error("chrome.offscreen unavailable"));
    }
    return new Promise(function (resolve) {
      self._offscreen.hasDocument().then(resolve).catch(function () {
        resolve(false);
      });
    }).then(function (exists) {
      if (exists) { return null; }
      return self._offscreen.createDocument({
        url: OFFSCREEN_URL,
        reasons: ["USER_MEDIA"],
        justification: "Captures tab audio for local Persian subtitling"
      });
    });
  };

  /** Start audio mode for a tab. Returns a promise. */
  AudioRelay.prototype.start = function (tabId, opts) {
    var self = this;
    opts = opts || {};
    if (this.isActive(tabId)) {
      return Promise.reject(new Error("audio mode already active"));
    }
    return Promise.resolve()
      .then(function () {
        return self.ensureOffscreen();
      })
      .then(function () {
        return self._getStreamId(tabId);
      })
      .then(function (streamId) {
        var message = {
          target: "offscreen",
          type: "pf-audio-start",
          tabId: tabId,
          chromeMediaSourceId: streamId,
          baseUrl: opts.baseUrl || "http://127.0.0.1:8000",
          translate: opts.translate !== false,
          engine: opts.engine || null,
          asr: opts.asr || null
        };
        return self._postMessage(message);
      })
      .then(function () {
        self._active[String(tabId)] = {
          baseUrl: opts.baseUrl || "http://127.0.0.1:8000",
          translate: opts.translate !== false,
          engine: opts.engine || null
        };
        self._persistState();
        self._notifyTab(tabId, { type: "pf-audio-status",
                                 phase: "starting" });
      });
  };

  AudioRelay.prototype._getStreamId = function (tabId) {
    var self = this;
    if (!this._tabCapture) {
      return Promise.reject(new Error("chrome.tabCapture unavailable"));
    }
    return new Promise(function (resolve, reject) {
      try {
        self._tabCapture.getMediaStreamId({ targetTabId: tabId },
          function (streamId) {
            if (self._runtime && self._runtime.lastError) {
              reject(new Error(self._runtime.lastError.message));
              return;
            }
            if (!streamId) {
              reject(new Error(
                "tabCapture returned no stream id (tab muted or closed?)"));
              return;
            }
            resolve(streamId);
          });
      } catch (err) {
        reject(err);
      }
    });
  };

  AudioRelay.prototype._postMessage = function (message) {
    var runtime = this._runtime;
    if (!runtime || !runtime.sendMessage) {
      return Promise.reject(new Error("chrome.runtime unavailable"));
    }
    return new Promise(function (resolve) {
      try {
        runtime.sendMessage(message, function () {
          // offscreen replies are best-effort; lastError is swallowed
          resolve(null);
        });
      } catch (err) {
        resolve(null);
      }
    });
  };

  AudioRelay.prototype.stop = function (tabId) {
    var self = this;
    var had = this.isActive(tabId);
    delete this._active[String(tabId)];
    this._persistState();
    if (had) {
      this._postMessage({
        target: "offscreen",
        type: "pf-audio-stop",
        tabId: tabId
      });
    }
    this._notifyTab(tabId, { type: "pf-audio-status", phase: "stopped" });
    return Promise.resolve(had);
  };

  /** Toggle for a tab: returns the new active state. */
  AudioRelay.prototype.toggle = function (tabId, opts) {
    return this.isActive(tabId)
      ? this.stop(tabId).then(function () { return false; })
      : this.start(tabId, opts).then(function () { return true; });
  };

  AudioRelay.prototype._notifyTab = function (tabId, message) {
    if (!this._tabs || !this._tabs.sendMessage) { return; }
    try {
      this._tabs.sendMessage(tabId, message, function () {
        void 0;   // tab may be gone — best effort by design
      });
    } catch (err) { /* tab gone — fine */ }
  };

  AudioRelay.prototype._persistState = function () {
    if (!this._storage || !this._storage.set) { return; }
    try {
      this._storage.set({ pfAudioMode: this._active });
    } catch (err) { /* best-effort */ }
  };

  AudioRelay.prototype.loadPersisted = function () {
    var self = this;
    if (!this._storage || !this._storage.get) { return Promise.resolve(null); }
    return new Promise(function (resolve) {
      self._storage.get([STORAGE_KEY], function (stored) {
        if (stored && stored[STORAGE_KEY]) {
          var saved = stored[STORAGE_KEY];
          Object.keys(saved).forEach(function (key) {
            self._active[key] = saved[key];
          });
        }
        resolve(self._active);
      });
    });
  };

  /** Route a message from the offscreen document to the content script. */
  AudioRelay.prototype.handleRuntimeMessage = function (msg, sender) {
    if (!msg || typeof msg !== "object") { return false; }
    if (msg.type === "pf-audio-cue" && msg.tabId) {
      this._notifyTab(msg.tabId, {
        type: "pf-audio-cue", segment: msg.segment || null
      });
      return false;
    }
    if (msg.type === "pf-audio-status" && msg.tabId) {
      // phase: running|backpressure|error|stopped — surfaced via storage
      if (this._storage && this._storage.get) {
        var self = this;
        this._storage.get([STORAGE_KEY], function (stored) {
          var map = (stored && stored[STORAGE_KEY]) || {};
          var entry = map[String(msg.tabId)];
          if (entry) {
            entry.phase = msg.phase || "running";
            map[String(msg.tabId)] = entry;
            self._storage.set(
              (function () { var o = {}; o[STORAGE_KEY] = map; return o; })());
          }
        });
      }
      return false;
    }
    if (msg.type === "pf-audio-toggle") {
      var tabId = msg.tabId || (sender && sender.tab && sender.tab.id);
      if (tabId) { this.toggle(tabId, msg.opts || {}); }
      return false;
    }
    if (msg.type === "pf-audio-stop" && msg.tabId) {
      this.stop(msg.tabId);
      return false;
    }
    return false;
  };

  return {
    AudioRelay: AudioRelay,
    OFFSCREEN_URL: OFFSCREEN_URL,
    STORAGE_KEY: STORAGE_KEY
  };
});
