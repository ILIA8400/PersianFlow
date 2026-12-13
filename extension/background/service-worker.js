/**
 * PersianFlow extension — background service worker (Manifest V3).
 *
 * Deliberately minimal: MV3 workers are ephemeral, so all durable state
 * lives in chrome.storage. This worker
 *
 *   - seeds default settings on install (storage.sync);
 *   - relays the newest per-tab status from content scripts to the popup
 *     (chrome.storage.session), so the popup shows real data even right
 *     after opening;
 *   - mirrors coarse status into the toolbar badge: "!" while the local
 *     server is unreachable, "…" while translating, nothing when idle.
 */
"use strict";

importScripts("../content/settings.js");
importScripts("audio-relay.js");

var BADGE = {
  translating: { text: "…", color: "#2563eb" },
  "backend-down": { text: "!", color: "#dc2626" },
  error: { text: "!", color: "#dc2626" },
  ready: { text: "", color: "#16a34a" }
};

var audioRelay = null;
try {
  audioRelay = new self.PersianFlow.audioRelay.AudioRelay({
    offscreen: (typeof chrome !== "undefined" && chrome.offscreen) || null,
    runtime: (typeof chrome !== "undefined" && chrome.runtime) || null,
    tabs: (typeof chrome !== "undefined" && chrome.tabs) || null,
    storage: (typeof chrome !== "undefined" && chrome.storage &&
      chrome.storage.session) || null,
    tabCapture: (typeof chrome !== "undefined" && chrome.tabCapture) || null
  });
} catch (err) { /* audio mode stays unavailable — degrade gracefully */ }

chrome.runtime.onInstalled.addListener(function () {
  chrome.storage.sync.get(null, function (stored) {
    var defaults = self.PersianFlow.settings.DEFAULTS;
    var patch = {};
    Object.keys(defaults).forEach(function (key) {
      if (!Object.prototype.hasOwnProperty.call(stored, key)) {
        patch[key] = defaults[key];
      }
    });
    if (Object.keys(patch).length) {
      chrome.storage.sync.set(patch);
    }
  });
});

chrome.runtime.onMessage.addListener(function (msg, sender, respond) {
  if (!msg || typeof msg !== "object") { return false; }

  // Audio mode (Phase 5): toggle / cues / status routed by the relay.
  if (audioRelay && (msg.type || "").indexOf("pf-audio-") === 0) {
    return audioRelay.handleRuntimeMessage(msg, sender) || false;
  }

  if (msg.type === "pf-status" && sender.tab) {
    var payload = msg.payload || {};
    var tabId = sender.tab.id;
    var entry = { tabId: tabId, payload: payload, at: Date.now() };
    chrome.storage.session.get(["pfTabStatus"], function (stored) {
      var map = stored && stored.pfTabStatus ? stored.pfTabStatus : {};
      map[String(tabId)] = entry;
      chrome.storage.session.set({ pfTabStatus: map });
    });
    var badge = BADGE[payload.phase] || { text: "", color: "#6b7280" };
    chrome.action.setBadgeText({ tabId: tabId, text: badge.text });
    chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: badge.color });
    respond({ ok: true });
    return false;
  }

  if (msg.type === "pf-get-cached-status") {
    chrome.storage.session.get(["pfTabStatus"], function (stored) {
      var map = stored && stored.pfTabStatus ? stored.pfTabStatus : {};
      var entry = map[String(msg.tabId)];
      respond(entry ? entry.payload : null);
    });
    return true; // asynchronous sendResponse
  }

  return false;
});
