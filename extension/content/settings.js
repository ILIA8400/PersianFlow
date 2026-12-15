/**
 * PersianFlow extension — user settings: defaults, validation, storage.
 *
 * `DEFAULTS` + `validateSettings` are pure and unit-tested; `SettingsStore`
 * is a thin adapter over `chrome.storage.sync` (injected for tests).
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.settings = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var ENGINE_CHOICES = ["default", "ollama", "nllb", "mock"];
  var OVERLAY_MODES = ["translation", "persian-only", "bilingual"];
  var POSITIONS = ["bottom", "top"];
  var FONT_PRESETS = {
    system: "system-ui, 'Segoe UI', Tahoma, sans-serif",
    tahoma: "Tahoma, 'Segoe UI', sans-serif",
    segoe: "'Segoe UI', Tahoma, sans-serif",
    vazir: "Vazirmatn, Tahoma, 'Segoe UI', sans-serif"
  };
  var FONT_KEYS = Object.keys(FONT_PRESETS);

  var DEFAULTS = {
    enabled: true,
    delayMs: 0,
    history: false,
    english: false,
    engine: "default",          // which backend engine to use
    overlayMode: "translation", // Keep YouTube's own captions visible by default.
    position: "bottom",         // vertical anchor inside the player
    offsetY: 56,                // px between the anchor edge and the overlay
    fontSize: 28,               // px
    fontPreset: "system",       // key into FONT_PRESETS
    textColor: "#ffffff",
    bgColor: "#000000",
    bgOpacity: 0.75             // 0..1 background translucency
  };

  function cloneDefault() {
    return JSON.parse(JSON.stringify(DEFAULTS));
  }

  function isHexColor(value) {
    return typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value);
  }

  function clampInt(value, min, max, fallback) {
    var n = Math.round(Number(value));
    if (!Number.isFinite(n)) { return fallback; }
    return Math.min(max, Math.max(min, n));
  }

  /**
   * Merge arbitrary stored JSON with the defaults and sanitize every
   * field: unknown keys are dropped, out-of-range numbers are clamped,
   * invalid enum values fall back to their defaults. The result is always
   * a complete, renderable settings object.
   */
  function validateSettings(raw) {
    var out = cloneDefault();
    if (!raw || typeof raw !== "object") { return out; }

    out.enabled = raw.enabled !== false;            // only `false` disables
    out.delayMs = clampInt(raw.delayMs, -10000, 10000, 0);
    out.history = raw.history === true;
    out.english = raw.english === true;
    if (ENGINE_CHOICES.indexOf(raw.engine) !== -1 ||
        (typeof raw.engine === 'string' && /^api:v1:(openai|openrouter):[A-Za-z0-9][A-Za-z0-9._:/+-]{0,159}$/.test(raw.engine))) {
      out.engine = raw.engine;
    }
    if (OVERLAY_MODES.indexOf(raw.overlayMode) !== -1) {
      out.overlayMode = raw.overlayMode;
    }
    if (POSITIONS.indexOf(raw.position) !== -1) {
      out.position = raw.position;
    }
    out.offsetY = clampInt(raw.offsetY, 0, 400, DEFAULTS.offsetY);
    out.fontSize = clampInt(raw.fontSize, 10, 72, DEFAULTS.fontSize);
    if (FONT_KEYS.indexOf(raw.fontPreset) !== -1) {
      out.fontPreset = raw.fontPreset;
    }
    if (isHexColor(raw.textColor)) { out.textColor = raw.textColor.toLowerCase(); }
    if (isHexColor(raw.bgColor)) { out.bgColor = raw.bgColor.toLowerCase(); }

    var opacity = Number(raw.bgOpacity);
    if (Number.isFinite(opacity)) {
      out.bgOpacity = Math.min(1, Math.max(0, opacity));
    }
    return out;
  }

  /** CSS font stack for a preset key (always resolves to a string). */
  function fontStack(preset) {
    return FONT_PRESETS[preset] || FONT_PRESETS.system;
  }

  // Translation engines sometimes mix Arabic and Persian code points.
  // Keep half-spaces, line breaks and embedded Latin text intact.
  function persianText(text) {
    return String(text ?? '').replace(/[\u064A\u0649]/g, 'ی').replace(/\u0643/g, 'ک');
  }

  function searchKey(text) {
    return persianText(text).toLowerCase().replace(/[\s\u200C]+/g, ' ').trim();
  }

  /**
   * Storage adapter. `storage` is anything with the `chrome.storage.sync`
   * surface (`get`/`set`); tests inject an in-memory implementation.
   */
  function SettingsStore(storage) {
    this._storage = storage;
  }

  SettingsStore.prototype.get = function () {
    var self = this;
    return this._storage.get(null).then(function (raw) {
      var merged = {};
      Object.keys(DEFAULTS).forEach(function (key) {
        if (raw && Object.prototype.hasOwnProperty.call(raw, key)) {
          merged[key] = raw[key];
        }
      });
      return validateSettings(merged);
    });
  };

  SettingsStore.prototype.set = function (patch) {
    var self = this;
    return this._storage.get(null).then(function (raw) {
      var next = {};
      Object.keys(DEFAULTS).forEach(function (key) {
        next[key] = (raw && Object.prototype.hasOwnProperty.call(raw, key))
          ? raw[key] : DEFAULTS[key];
      });
      Object.keys(patch || {}).forEach(function (key) {
        if (Object.prototype.hasOwnProperty.call(DEFAULTS, key)) {
          next[key] = patch[key];
        }
      });
      return self._storage.set(next);
    });
  };

  return {
    DEFAULTS: DEFAULTS,
    ENGINE_CHOICES: ENGINE_CHOICES,
    OVERLAY_MODES: OVERLAY_MODES,
    POSITIONS: POSITIONS,
    FONT_PRESETS: FONT_PRESETS,
    validateSettings: validateSettings,
    fontStack: fontStack,
    persianText: persianText,
    searchKey: searchKey,
    SettingsStore: SettingsStore
  };
});
