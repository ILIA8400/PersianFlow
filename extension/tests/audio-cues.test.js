"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const mod = require("../content/audio-cues.js");

/** Minimal DOM double: createElement/getElementById/body enough for the box. */
function fakeDoc() {
  const ids = {};
  const head = {
    _tags: [],
    appendChild: function (child) { this._tags.push(child); }
  };
  const doc = {
    createElement: (tag) => ({
      tagName: tag, className: "", id: "", style: {}, textContent: "",
      children: [], isConnected: true,
      setAttribute: function () {},
      appendChild: function (child) { this.children.push(child); }
    }),
    getElementById: (id) => ids[id] ||
      (head._tags.find((t) => t.id === id) || null),
    querySelector: () => null,
    body: { tagName: "body", children: [], appendChild: function (c) {
      this.children.push(c); } },
    head: head
  };
  ids.movie_player = Object.assign(doc.createElement("div"),
    { id: "movie_player", children: [], appendChild: function (c) {
      this.children.push(c); } });
  return doc;
}

function fakeTimers() {
  const pending = [];
  return {
    setTimeout: (fn, ms) => { const id = { fn, ms }; pending.push(id); return id; },
    clearTimeout: (id) => {
      const i = pending.indexOf(id);
      if (i !== -1) { pending.splice(i, 1); }
    },
    run: () => { const due = pending.splice(0, pending.length);
      due.forEach((t) => t.fn()); },
    pending: () => pending
  };
}

function fakeRuntime() {
  const listeners = [];
  const messages = [];
  return {
    onMessage: {
      addListener: (fn) => listeners.push(fn),
      removeListener: (fn) => {
        const i = listeners.indexOf(fn);
        if (i !== -1) { listeners.splice(i, 1); }
      }
    },
    push: (msg) => listeners.forEach((fn) => fn(msg, {}, () => {})),
    messages: () => messages
  };
}

function makeBox(settings) {
  const doc = fakeDoc();
  const timers = fakeTimers();
  const runtime = fakeRuntime();
  const box = new mod.LiveCueBox({
    doc: doc, runtime: runtime, timer: timers
  });
  box.attach(settings || {
    enabled: true, overlayMode: "translation", fontSize: 28,
    textColor: "#ffffff", bgColor: "#000000", bgOpacity: 0.75,
    offsetY: 56
  });
  return { box, doc, timers, runtime };
}

test("a cue message renders the Persian translation", () => {
  const { box } = makeBox();
  box.showCue({ start: 0, end: 2.5, text: "hello there",
                translation: "سلام و درود" });
  assert.equal(box.isVisible(), true);
  assert.equal(box._element.textContent, "سلام و درود");
  assert.match(box._element.style.bottom, /px$/);
  assert.equal(box._element.style.zIndex, "2147483646");
});

test("cues expire after their duration plus linger", () => {
  const { box, timers } = makeBox();
  box.showCue({ start: 0, end: 2.0, text: "hi", translation: "سلام" });
  // 2.0s + 0.6s linger -> clears after 2600 ms
  const clear = timers.pending().find((t) => t.ms === 2600);
  assert.ok(clear, "clear timer for duration+linger scheduled");
  clear.fn();
  assert.equal(box._element.textContent, "");
  assert.equal(box.isVisible(), false);
});

test("very short cues stay readable for the minimum time", () => {
  const ctx = makeBox();
  ctx.box.showCue({ start: 0, end: 0.3, text: "ok", translation: "باشه" });
  assert.ok(ctx.timers.pending().some((t) => t.ms === 2100));
});

test("a newer cue replaces the previous timer (one live timer)", () => {
  const { box, timers } = makeBox();
  box.showCue({ start: 0, end: 4, text: "one", translation: "یک" });
  box.showCue({ start: 4, end: 5, text: "two", translation: "دو" });
  const clears = timers.pending().filter((t) => t.fn.toString().indexOf(
    "_element") !== -1 || true);
  assert.equal(timers.pending().length, 1);
  assert.equal(box._element.textContent, "دو");
});

test("bilingual mode shows the English line under the Persian", () => {
  const { box } = makeBox({ enabled: true, overlayMode: "bilingual",
    fontSize: 28, textColor: "#ffffff", bgColor: "#000000",
    bgOpacity: 0.75, offsetY: 56 });
  box.showCue({ start: 0, end: 2, text: "hello",
                translation: "سلام" });
  assert.equal(box._element.children.length, 2);
  assert.equal(box._element.children[0].className, "pf-audio-fa");
  assert.equal(box._element.children[1].className, "pf-audio-sub");
  assert.equal(box._element.children[1].textContent, "hello");
});

test('audio normalizes the Persian translation and retains the original line', () => {
  const { box } = makeBox({ enabled: true, overlayMode: 'bilingual' });
  box.showCue({start: 0, end: 2, text: 'كتاب', translation: 'يك كتاب'});
  assert.equal(box._element.children[0].textContent, 'یک کتاب');
  assert.equal(box._element.children[1].textContent, 'كتاب');
});

test("disabled settings suppress the cue entirely", () => {
  const { box, timers } = makeBox({ enabled: false,
    overlayMode: "translation", fontSize: 28 });
  box.showCue({ start: 0, end: 2, text: "x", translation: "چی" });
  assert.equal(box.isShown(), false);
  assert.equal(timers.pending().length, 0);
});

test("runtime pf-audio-cue messages drive the box", () => {
  const { box, runtime } = makeBox();
  runtime.push({ type: "pf-audio-cue",
    segment: { start: 0, end: 1, text: "go", translation: "برو" } });
  assert.equal(box._element.textContent, "برو");
  runtime.push({ type: "pf-audio-status", phase: "stopped" });
  assert.equal(box._element.textContent, "");
});

test("clearAll drops timers and text; detach removes the listener", () => {
  const { box, timers, runtime } = makeBox();
  box.showCue({ start: 0, end: 9, text: "long", translation: "بلند" });
  assert.equal(timers.pending().length, 1);
  box.clearAll();
  assert.equal(timers.pending().length, 0);
  assert.equal(box._element.textContent, "");
  box.detach();
  runtime.push({ type: "pf-audio-cue",
    segment: { start: 0, end: 1, text: "go", translation: "برو" } });
  assert.equal(box._element.textContent, "");
});

test("cues without translation fall back to the source text", () => {
  const { box } = makeBox();
  box.showCue({ start: 0, end: 2, text: "plain english" });
  assert.equal(box._element.textContent, "plain english");
});

test("empty cues are ignored", () => {
  const { box, timers } = makeBox();
  box.showCue({ start: 0, end: 2, text: "", translation: "" });
  assert.equal(box.isShown(), false);
  assert.equal(timers.pending().length, 0);
});

test("injectStyles is idempotent", () => {
  const doc = fakeDoc();
  mod.injectStyles(doc);
  mod.injectStyles(doc);
  assert.equal(doc.head._tags.length, 1);
});
