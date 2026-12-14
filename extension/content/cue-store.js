/**
 * PersianFlow extension — duplicate suppression and per-video caches.
 *
 * Three concerns live here, all acceptance-criteria bearing:
 *
 *   TranslationIndex  — normalized-text -> translation map, consulted
 *     before every single-line request, so an already-translated caption
 *     can be reused while it remains in the recent caption cache.
 *
 *   VideoSessionCache — videoId+engine -> backend session id, stored in
 *     chrome.storage.local with bounded LRU eviction. Revisiting a video
 *     replays the translated cues from the backend session store without
 *     re-translating anything (sessions expire server-side, default 6 h).
 *
 *   normalizeCueList  — turns wire cues into a strictly sorted, valid
 *     cue list; mergeTranslatedCues() restores any cue the backend did
 *     not return by falling back to its source text.
 */
(function (root, factory) {
  "use strict";
  // Dependencies are resolved HERE, in the environment-aware wrapper —
  // the only place where `root`, `module` and `require` are in scope —
  // and are passed into the factory as parameters, so the factory body
  // never references environment globals (canonical UMD-with-deps form).
  var captions = (typeof module === "object" && module.exports)
    ? require("./caption-capture.js")
    : (root.PersianFlow && root.PersianFlow.captions);
  if (!captions) {
    throw new Error(
      "PersianFlow: content/caption-capture.js must run before " +
      "content/cue-store.js (see manifest.json script order).");
  }
  if (typeof module === "object" && module.exports) {
    module.exports = factory(captions);
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.store = factory(captions);
})(typeof self !== "undefined" ? self : this, function (captions) {
  "use strict";

  /** Map of normalized source text -> translated text. */
  function TranslationIndex() {
    this._map = new Map();
  }

  TranslationIndex.prototype.key = function (text) {
    return captions.normalizeCaptionText(String(text == null ? "" : text));
  };

  TranslationIndex.prototype.has = function (text) {
    var key = this.key(text);
    return key.length > 0 && this._map.has(key);
  };

  TranslationIndex.prototype.get = function (text) {
    var key = this.key(text);
    return key.length ? (this._map.get(key) || null) : null;
  };

  TranslationIndex.prototype.put = function (text, translation) {
    var key = this.key(text);
    if (key) { this._map.set(key, String(translation == null ? "" : translation)); }
    if (this._map.size > 1024) { this._map.delete(this._map.keys().next().value); }
  };

  TranslationIndex.prototype.size = function () {
    return this._map.size;
  };

  TranslationIndex.prototype.clear = function () {
    this._map.clear();
  };

  /**
   * Bounded per-video session cache. `storage` is a chrome.storage.local
   * compatible adapter ({ get, set }); `maxEntries` caps memory.
   */
  var STORAGE_KEY = "pfSessions";
  var DEFAULT_MAX = 40;

  function VideoSessionCache(storage, options) {
    options = options || {};
    this._storage = storage;
    this._max = options.maxEntries || DEFAULT_MAX;
  }

  VideoSessionCache.prototype._load = function () {
    var self = this;
    return this._storage.get(STORAGE_KEY).then(function (data) {
      var map = data && data[STORAGE_KEY];
      return (map && typeof map === "object" && !Array.isArray(map))
        ? map : {};
    });
  };

  VideoSessionCache.prototype._save = function (map) {
    return this._storage.set((function () { var o = {}; o[STORAGE_KEY] = map; return o; })());
  };

  VideoSessionCache.keyFor = function (videoId, engine) {
    return String(videoId) + "|" + String(engine);
  };

  /** Returns { sessionId, cueCount, savedAt } | null. */
  VideoSessionCache.prototype.get = function (videoId, engine) {
    var key = VideoSessionCache.keyFor(videoId, engine);
    return this._load().then(function (map) {
      return map[key] || null;
    });
  };

  VideoSessionCache.prototype.put = function (videoId, engine, record) {
    var self = this;
    var key = VideoSessionCache.keyFor(videoId, engine);
    return this._load().then(function (map) {
      map[key] = {
        sessionId: record.sessionId,
        cueCount: record.cueCount,
        savedAt: Date.now()
      };
      var keys = Object.keys(map);
      if (keys.length > self._max) {
        keys.sort(function (a, b) { return map[a].savedAt - map[b].savedAt; });
        var excess = keys.length - self._max;
        for (var i = 0; i < excess; i++) { delete map[keys[i]]; }
      }
      return self._save(map);
    });
  };

  VideoSessionCache.prototype.remove = function (videoId, engine) {
    var self = this;
    var key = VideoSessionCache.keyFor(videoId, engine);
    return this._load().then(function (map) {
      delete map[key];
      return self._save(map);
    });
  };

  /**
   * Sort by start time, drop malformed cues (missing/empty timing),
   * drop cues with no text, renumber `index` from 1.
   */
  function normalizeCueList(cues) {
    var list = (cues || []).filter(function (c) {
      return c && Number.isFinite(c.start_ms) && Number.isFinite(c.end_ms)
        && c.start_ms >= 0 && c.end_ms > c.start_ms
        && typeof c.text === "string" && c.text.trim().length > 0;
    });
    list.sort(function (a, b) { return a.start_ms - b.start_ms; });
    list.forEach(function (cue, i) { cue.index = i + 1; });
    return list;
  }

  /**
   * Merge translated wire cues back onto the source list. Wire cues are
   * matched by index (the backend preserves indices and timings); any cue
   * missing from the response keeps its source text so the overlay never
   * shows gaps after partial failures.
   */
  function mergeTranslatedCues(sourceCues, wireCues) {
    var byIndex = new Map();
    (wireCues || []).forEach(function (cue) {
      if (cue && Number.isFinite(cue.index)) {
        byIndex.set(Number(cue.index), cue);
      }
    });
    return (sourceCues || []).map(function (cue, i) {
      var translated = byIndex.get(i + 1);
      var text = translated && typeof translated.text === "string"
        && translated.text.trim() ? translated.text : cue.text;
      return {
        index: cue.index,
        start_ms: cue.start_ms,
        end_ms: cue.end_ms,
        text: text
      };
    });
  }

  return {
    TranslationIndex: TranslationIndex,
    VideoSessionCache: VideoSessionCache,
    STORAGE_KEY: STORAGE_KEY,
    normalizeCueList: normalizeCueList,
    mergeTranslatedCues: mergeTranslatedCues
  };
});
