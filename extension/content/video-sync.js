/**
 * PersianFlow extension — overlay synchronization against `video.currentTime`.
 *
 * `video.currentTime` is the single source of truth for what is on screen
 * (roadmap rule), so cues are selected purely by absolute time — playback
 * speed is therefore transparent, and seek/pause/resume need no special
 * state machine:
 *
 *   - play/pause: the clock keeps or freezes the same value, so the same
 *     cue stays selected (overlay holds through pauses);
 *   - seek: the next tick simply selects the cue at the new position;
 *   - ratechange: absolute timestamps are unaffected.
 *
 * The loop is driven by requestAnimationFrame while the tab is visible and
 * additionally by `timeupdate`/`seeked`/`pause`/`play`/`ratechange` events
 * for immediate reaction. `requestFrame` is injectable so unit tests can
 * drive the controller deterministically without a real browser.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.sync = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var EMPTY_CUES = [];

  /**
   * The cue visible at `timeMs` (start inclusive, end exclusive). When
   * several cues overlap, the one starting latest wins — this matches how
   * stacked YouTube caption lines should read. Returns null in gaps.
   */
  function selectActiveCue(cues, timeMs) {
    var list = cues || EMPTY_CUES;
    var best = null;
    for (var i = 0; i < list.length; i++) {
      var cue = list[i];
      if (!cue) { continue; }
      if (cue.start_ms <= timeMs && timeMs < cue.end_ms) {
        if (best === null || cue.start_ms > best.start_ms) { best = cue; }
      }
    }
    return best;
  }

  /**
   * Binds a cue list to a <video> element and reports active-cue changes.
   *
   * options: { onActiveChange(cue|null), requestFrame(cb) }
   */
  function SyncController(videoEl, options) {
    this._video = videoEl;
    this._options = options || {};
    this._cues = EMPTY_CUES;
    this._active = undefined; // undefined = never evaluated
    this._running = false;
    this._requestFrame = options && options.requestFrame
      ? options.requestFrame
      : function (cb) { requestAnimationFrame(cb); };

    var self = this;
    this._onVideoEvent = function () { self._evaluate(); };
    ["play", "pause", "seeking", "seeked", "ratechange", "timeupdate"]
      .forEach(function (name) {
        videoEl.addEventListener(name, self._onVideoEvent);
      });
  }

  SyncController.prototype._evaluate = function () {
    if (!this._running) { return; }
    var timeMs = Math.round((this._video.currentTime || 0) * 1000) - (this.delayMs || 0);
    var cue = selectActiveCue(this._cues, timeMs);
    if (cue !== this._active) {
      this._active = cue;
      if (this._options.onActiveChange) {
        this._options.onActiveChange(cue);
      }
    }
  };

  SyncController.prototype._loop = function () {
    if (!this._running) { return; }
    this._evaluate();
    this._requestFrame(this._loop.bind(this));
  };

  /** Install a new cue list and re-evaluate immediately. */
  SyncController.prototype.setCues = function (cues) {
    this._cues = cues || EMPTY_CUES;
    this._active = undefined;
    this._evaluate();
  };

  SyncController.prototype.start = function () {
    if (this._running) { return; }
    this._running = true;
    this._loop();
  };

  SyncController.prototype.stop = function () {
    this._running = false;
    this._active = undefined;
  };

  SyncController.prototype.destroy = function () {
    this.stop();
    var videoEl = this._video;
    if (videoEl.removeEventListener) {
      videoEl.removeEventListener("play", this._onVideoEvent);
      videoEl.removeEventListener("pause", this._onVideoEvent);
      videoEl.removeEventListener("seeking", this._onVideoEvent);
      videoEl.removeEventListener("seeked", this._onVideoEvent);
      videoEl.removeEventListener("ratechange", this._onVideoEvent);
      videoEl.removeEventListener("timeupdate", this._onVideoEvent);
    }
  };

  return {
    selectActiveCue: selectActiveCue,
    SyncController: SyncController
  };
});
