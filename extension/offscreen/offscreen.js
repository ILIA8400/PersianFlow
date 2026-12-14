/**
 * PersianFlow extension — offscreen document controller (Phase 5).
 *
 * Bridges the service worker and the audio capturer: receives
 * pf-audio-start / pf-audio-stop messages (target "offscreen"), owns the
 * single Capturer instance, and forwards recognized cues and lifecycle
 * status back to the service worker with chrome.runtime.sendMessage.
 */
(function () {
  "use strict";

  var audio = self.PersianFlow && self.PersianFlow.audio;
  if (!audio) {
    throw new Error("PersianFlow: background/audio-capturer.js must load " +
      "before offscreen/offscreen.js");
  }

  var capturer = null;
  var activeTabId = null;

  function postToWorker(message) {
    try {
      chrome.runtime.sendMessage(message, function () {
        void chrome.runtime.lastError;   // worker may be asleep — fine
      });
    } catch (err) { /* best effort */ }
  }

  function stopCurrent() {
    if (capturer) {
      try { capturer.stop(); } catch (err) { /* already dead */ }
      capturer = null;
    }
    activeTabId = null;
  }

  chrome.runtime.onMessage.addListener(function (msg) {
    if (!msg || typeof msg !== "object" || msg.target !== "offscreen") {
      return false;
    }

    if (msg.type === "pf-audio-start") {
      stopCurrent();
      activeTabId = msg.tabId;
      var current = capturer = new audio.Capturer({
        onSegment: function (segment) {
          postToWorker({ type: "pf-audio-cue", tabId: activeTabId,
                         segment: segment });
        },
        onStatus: function (phase, detail) {
          postToWorker({ type: "pf-audio-status", tabId: activeTabId,
                         phase: phase, detail: detail || "" });
        }
      });
      capturer.start({
        chromeMediaSourceId: msg.chromeMediaSourceId,
        baseUrl: msg.baseUrl,
        translate: msg.translate,
        engine: msg.engine,
        asr: msg.asr
      }).catch(function (err) {
        if (capturer !== current) { return; }
        postToWorker({ type: "pf-audio-status", tabId: activeTabId,
                       phase: "error", detail: String(err && err.message) });
        stopCurrent();
      });
      return false;
    }

    if (msg.type === "pf-audio-stop" && msg.tabId === activeTabId) {
      stopCurrent();
      return false;
    }

    return false;
  });
})();
