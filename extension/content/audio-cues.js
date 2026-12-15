/**
 * PersianFlow extension — live audio cue box (Phase 5, content side).
 *
 * Renders transcription cues arriving from the audio pipeline (service
 * worker -> chrome.tabs.sendMessage -> here) as a floating RTL box over
 * the player. Design constraints:
 *
 *   - it never touches the subtitle overlay or video-sync modules: audio
 *     cues are wall-clock events, so they carry their own expiry timers;
 *   - memory is bounded: at most `MAX_CUES` pending timers and one DOM
 *     element per video navigation;
 *   - appearance follows the same settings (font size, colors, opacity,
 *     bilingual mode) with sensible defaults so the box matches the
 *     subtitle overlay look without sharing its code path.
 */
(function (root, factory) {
  "use strict";
  // Dependencies are resolved HERE, in the environment-aware wrapper —
  // the only place where `root`, `module` and `require` are in scope —
  // and are passed into the factory as parameters, so the factory body
  // never references environment globals (canonical UMD-with-deps form).
  var settings = (typeof module === "object" && module.exports)
    ? require("./settings.js")
    : (root.PersianFlow && root.PersianFlow.settings);
  if (!settings) {
    throw new Error(
      "PersianFlow: content/settings.js must run before " +
      "content/audio-cues.js (see manifest.json script order).");
  }
  if (typeof module === "object" && module.exports) {
    module.exports = factory(settings, require("./overlay.js").trackCaptions);
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.audioCues = factory(settings, root.PersianFlow.overlay.trackCaptions);
})(typeof self !== "undefined" ? self : this, function (settings, trackCaptions) {
  "use strict";

  var MAX_CUES = 12;          // bounded queue of pending timers
  var MIN_SHOW_SECONDS = 1.5; // very short segments stay readable
  var LINGER_SECONDS = 0.6;   // blank tail after a cue ends

  /**
   * LiveCueBox — one per page; attach() wires chrome.runtime messages.
   *
   * opts (test-injectable):
   *   doc        the document (defaults to the real one)
   *   runtime    chrome.runtime-like {sendMessage,onMessage.addListener}
   *   timer      setTimeout-compatible {setTimeout,clearTimeout}
   */
  function LiveCueBox(opts) {
    opts = opts || {};
    this._doc = opts.doc || (typeof document !== "undefined"
      ? document : null);
    this._runtime = opts.runtime ||
      (typeof chrome !== "undefined" && chrome.runtime) || null;
    this._timer = opts.timer || {
      setTimeout: function (fn, ms) { return setTimeout(fn, ms); },
      clearTimeout: function (id) { return clearTimeout(id); }
    };
    this._element = null;
    this._timers = {};        // cueId -> timeout handle
    this._nextCueId = 1;
    this._settings = null;
    this._listener = null;
    this._on = false;
  }

  LiveCueBox.prototype.isShown = function () {
    return !!this._element;
  };

  /** Attach with the current settings snapshot; idempotent. */
  LiveCueBox.prototype.attach = function (currentSettings) {
    var self = this;
    this._settings = currentSettings || settings.DEFAULTS;
    if (this._listener) { return this; }
    if (!this._runtime || !this._runtime.onMessage) { return this; }
    this._listener = function (msg) {
      if (!msg || typeof msg !== "object") { return false; }
      if (msg.type === "pf-audio-cue" && msg.segment) {
        self.showCue(msg.segment);
      } else if (msg.type === "pf-audio-status" &&
        msg.phase === "stopped") {
        self.clearAll();
      }
      return false;
    };
    this._runtime.onMessage.addListener(this._listener);
    return this;
  };

  /** Remove the box, drop every timer (navigation / disable). */
  LiveCueBox.prototype.detach = function () {
    this.clearAll();
    if (this._listener && this._runtime && this._runtime.onMessage) {
      try {
        this._runtime.onMessage.removeListener(this._listener);
      } catch (err) { /* page tear-down — fine */ }
      this._listener = null;
    }
    return this;
  };

  /** Show one cue: {start, end, text, translation?}. */
  LiveCueBox.prototype.showCue = function (cue) {
    if (!cue || typeof cue !== "object") { return; }
    var s = this._settings || settings.DEFAULTS;
    if (s.enabled === false) { return; }
    var english = String(cue.text || "").trim();
    var persian = cue.translation ? settings.persianText(cue.translation).trim() : english;
    if (!persian) { return; }

    this._ensureElement(s);
    var el = this._element;
    el.lang = cue.translation ? 'fa' : 'en';
    el.style.visibility = "visible";
    var bilingual = s.overlayMode === "bilingual" && english && cue.translation;
    el.textContent = persian;
    if (bilingual) {
      var sub = this._doc.createElement("div");
      sub.className = "pf-audio-sub";
      sub.lang = 'en';
      sub.textContent = english;
      el.textContent = "";
      el.appendChild(this._rtlLine(persian));
      el.appendChild(sub);
    }

    if (this._stopTracking) { this._stopTracking(); }
    this._stopTracking = trackCaptions(el.parentNode, el, (s.offsetY == null ? 56 : s.offsetY) + 14);
    var seconds = Math.max((cue.end || 0) - (cue.start || 0), 0);
    var showFor = Math.max(seconds, MIN_SHOW_SECONDS) + LINGER_SECONDS;
    this._scheduleClear(showFor * 1000);
    this._on = true;
  };

  LiveCueBox.prototype._rtlLine = function (text) {
    var line = this._doc.createElement("div");
    line.className = "pf-audio-fa";
    line.setAttribute("dir", "rtl");
    line.textContent = text;
    return line;
  };

  /** Replace the previous timer (one cue visible at a time). */
  LiveCueBox.prototype._scheduleClear = function (ms) {
    var self = this;
    var id = this._timers.__live;
    if (id) { this._timer.clearTimeout(id); }
    this._timers.__live = this._timer.setTimeout(function () {
      delete self._timers.__live;
      self.clearAll();
    }, ms);
    // Bounded bookkeeping: one live timer only.
  };

  LiveCueBox.prototype.clearAll = function () {
    Object.keys(this._timers).forEach(function (key) {
      this._timer.clearTimeout(this._timers[key]);
    }, this);
    this._timers = {};
    if (this._stopTracking) { this._stopTracking(); this._stopTracking = null; }
    if (this._element) {
      this._element.textContent = "";
      this._element.style.visibility = "hidden";
    }
    this._on = false;
  };

  LiveCueBox.prototype.isVisible = function () { return this._on; };

  LiveCueBox.prototype._ensureElement = function (s) {
    if (this._element && this._element.isConnected !== false) { return; }
    var doc = this._doc;
    if (!doc || !doc.body) { return; }
    var el = doc.createElement("div");
    el.className = "pf-audio-box";
    var style = this._styleFor(s);
    for (var key in style) {
      if (Object.prototype.hasOwnProperty.call(style, key)) {
        el.style[key] = style[key];
      }
    }
    var player = doc.getElementById("movie_player") ||
      (doc.querySelector(".html5-video-player") || doc.body);
    player.appendChild(el);
    this._element = el;
  };

  LiveCueBox.prototype._styleFor = function (s) {
    var size = (s.fontSize || 28) + "px";
    var opacity = Math.min(Math.max(
      s.bgOpacity == null ? 0.75 : s.bgOpacity, 0.15), 1);
    var bg = s.bgColor || "#000000";
    return {
      position: "absolute",
      bottom: ((s.offsetY == null ? 56 : s.offsetY) + 14) + "px",
      left: "50%",
      transform: "translateX(-50%)",
      maxWidth: "86%",
      width: "max-content",
      boxSizing: "border-box",
      padding: "8px 16px",
      borderRadius: "10px",
      background: bg,
      opacity: String(opacity),
      color: s.textColor || "#ffffff",
      font: size + " sans-serif",
      fontWeight: "600",
      lineHeight: "1.35",
      textAlign: "center",
      textShadow: "0 1px 2px rgba(0,0,0,.8)",
      pointerEvents: "none",
      zIndex: "2147483646",
      whiteSpace: "normal"
    };
  };

  /** Sizing kept responsive: the sub line renders smaller than Persian. */
  var CSS = [
    ".pf-audio-box .pf-audio-sub {",
    "  font-size: 0.75em; font-weight: 400; opacity: .85;",
    "  direction: ltr; margin-top: 2px;",
    "}",
    ".pf-audio-box .pf-audio-fa { direction: rtl; }"
  ].join("\n");

  function injectStyles(doc) {
    var target = doc || (typeof document !== "undefined" ? document : null);
    if (!target || !target.head || target.getElementById("pf-audio-css")) {
      return;
    }
    var tag = target.createElement("style");
    tag.id = "pf-audio-css";
    tag.textContent = CSS;
    target.head.appendChild(tag);
  }

  return {
    LiveCueBox: LiveCueBox,
    injectStyles: injectStyles,
    MAX_CUES: MAX_CUES,
    MIN_SHOW_SECONDS: MIN_SHOW_SECONDS
  };
});
