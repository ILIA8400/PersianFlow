/**
 * PersianFlow extension — WebVTT serialization helpers.
 *
 * Pure module: no DOM, no chrome APIs. Loaded both as a content script
 * (shared via the `PersianFlow` namespace) and in Node unit tests
 * (`require`).
 *
 * Cue shape — identical to the backend wire format used by
 * `GET /api/subtitles/sessions/{id}` and the `/ws/subtitles` `cues`
 * message:
 *
 *     { index: number, start_ms: number, end_ms: number, text: string }
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.vtt = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  /** Format integer milliseconds as a VTT timestamp `HH:MM:SS.mmm`. */
  function msToVttTime(ms) {
    ms = Math.max(0, Math.round(Number(ms) || 0));
    var h = Math.floor(ms / 3600000);
    var rest = ms % 3600000;
    var m = Math.floor(rest / 60000);
    rest = rest % 60000;
    var s = Math.floor(rest / 1000);
    var milli = rest % 1000;
    function pad(n, w) {
      var out = String(n);
      while (out.length < w) { out = "0" + out; }
      return out;
    }
    return pad(h, 2) + ":" + pad(m, 2) + ":" + pad(s, 2) + "." + pad(milli, 3);
  }

  /**
   * Serialize cues to a WebVTT document accepted by the backend parser
   * (`backend/app/subtitles/parsers.py` scans for `-->` timing lines and
   * takes every following non-blank line as cue text until a blank line).
   *
   * Cue text must therefore never contain blank lines; `buildVtt`
   * guarantees this by collapsing them. Empty cue text becomes a single
   * space, mirroring the backend writer.
   */
  function buildVtt(cues) {
    var blocks = ["WEBVTT"];
    var valid = (cues || []).filter(function (c) {
      return c && Number.isFinite(c.start_ms) && Number.isFinite(c.end_ms);
    });
    valid.forEach(function (cue, i) {
      var text = String(cue.text == null ? "" : cue.text);
      // Collapse internal blank lines so each cue stays one block.
      var lines = text.split(/\r?\n/).map(function (ln) {
        return ln.trim();
      });
      var contentLines = [];
      lines.forEach(function (ln) {
        if (ln) { contentLines.push(ln); }
      });
      if (!contentLines.length) { contentLines.push(" "); }
      blocks.push("");
      blocks.push(String(i + 1));
      blocks.push(msToVttTime(cue.start_ms) + " --> " + msToVttTime(cue.end_ms));
      contentLines.forEach(function (ln) { blocks.push(ln); });
    });
    return blocks.join("\n") + "\n";
  }

  return { msToVttTime: msToVttTime, buildVtt: buildVtt };
});
