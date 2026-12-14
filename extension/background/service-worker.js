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
importScripts("../content/vtt.js", "../content/backend-client.js");
importScripts('../content/discovery.js');
async function client() {
  return new self.PersianFlow.backend.BackendClient({baseUrl: await discoverPersianFlow()});
}
chrome.commands.onCommand.addListener(async function (command) {
  if (command === 'toggle-persian') {
    const settings = await chrome.storage.sync.get({enabled: true});
    await chrome.storage.sync.set({enabled: !settings.enabled});
  }
});

chrome.runtime.onConnect.addListener(function (port) {
  if (port.name !== "pf-subtitles" || !port.sender.tab ||
      port.sender.origin !== "https://www.youtube.com") { return; }
  var controller = new AbortController();
  port.onDisconnect.addListener(function () { controller.abort(); });
  function send(message) {
    if (!controller.signal.aborted) { port.postMessage(message); }
  }
  port.onMessage.addListener(function start(message) {
    port.onMessage.removeListener(start);
    client().then(backend => backend.translateCuesProgressive(message.cues, {
      signal: controller.signal,
      engine: message.engine,
      onProgress: function (done, total) { send({done: done, total: total}); }
    })).then(function (result) { send({result: result}); }, function (err) {
      send({error: err.message, kind: err.kind});
    });
  });
});

var BADGE = {
  translating: { text: "…", color: "#2563eb" },
  "backend-down": { text: "!", color: "#dc2626" },
  error: { text: "!", color: "#dc2626" },
  ready: { text: "", color: "#16a34a" }
};

let historyWrite = Promise.resolve();
chrome.runtime.onMessage.addListener((msg, sender) => {
  if (msg?.type !== 'pf-history' || sender.origin !== 'https://www.youtube.com' ||
      !/^[\w-]{11}$/.test(msg.id) || !Array.isArray(msg.cues)) return;
  historyWrite = historyWrite.then(async () => {
    if (!(await chrome.storage.sync.get('history')).history) return;
    const {pfHistory = []} = await chrome.storage.local.get('pfHistory');
    const records = [{id:msg.id, title:msg.title, cues:msg.cues}, ...pfHistory.filter(r => r.id !== msg.id)].slice(0, 30);
    while (records.length && new Blob([JSON.stringify(records)]).size > 6000000) records.pop();
    if (records.length) await chrome.storage.local.set({pfHistory: records});
  }).catch(() => {});
});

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

var audioReady = audioRelay ? audioRelay.loadPersisted() : Promise.resolve();
chrome.tabs.onRemoved.addListener(function (id) {
  chrome.storage.session.remove("pfTabStatus:" + id);
  audioReady.then(function () {
    if (audioRelay && audioRelay.isActive(id)) { audioRelay.stop(id); }
  });
});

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
  if (msg.type === 'pf-check-service' && sender.origin === 'https://www.youtube.com') {
    client().then(c => c.health()).then(h => respond(h.status === 'ok'), () => respond(false));
    return true;
  }

  // Content-script fetch uses YouTube's origin. Only relay these two fixed
  // localhost operations from our own YouTube content scripts.
  if (msg.type === "pf-live-translate" || msg.type === "pf-session") {
    if (!sender.tab || sender.origin !== "https://www.youtube.com") { return false; }
    var job;
    if (msg.type === "pf-session" && /^[a-f0-9]{12}$/.test(msg.id)) {
      job = client().then(backend => backend.fetchSessionCues(msg.id));
    } else if (msg.type === "pf-live-translate" && typeof msg.text === "string" && msg.text.length <= 5000) {
      job = client().then(backend => backend.translateLiveCaption(msg.text, {engine: msg.engine}));
    } else {
      respond({error: "Invalid caption request"});
      return false;
    }
    job.then(function (data) { respond({data: data}); }, function (err) {
      respond({error: err.message, kind: err.kind});
    });
    return true;
  }

  // Audio mode (Phase 5): toggle / cues / status routed by the relay.
  if (audioRelay && (msg.type || "").indexOf("pf-audio-") === 0) {
    if (msg.type === "pf-audio-toggle" && msg.tabId) {
      audioReady.then(async function () { return audioRelay.toggle(msg.tabId, {...msg.opts, baseUrl: await discoverPersianFlow()}); })
        .then(function (active) { respond({active: active}); },
          function (err) { respond({error: err.message}); });
      return true;
    }
    audioReady.then(function () { audioRelay.handleRuntimeMessage(msg, sender); });
    return false;
  }

  if (msg.type === "pf-status" && sender.tab) {
    var payload = msg.payload || {};
    var tabId = sender.tab.id;
    var entry = { tabId: tabId, payload: payload, at: Date.now() };
    chrome.storage.session.set({["pfTabStatus:" + tabId]: entry});
    if (audioRelay && (payload.phase === "disabled" || payload.phase === "not-watch-page")) {
      audioReady.then(function () { if (audioRelay.isActive(tabId)) { audioRelay.stop(tabId); } });
    }
    var badge = BADGE[payload.phase] || { text: "", color: "#6b7280" };
    chrome.action.setBadgeText({ tabId: tabId, text: badge.text });
    chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: badge.color });
    respond({ ok: true });
    return false;
  }

  if (msg.type === "pf-get-cached-status") {
    var key = "pfTabStatus:" + msg.tabId;
    chrome.storage.session.get([key], function (stored) {
      var entry = stored && stored[key];
      respond(entry ? entry.payload : null);
    });
    return true; // asynchronous sendResponse
  }

  return false;
});
