/**
 * PersianFlow extension — RTL Persian overlay.
 *
 * Renders translated cues inside the YouTube player container. The
 * container (not the <video> element) is the anchor, so the overlay
 * survives YouTube's fullscreen mode (the player is the element that
 * goes fullscreen) and theater mode. `relayout()` adapts to player
 * resizes; main.js wires it to ResizeObserver/fullscreen events.
 *
 * The overlay is purely presentational: it never reads the video clock
 * and never talks to the backend.
 */
(function (root, factory) {
  "use strict";
  // Dependencies are resolved HERE, in the environment-aware wrapper —
  // the only place where `root`, `module` and `require` are in scope —
  // and are passed into the factory as parameters, so the factory body
  // never references environment globals (canonical UMD-with-deps form).
  var settingsMod = (typeof module === "object" && module.exports)
    ? require("./settings.js")
    : (root.PersianFlow && root.PersianFlow.settings);
  if (!settingsMod) {
    throw new Error(
      "PersianFlow: content/settings.js must run before " +
      "content/overlay.js (see manifest.json script order).");
  }
  if (typeof module === "object" && module.exports) {
    module.exports = factory(settingsMod);
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.overlay = factory(settingsMod);
})(typeof self !== "undefined" ? self : this, function (settingsMod) {
  "use strict";

  function hexToRgba(hex, opacity) {
    var r = parseInt(hex.slice(1, 3), 16);
    var g = parseInt(hex.slice(3, 5), 16);
    var b = parseInt(hex.slice(5, 7), 16);
    return "rgba(" + r + "," + g + "," + b + "," + opacity + ")";
  }

  /** Compute the effective font size for a player width (responsive cap). */
  function effectiveFontSize(requestedPx, playerWidth) {
    var width = Math.max(0, playerWidth || 0);
    // Responsive cap: roughly width/22, floored at 12 px so the cap never
    // becomes unreadable itself. The user's requested size always wins
    // while it fits the cap.
    var cap = Math.max(12, Math.round(width / 22));
    return Math.min(requestedPx, cap);
  }

  // YouTube moves CC and fades its controls even while a cue stays on screen.
  function trackCaptions(player, box, base) {
    var view = box.ownerDocument && box.ownerDocument.defaultView;
    if (!view || !view.requestAnimationFrame) { return function () {}; }
    var frame;
    function place() {
      if (!box.isConnected) { return; }
      var bottom = base;
      var controls = player.querySelector('.ytp-chrome-bottom, .ytp-chrome-controls');
      var captions = player.querySelectorAll('.caption-window, .ytp-caption-segment, .caption-visual-inline');
      if (controls || captions.length) {
        var bounds = player.getBoundingClientRect();
        var scale = bounds.height / player.clientHeight || 1;
        var height = box.offsetHeight;
        var limit = Math.max(0, player.clientHeight - height - 4);
        // Reserve space from the toolbar up, including the seek bar above it.
        if (controls && controls.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) {
          var bar = controls.getBoundingClientRect();
          if (bar.height && bar.bottom > bounds.top && bar.top < bounds.bottom) {
            bottom = Math.max(bottom, Math.ceil((bounds.bottom - bar.top) / scale + 12));
          }
        }
        var ranges = [];
        captions.forEach(function (node) {
          if (!node.textContent.trim() || !node.checkVisibility({
            checkOpacity: true, checkVisibilityCSS: true
          })) { return; }
          var rect = node.getBoundingClientRect();
          if (!rect.height || rect.bottom <= bounds.top || rect.top >= bounds.bottom) { return; }
          ranges.push({ low: (bounds.bottom - rect.bottom) / scale - height - 10,
            high: (bounds.bottom - rect.top) / scale + 10 });
        });
        ranges.sort(function (a, b) { return a.low - b.low; });
        ranges.forEach(function (range) {
          if (bottom > range.low && bottom < range.high) { bottom = Math.ceil(range.high); }
        });
        bottom = Math.min(bottom, limit);
      }
      var value = bottom + 'px';
      if (box.style.bottom !== value) { box.style.bottom = value; }
      frame = view.requestAnimationFrame(place);
    }
    place();
    return function () { view.cancelAnimationFrame(frame); };
  }

  function Overlay(playerEl, settings, doc) {
    this._player = playerEl;
    this._doc = doc || document;
    this._settings = settingsMod.validateSettings(settings);
    this._root = null;
    this._box = null;
    this._pill = null;
    this._visible = false;
    this._pillText = "";
    this._build();
  }

  Overlay.prototype._build = function () {
    var doc = this._doc;
    this._root = doc.createElement("div");
    this._root.className = "pf-overlay-root";

    this._box = doc.createElement("div");
    this._box.className = "pf-overlay-box";

    this._pill = doc.createElement("div");
    this._pill.className = "pf-pill";

    this._root.appendChild(this._box);
    this._root.appendChild(this._pill);
    this._player.appendChild(this._root);
    this.applySettings(this._settings);
    this.relayout();
  };

  Overlay.prototype.applySettings = function (settings) {
    this._settings = settingsMod.validateSettings(settings);
    var s = this._settings;
    var style = this._box.style;
    // Keep CC running so the live observer can still read each new line.
    this._root.classList.toggle('pf-persian-only', s.overlayMode === 'persian-only');
    this._root.style.position = "absolute";
    this._root.style.inset = "0";
    this._root.style.pointerEvents = "none";
    this._root.style.zIndex = "2147483000";
    this._root.style.overflow = "hidden";

    style.position = "absolute";
    style.left = "50%";
    style.transform = "translateX(-50%)";
    if (s.position === "top") {
      style.top = s.offsetY + "px";
      style.bottom = "auto";
    } else {
      style.bottom = s.offsetY + "px";
      style.top = "auto";
    }
    style.maxWidth = "90%";
    style.width = "max-content";
    style.boxSizing = "border-box";
    style.padding = "8px 16px";
    style.background = hexToRgba(s.bgColor, s.bgOpacity);
    style.borderRadius = "6px";
    style.color = s.textColor;
    style.fontFamily = settingsMod.fontStack(s.fontPreset);
    style.lineHeight = "1.35";
    style.textAlign = "center";
    style.whiteSpace = "pre-wrap";
    style.overflowWrap = "break-word";
    style.pointerEvents = "none";
    style.direction = "rtl";
    style.visibility = this._visible ? "visible" : "hidden";
    style.opacity = this._visible ? "1" : "0";
    style.transition = "opacity 120ms linear";

    var pillStyle = this._pill.style;
    pillStyle.position = "absolute";
    pillStyle.top = "12px";
    if (s.position === "top") { pillStyle.top = ""; pillStyle.bottom = "12px"; }
    pillStyle.right = "12px";
    pillStyle.padding = "4px 10px";
    pillStyle.background = "rgba(0,0,0,0.7)";
    pillStyle.color = "#e6edf3";
    pillStyle.fontSize = "12px";
    pillStyle.fontFamily = "system-ui, 'Segoe UI', sans-serif";
    pillStyle.borderRadius = "999px";
    pillStyle.pointerEvents = "none";
    pillStyle.direction = "ltr";
    pillStyle.visibility = this._pillText ? "visible" : "hidden";

    this.relayout();
    if (this._visible) { this.show(this._lastPayload || {}); }
  };

  Overlay.prototype.relayout = function () {
    var width = this._player.clientWidth || 0;
    var size = effectiveFontSize(this._settings.fontSize, width);
    this._box.style.fontSize = size + "px";
  };

  Overlay.prototype._render = function (payload) {
    var doc = this._doc;
    this._box.textContent = "";
    var s = this._settings;

    if (s.overlayMode === "bilingual" && payload.source) {
      var sourceEl = doc.createElement("span");
      sourceEl.className = "pf-line pf-source";
      sourceEl.style.display = "block";
      sourceEl.style.direction = "ltr";
      sourceEl.style.unicodeBidi = "plaintext";
      sourceEl.style.fontSize = "0.62em";
      sourceEl.style.opacity = "0.82";
      sourceEl.style.marginBottom = "2px";
      sourceEl.textContent = payload.source;
      this._box.appendChild(sourceEl);
    }
    var translation = String(payload.translation || "");
    translation.split("\n").forEach(function (line) {
      var el = doc.createElement("span");
      el.className = "pf-line";
      el.lang = "fa";
      el.style.display = "block";
      el.style.unicodeBidi = "plaintext";
      el.textContent = line;
      this._box.appendChild(el);
    }, this);
  };

  Overlay.prototype.show = function (payload) {
    this._lastPayload = payload || {};
    this._render(this._lastPayload);
    this._visible = true;
    this._box.style.visibility = "visible";
    this._box.style.opacity = "1";
    if (this._stopTracking) { this._stopTracking(); }
    this._stopTracking = this._settings.position === "bottom"
      ? trackCaptions(this._player, this._box, this._settings.offsetY) : null;
  };

  Overlay.prototype.hide = function () {
    if (this._stopTracking) { this._stopTracking(); this._stopTracking = null; }
    this._visible = false;
    this._box.style.opacity = "0";
    this._box.style.visibility = "hidden";
  };

  /** Status pill: translation progress or short error notices. */
  Overlay.prototype.setPill = function (text) {
    this._pillText = text ? String(text) : "";
    if (this._pillText) {
      this._pill.textContent = this._pillText;
      this._pill.style.visibility = "visible";
    } else {
      this._pill.style.visibility = "hidden";
    }
  };

  Overlay.prototype.destroy = function () {
    this.hide();
    this.setPill("");
    if (this._root && this._root.parentNode) {
      this._root.parentNode.removeChild(this._root);
    }
    this._root = null;
  };

  return { Overlay: Overlay, trackCaptions: trackCaptions, effectiveFontSize: effectiveFontSize, hexToRgba: hexToRgba };
});
