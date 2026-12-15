"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const captions = require("../content/caption-capture.js");

test("Shorts waits for the active video instead of using a previous player", () => {
  const previous = {}, current = {};
  let active = null;
  const doc = { querySelector(selector) {
    return selector.endsWith('[is-active]') ? active : previous;
  }};
  assert.equal(captions.findVideo(doc, '/shorts/abc'), null);
  active = {querySelector: () => null};
  assert.equal(captions.findVideo(doc, '/shorts/abc'), null);
  active = {querySelector: () => current};
  assert.equal(captions.findVideo(doc, '/shorts/abc'), current);
});

test("watch pages prefer the main player over a preview video", () => {
  const main = {}, preview = {};
  const doc = { querySelector: selector => selector === 'ytd-watch-flexy #movie_player'
    ? {querySelector: () => main} : preview };
  assert.equal(captions.findVideo(doc, '/watch'), main);
});

test("invalid events do not discard later captions", () => {
  const segs = [{utf8: 'hello'}];
  assert.deepEqual(captions.parseJson3({events: [null, {tStartMs: NaN, segs},
    {tStartMs: 100, dDurationMs: Infinity, segs}]}),
    [{index: 1, start_ms: 100, end_ms: 2100, text: 'hello'}]);
});

test("English track selection requires a complete language subtag", () => {
  assert.equal(captions.pickEnglishTrack([{languageCode: 'enochian'}]), null);
});

test("live captions include every line and update when only the second line changes", (t) => {
  const previous = global.MutationObserver;
  t.after(() => { global.MutationObserver = previous; });
  let mutate;
  global.MutationObserver = class {
    constructor(fn) { mutate = fn; }
    observe() {}
    disconnect() {}
  };
  const span = textContent => ({ textContent, contains: () => false });
  const lines = [span("First"), span(" "), span("second.")];
  const nested = [span("New"), span("line")];
  const wrapper = {textContent: "New line", contains: node => nested.includes(node)};
  const player = {
    querySelector: () => null,
    querySelectorAll: selector => selector === ".ytp-caption-segment" ? lines :
      [wrapper, ...nested, span("again.")]
  };
  const seen = [];
  const observer = captions.createLiveCaptionObserver(player, {
    onCaption: sample => seen.push(sample.text)
  });
  observer.start();
  lines[2].textContent = "second sentence.";
  mutate();
  mutate();
  lines.length = 0;
  mutate();
  observer.stop();
  assert.deepEqual(seen, ["First second.", "First second sentence.", "New line again."]);
});

test("overlay writes cannot re-emit an unchanged live caption", (t) => {
  let mutate;
  const previous = global.MutationObserver;
  t.after(() => { global.MutationObserver = previous; });
  global.MutationObserver = class {
    constructor(fn) { mutate = fn; }
    observe() {}
    disconnect() {}
  };
  let text = "hello";
  const player = {
    querySelector: () => null,
    querySelectorAll: () => [{ textContent: text }]
  };
  const seen = [];
  const observer = captions.createLiveCaptionObserver(player, {
    onCaption: sample => seen.push(sample.text)
  });
  observer.start();
  for (let i = 0; i < 1000; i++) { mutate(); }
  text = "";
  mutate();
  text = "hello";
  mutate();
  observer.stop();
  assert.deepEqual(seen, ["hello", "", "hello"]);
});

// --------------------------------------------------------------------- //
// ytInitialPlayerResponse extraction                                    //
// --------------------------------------------------------------------- //

test("extractPlayerResponse reads a var assignment with nested braces", () => {
  const html = '<script>var ytInitialPlayerResponse = {"videoDetails":{"title":"A"}};</script>';
  const parsed = captions.extractPlayerResponse(html);
  assert.equal(parsed.videoDetails.title, "A");
});

test("extractPlayerResponse handles brackets and strings with braces", () => {
  const html = 'window["ytInitialPlayerResponse"] = {"captions":{"x":"look: }"},"n":1};';
  const parsed = captions.extractPlayerResponse(html);
  assert.equal(parsed.captions.x, "look: }");
  assert.equal(parsed.n, 1);
});

test("extractPlayerResponse returns null without the marker", () => {
  assert.equal(captions.extractPlayerResponse("<html>nothing here</html>"), null);
  assert.equal(captions.extractPlayerResponse(""), null);
  assert.equal(captions.extractPlayerResponse(null), null);
});

test("extractPlayerResponse returns null on truncated JSON", () => {
  const html = "ytInitialPlayerResponse = {\"a\": {";
  assert.equal(captions.extractPlayerResponse(html), null);
});

test("extractPlayerResponse tries a later occurrence after a bad one", () => {
  const html = 'ytInitialPlayerResponse = {"bad": ; ' +
    'ytInitialPlayerResponse = {"good": 1};';
  const parsed = captions.extractPlayerResponse(html);
  assert.equal(parsed.good, 1);
});

// --------------------------------------------------------------------- //
// caption tracks                                                        //
// --------------------------------------------------------------------- //

test("captionTracksFrom walks the nested renderer path", () => {
  const tracks = [{ languageCode: "en", baseUrl: "u" }];
  const response = {
    captions: {
      playerCaptionsTracklistRenderer: { captionTracks: tracks }
    }
  };
  assert.equal(captions.captionTracksFrom(response), tracks);
});

test("captionTracksFrom tolerates missing sections", () => {
  assert.deepEqual(captions.captionTracksFrom(null), []);
  assert.deepEqual(captions.captionTracksFrom({}), []);
  assert.deepEqual(captions.captionTracksFrom({ captions: {} }), []);
  assert.deepEqual(
    captions.captionTracksFrom({ captions: { playerCaptionsTracklistRenderer: {} } }),
    []);
});

test("pickEnglishTrack prefers typed tracks over ASR and en-*", () => {
  const asr = { languageCode: "en", kind: "asr" };
  const typed = { languageCode: "en" };
  const regional = { languageCode: "en-US" };
  assert.equal(captions.pickEnglishTrack([asr, typed]), typed);
  // typed en-US (score 1) beats en ASR (score 2): typed > ASR > exactness
  assert.equal(captions.pickEnglishTrack([regional, asr]), regional);
  assert.equal(captions.pickEnglishTrack([regional]), regional);
});

test("pickEnglishTrack ignores non-English tracks", () => {
  assert.equal(captions.pickEnglishTrack([
    { languageCode: "fa" }, { languageCode: "de" }
  ]), null);
  assert.equal(captions.pickEnglishTrack([]), null);
  assert.equal(captions.pickEnglishTrack(null), null);
});

// --------------------------------------------------------------------- //
// json3 parsing                                                         //
// --------------------------------------------------------------------- //

test("parseJson3 converts events to backend-shaped cues", () => {
  const json3 = {
    events: [
      {
        tStartMs: 1000,
        dDurationMs: 2000,
        segs: [{ utf8: "Hello " }, { utf8: "world" }]
      },
      {
        tStartMs: 4000,
        dDurationMs: 1500,
        segs: [{ utf8: "Second line" }]
      }
    ]
  };
  const cues = captions.parseJson3(json3);
  assert.deepEqual(cues, [
    { index: 1, start_ms: 1000, end_ms: 3000, text: "Hello world" },
    { index: 2, start_ms: 4000, end_ms: 5500, text: "Second line" }
  ]);
});

test("parseJson3 skips empty events and renumbers the index", () => {
  const json3 = {
    events: [
      { tStartMs: 0, dDurationMs: 500, segs: [{ utf8: "\n" }] },
      { tStartMs: 600, dDurationMs: 500, segs: [{ utf8: "Kept" }] }
    ]
  };
  const cues = captions.parseJson3(json3);
  assert.equal(cues.length, 1);
  assert.equal(cues[0].index, 1);
  assert.equal(cues[0].text, "Kept");
});

test("parseJson3 defaults missing durations to 2000 ms", () => {
  const cues = captions.parseJson3({
    events: [{ tStartMs: 3000, segs: [{ utf8: "x" }] }]
  });
  assert.equal(cues[0].end_ms, 5000);
});

test("parseJson3 joins segment line breaks into cue text lines", () => {
  const cues = captions.parseJson3({
    events: [{
      tStartMs: 0,
      dDurationMs: 1000,
      segs: [{ utf8: "Line one" }, { utf8: "\n" }, { utf8: "Line two" }]
    }]
  });
  assert.equal(cues[0].text, "Line one\nLine two");
});

test("parseJson3 strips zero-width characters from captions", () => {
  const cues = captions.parseJson3({
    events: [{ tStartMs: 0, dDurationMs: 10, segs: [{ utf8: "\u200BClean\u200D text" }] }]
  });
  assert.equal(cues[0].text, "Clean text");
});

test("parseJson3 handles malformed input", () => {
  assert.deepEqual(captions.parseJson3(null), []);
  assert.deepEqual(captions.parseJson3({}), []);
  assert.deepEqual(captions.parseJson3({ events: [] }), []);
});

// --------------------------------------------------------------------- //
// text normalization                                                    //
// --------------------------------------------------------------------- //

test("normalizeCaptionText collapses whitespace and trims", () => {
  assert.equal(captions.normalizeCaptionText("  a   b  "), "a b");
  assert.equal(captions.normalizeCaptionText("a\tb\nc"), "a b c");
});

test("normalizeCaptionText removes bidi and zero-width control characters", () => {
  assert.equal(
    captions.normalizeCaptionText("\u2066Hi\u2069\u200B\u202C"),
    "Hi");
});

test("normalizeCaptionText tolerates non-string input", () => {
  assert.equal(captions.normalizeCaptionText(null), "");
  assert.equal(captions.normalizeCaptionText(undefined), "");
});
