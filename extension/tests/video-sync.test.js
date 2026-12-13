"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const sync = require("../content/video-sync.js");

const CUES = [
  { index: 1, start_ms: 0, end_ms: 1000, text: "first" },
  { index: 2, start_ms: 1000, end_ms: 2000, text: "second" },
  { index: 3, start_ms: 4000, end_ms: 6000, text: "third" }
];

test("selectActiveCue treats start as inclusive and end as exclusive", () => {
  assert.equal(sync.selectActiveCue(CUES, 0).text, "first");
  assert.equal(sync.selectActiveCue(CUES, 999).text, "first");
  assert.equal(sync.selectActiveCue(CUES, 1000).text, "second");
  assert.equal(sync.selectActiveCue(CUES, 2000), null); // end of cue 2
});

test("selectActiveCue returns null inside gaps", () => {
  assert.equal(sync.selectActiveCue(CUES, 3500), null);
});

test("selectActiveCue returns null before the first and after the last cue", () => {
  assert.equal(sync.selectActiveCue(CUES, -10), null);
  assert.equal(sync.selectActiveCue(CUES, 7000), null);
});

test("selectActiveCue resolves overlaps to the most recent start", () => {
  const overlapping = [
    { index: 1, start_ms: 0, end_ms: 5000, text: "long" },
    { index: 2, start_ms: 2000, end_ms: 3000, text: "recent" }
  ];
  assert.equal(sync.selectActiveCue(overlapping, 1000).text, "long");
  assert.equal(sync.selectActiveCue(overlapping, 2500).text, "recent");
  assert.equal(sync.selectActiveCue(overlapping, 4000).text, "long");
});

test("selectActiveCue handles null and malformed input", () => {
  assert.equal(sync.selectActiveCue(null, 100), null);
  assert.equal(sync.selectActiveCue([null, {}], 100), null);
});

/** Minimal <video> stand-in with event listener bookkeeping. */
function fakeVideo() {
  return {
    currentTime: 0,
    listeners: {},
    addEventListener(name, fn) {
      (this.listeners[name] = this.listeners[name] || []).push(fn);
    },
    removeEventListener(name, fn) {
      const list = this.listeners[name] || [];
      const idx = list.indexOf(fn);
      if (idx !== -1) { list.splice(idx, 1); }
    },
    fire(name) {
      (this.listeners[name] || []).slice().forEach((fn) => fn());
    }
  };
}

/** Deterministic requestAnimationFrame queue. */
function fakeFrames() {
  const queue = [];
  return {
    requestFrame(cb) { queue.push(cb); },
    /** Run exactly one frame: callbacks registered before this frame. */
    step() { const batch = queue.splice(0); batch.forEach((cb) => cb()); },
    pending() { return queue.length; }
  };
}

function controller() {
  const video = fakeVideo();
  const frames = fakeFrames();
  const seen = [];
  const ctrl = new sync.SyncController(video, {
    onActiveChange: (cue) => seen.push(cue),
    requestFrame: frames.requestFrame
  });
  return { video, frames, seen, ctrl };
}

test("SyncController reports the active cue while playing", () => {
  const ctx = controller();
  ctx.ctrl.setCues(CUES);
  ctx.ctrl.start();
  ctx.video.currentTime = 0.5;
  ctx.frames.step();
  assert.deepEqual(ctx.seen.map((c) => c && c.text), ["first"]);

  // same position -> no repeated events (pause/resume keep the overlay)
  ctx.video.fire("pause");
  ctx.frames.step();
  assert.equal(ctx.seen.length, 1);
  ctx.video.fire("play");
  ctx.frames.step();
  assert.equal(ctx.seen.length, 1);
});

test("SyncController follows seeks immediately", () => {
  const ctx = controller();
  ctx.ctrl.setCues(CUES);
  ctx.ctrl.start();
  ctx.video.currentTime = 0.5;
  ctx.frames.step();

  ctx.video.currentTime = 5; // seek forward into "third"
  ctx.video.fire("seeked");
  assert.deepEqual(ctx.seen.map((c) => c && c.text), ["first", "third"]);

  ctx.video.currentTime = 0; // seek back to the start
  ctx.video.fire("seeking");
  assert.deepEqual(ctx.seen.map((c) => c && c.text),
    ["first", "third", "first"]);

  ctx.video.currentTime = 3; // seek into a gap
  ctx.video.fire("timeupdate");
  assert.deepEqual(ctx.seen.map((c) => c && c.text),
    ["first", "third", "first", null]);
});

test("SyncController is speed independent (absolute time only)", () => {
  const ctx = controller();
  ctx.video.currentTime = 4.5;   // seek before the cues are installed
  ctx.ctrl.setCues(CUES);        // evaluates immediately: "third"
  ctx.ctrl.start();
  ctx.video.fire("ratechange"); // playbackRate changed - no effect
  ctx.video.fire("timeupdate");
  ctx.frames.step();
  assert.deepEqual(ctx.seen.map((c) => c && c.text), ["third"]);
});

test("SyncController.stop freezes evaluation and clears state", () => {
  const ctx = controller();
  ctx.ctrl.setCues(CUES);
  ctx.ctrl.start();
  ctx.video.currentTime = 0.5;
  ctx.frames.step();
  assert.equal(ctx.seen.length, 1);

  ctx.ctrl.stop();
  ctx.video.currentTime = 5;
  ctx.frames.step();
  assert.equal(ctx.seen.length, 1); // nothing more delivered
});

test("SyncController.setCues re-evaluates and can replace the cue list", () => {
  const ctx = controller();
  ctx.ctrl.start();               // no cues yet -> gap -> null emitted
  ctx.ctrl.setCues(CUES);        // -> "first"
  ctx.video.currentTime = 0.2;
  ctx.frames.step();              // same cue: no new emission
  assert.deepEqual(ctx.seen.map((c) => c && c.text), [null, "first"]);

  ctx.ctrl.setCues([{ index: 1, start_ms: 0, end_ms: 1000, text: "swap" }]);
  assert.deepEqual(ctx.seen.map((c) => c && c.text),
    [null, "first", "swap"]);
});

test("SyncController.destroy removes its video listeners", () => {
  const ctx = controller();
  ctx.ctrl.setCues(CUES);
  ctx.ctrl.start();
  ctx.ctrl.destroy();
  assert.equal(ctx.video.listeners.seeked.filter(Boolean).length, 0);
});
