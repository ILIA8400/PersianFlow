/**
 * PersianFlow extension — caption acquisition.
 *
 * ALL YouTube-specific knowledge lives in this one module (design rule:
 * "YouTube DOM logic isolated in one module + fallback"). Two fully
 * independent strategies:
 *
 *   Strategy A (preferred) — timedtext track API:
 *     fetch the watch page HTML -> extract `ytInitialPlayerResponse`
 *     -> captionTracks -> fetch `...&fmt=json3` -> complete cue list with
 *     exact timestamps. Works even when the CC button is off.
 *
 *   Strategy B (fallback) — live DOM caption observer:
 *     MutationObserver over the player with several known selector
 *     candidates; emits caption text as YouTube renders it (needs CC
 *     enabled). No single selector is load-bearing.
 *
 * The pure helpers (extractPlayerResponse, captionTracksFrom,
 * pickEnglishTrack, parseJson3, normalizeCaptionText) are unit-tested
 * in Node; createLiveCaptionObserver is the thin DOM-bound part.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.captions = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  /**
   * Extract the `ytInitialPlayerResponse` JSON object from watch-page HTML.
   *
   * Uses a brace-counting scan (string/escape aware) instead of a regex
   * over `.+?`, because the object is large and nested and appears in
   * different surrounding contexts (`var ... = {...};`,
   * `window["ytInitialPlayerResponse"] = {...}`, ...). Returns the parsed
   * object or `null` when the marker is absent or the JSON is malformed.
   */
  function extractPlayerResponse(html) {
    if (typeof html !== "string" || !html) { return null; }
    var markerRe = /ytInitialPlayerResponse["']?\s*\]?\s*=\s*/g;
    var match = markerRe.exec(html);
    while (match) {
      var start = markerRe.lastIndex;
      var obj = scanJsonObject(html, start);
      if (obj) { return obj; }
      match = markerRe.exec(html);
    }
    return null;
  }

  /** Scan a JSON object starting at or after `from`; parse or null. */
  function scanJsonObject(text, from) {
    var start = text.indexOf("{", from);
    if (start === -1) { return null; }
    var depth = 0;
    var inString = false;
    var escaped = false;
    for (var i = start; i < text.length; i++) {
      var ch = text[i];
      if (inString) {
        if (escaped) { escaped = false; }
        else if (ch === "\\") { escaped = true; }
        else if (ch === "\"") { inString = false; }
        continue;
      }
      if (ch === "\"") { inString = true; }
      else if (ch === "{") { depth++; }
      else if (ch === "}") {
        depth--;
        if (depth === 0) {
          var candidate = text.slice(start, i + 1);
          try { return JSON.parse(candidate); }
          catch (err) { return null; }
        }
      }
    }
    return null;
  }

  /** Caption tracks from a player response; always an array. */
  function captionTracksFrom(playerResponse) {
    var captions = playerResponse && playerResponse.captions;
    var renderer = captions && captions.playerCaptionsTracklistRenderer;
    var tracks = renderer && renderer.captionTracks;
    return Array.isArray(tracks) ? tracks : [];
  }

  /**
   * Pick the best English caption track: prefer non-ASR ("typed") tracks,
   * exact `en` language code, then any `en-*`. Returns null when none of
   * the tracks is English.
   */
  function pickEnglishTrack(tracks) {
    if (!Array.isArray(tracks)) { return null; }
    var english = tracks.filter(function (t) {
      return t && typeof t.languageCode === "string" &&
        /^en(?:-|$)/i.test(t.languageCode);
    });
    if (!english.length) { return null; }
    function score(track) {
      var code = track.languageCode.toLowerCase();
      var kind = track.kind === "asr" ? 1 : 0;   // typed tracks first
      var exact = code === "en" ? 0 : 1;         // exact 'en' first
      return kind * 2 + exact;
    }
    var best = english[0];
    for (var i = 1; i < english.length; i++) {
      if (score(english[i]) < score(best)) { best = english[i]; }
    }
    return best;
  }

  /**
   * Remove zero-width and bidi control characters and collapse internal
   * whitespace. Used both for display cleanup and to build dedupe keys.
   */
  function normalizeCaptionText(text) {
    if (typeof text !== "string") { return ""; }
    var cleaned = text
      .replace(/[\u200B\u200C\u200D\u2060\uFEFF]/g, "")
      .replace(/[\u202A-\u202E\u2066-\u2069]/g, "")
      .replace(/\s+/g, " ")
      .trim();
    return cleaned;
  }

  /**
   * Parse YouTube `json3` timedtext payloads into backend-shaped cues:
   *
   *     { index, start_ms, end_ms, text }
   *
   * Events with no textual content (cue clear markers) are skipped and the
   * index renumbered. Missing durations default to 2000 ms.
   */
  function parseJson3(data) {
    if (!data || !Array.isArray(data.events)) { return []; }
    var cues = [];
    data.events.forEach(function (event) {
      if (!event || !Number.isFinite(event.tStartMs)) { return; }
      var text = extractEventText(event);
      if (!text) { return; }
      var duration = Number.isFinite(event.dDurationMs)
        ? Math.max(0, Math.round(event.dDurationMs)) : 2000;
      cues.push({
        index: cues.length + 1,
        start_ms: Math.round(event.tStartMs),
        end_ms: Math.round(event.tStartMs) + duration,
        text: text
      });
    });
    return cues;
  }

  /** Join `segs[].utf8`, normalize each line, drop empty lines. */
  function extractEventText(event) {
    if (!Array.isArray(event.segs)) { return ""; }
    var raw = "";
    event.segs.forEach(function (seg) {
      raw += (seg && typeof seg.utf8 === "string") ? seg.utf8 : "";
    });
    if (!raw) { return ""; }
    var lines = raw.split(/\r?\n/).map(normalizeCaptionText)
      .filter(function (line) { return line.length > 0; });
    return lines.join("\n");
  }

  /**
   * Strategy B: live caption observer. Candidates are tried in order and
   * Use all segments from the first matching layout. Requires the CC overlay to be
   * visible (user must enable captions).
   *
   * callbacks: onCaption({ text, visible, timeMs })
   */
  var CAPTION_SELECTORS = [
    ".ytp-caption-segment",
    ".captions-text span",
    "#ytp-caption-window-container .ytp-caption-segment",
    ".ytp-caption-window-container .caption-visual-inline"
  ];

  function readVisibleCaption(playerEl) {
    for (var i = 0; i < CAPTION_SELECTORS.length; i++) {
      var nodes = playerEl.querySelectorAll(CAPTION_SELECTORS[i]);
      var parts = [];
      var outer = null;
      for (var j = 0; j < nodes.length; j++) {
        var node = nodes[j];
        // A wrapper span already includes the text of its nested spans.
        if (outer && outer.contains(node)) { continue; }
        outer = node;
        var text = normalizeCaptionText(node.textContent || "");
        if (text) { parts.push(text); }
      }
      if (parts.length) { return parts.join(" "); }
    }
    return "";
  }

  function createLiveCaptionObserver(playerEl, callbacks) {
    var observer = null;
    var lastText = null;

    function sample() {
      // Rendering the translation mutates the observed player subtree too.
      var text = readVisibleCaption(playerEl);
      if (text === lastText) { return; }
      lastText = text;
      var video = playerEl.querySelector("video");
      var timeMs = video ? Math.round(video.currentTime * 1000) : null;
      callbacks.onCaption({ text: text, visible: text.length > 0, timeMs: timeMs });
    }

    return {
      start: function () {
        if (observer) { return; }
        lastText = null;
        observer = new MutationObserver(sample);
        observer.observe(playerEl, {
          childList: true,
          subtree: true,
          characterData: true
        });
        sample();
      },
      stop: function () {
        if (observer) { observer.disconnect(); observer = null; }
      }
    };
  }

  // YouTube can keep the previous player mounted while a Short loads.
  function findVideo(doc, pathname) {
    var shorts = pathname.startsWith('/shorts/');
    var scope = shorts ? doc.querySelector('ytd-reel-video-renderer[is-active]') :
      doc.querySelector('ytd-watch-flexy #movie_player');
    if (!scope && shorts && doc.querySelector('ytd-reel-video-renderer')) { return null; }
    scope = scope || doc;
    return scope.querySelector('video.html5-main-video') || scope.querySelector('video');
  }

  return {
    findVideo: findVideo,
    extractPlayerResponse: extractPlayerResponse,
    captionTracksFrom: captionTracksFrom,
    pickEnglishTrack: pickEnglishTrack,
    parseJson3: parseJson3,
    normalizeCaptionText: normalizeCaptionText,
    extractEventText: extractEventText,
    createLiveCaptionObserver: createLiveCaptionObserver,
    CAPTION_SELECTORS: CAPTION_SELECTORS
  };
});
