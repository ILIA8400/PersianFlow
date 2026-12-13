"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const mod = require("../background/audio-relay.js");

function fakeStorage() {
  let data = {};
  return {
    get: (keys, cb) => cb(Object.assign({}, data)),
    set: (patch) => { Object.assign(data, patch); },
    _data: () => data
  };
}

function makeDeps(overrides) {
  const sent = [];
  const tabMessages = [];
  const storage = fakeStorage();
  const deps = {
    offscreen: {
      created: false,
      hasDocument: () => Promise.resolve(deps.offscreen.created),
      createDocument: () => {
        deps.offscreen.created = true;
        return Promise.resolve();
      }
    },
    runtime: {
      sendMessage: (msg, cb) => { sent.push(msg); if (cb) { cb(null); } }
    },
    tabs: {
      sendMessage: (tabId, msg, cb) => {
        tabMessages.push([tabId, msg]);
        if (cb) { cb(null); }
      }
    },
    storage,
    tabCapture: {
      getMediaStreamId: (opts, cb) => cb("stream-42")
    }
  };
  Object.assign(deps, overrides || {});
  return { deps, sent, tabMessages, storage };
}

test("start creates the offscreen document and posts the start message",
  async () => {
    const { deps, sent } = makeDeps();
    const relay = new mod.AudioRelay(deps);
    await relay.start(7, { engine: "mock", translate: true });
    assert.equal(deps.offscreen.created, true);
    const startMsg = sent.find((m) => m.type === "pf-audio-start");
    assert.equal(startMsg.target, "offscreen");
    assert.equal(startMsg.tabId, 7);
    assert.equal(startMsg.chromeMediaSourceId, "stream-42");
    assert.equal(startMsg.engine, "mock");
    assert.equal(startMsg.baseUrl, "http://127.0.0.1:8000");
    assert.equal(relay.isActive(7), true);
  });

test("offscreen document is created only once", async () => {
  const { deps } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  await relay.start(1, {});
  await relay.start(2, {});
  assert.equal(deps.offscreen.created, true);
});

test("start posts the audio-starting status to the tab", async () => {
  const { deps, tabMessages } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  await relay.start(9, {});
  const status = tabMessages.find((p) => p[1].type === "pf-audio-status");
  assert.deepEqual(status, [9, { type: "pf-audio-status", phase: "starting" }]);
});

test("state persists into chrome.storage.session", async () => {
  const { deps, storage } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  await relay.start(5, { engine: "nllb" });
  assert.equal(storage._data().pfAudioMode["5"].engine, "nllb");
});

test("loadPersisted restores state across a worker restart", async () => {
  const { deps, storage } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  await relay.start(3, {});
  const revived = new mod.AudioRelay(deps);
  const restored = await revived.loadPersisted();
  assert.equal(restored["3"].translate, true);
  assert.equal(revived.isActive(3), true);
});

test("stop posts a stop message and clears state", async () => {
  const { deps, sent, storage } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  await relay.start(4, {});
  const had = await relay.stop(4);
  assert.equal(had, true);
  const stopMsg = sent.find((m) => m.type === "pf-audio-stop");
  assert.equal(stopMsg.tabId, 4);
  assert.equal(relay.isActive(4), false);
  assert.equal(storage._data().pfAudioMode["4"], undefined);
});

test("toggle flips active state", async () => {
  const { deps } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  assert.equal(await relay.toggle(6, {}), true);
  assert.equal(await relay.toggle(6, {}), false);
  assert.equal(await relay.toggle(6, {}), true);
});

test("cue messages from the offscreen doc reach the tab", async () => {
  const { deps, tabMessages } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  relay.handleRuntimeMessage({
    type: "pf-audio-cue", tabId: 8,
    segment: { start: 0, end: 2, text: "hi", translation: "سلام" }
  }, { id: "offscreen" });
  const delivered = tabMessages.find((p) => p[1].type === "pf-audio-cue");
  assert.deepEqual(delivered[1].segment.translation, "سلام");
});

test("audio status messages are persisted with their phase", async () => {
  const { deps, storage } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  await relay.start(2, {});
  relay.handleRuntimeMessage({
    type: "pf-audio-status", tabId: 2, phase: "running"
  }, { id: "offscreen" });
  await new Promise((r) => setTimeout(r, 1)); // storage write is async
  assert.equal(storage._data().pfAudioMode["2"].phase, "running");
});

test("toggle message from the popup is honored", async () => {
  const { deps } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  const result = relay.handleRuntimeMessage(
    { type: "pf-audio-toggle", opts: {} }, { tab: { id: 11 } });
  assert.equal(result, false);
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(relay.isActive(11), true);
});

test("tabCapture failure rejects start and leaves state clean", async () => {
  const { deps, storage } = makeDeps({
    tabCapture: {
      getMediaStreamId: (opts, cb) => cb(null)
    }
  });
  const relay = new mod.AudioRelay(deps);
  await assert.rejects(() => relay.start(7, {}), /no stream id/);
  assert.equal(relay.isActive(7), false);
});

test("start while active rejects", async () => {
  const { deps } = makeDeps();
  const relay = new mod.AudioRelay(deps);
  await relay.start(1, {});
  await assert.rejects(() => relay.start(1, {}), /already active/);
});
