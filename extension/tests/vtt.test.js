"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const vtt = require("../content/vtt.js");

test("msToVttTime formats zero", () => {
  assert.equal(vtt.msToVttTime(0), "00:00:00.000");
});

test("msToVttTime formats hours, minutes, seconds and millis", () => {
  assert.equal(vtt.msToVttTime(3661500), "01:01:01.500");
  assert.equal(vtt.msToVttTime(7203000), "02:00:03.000");
});

test("msToVttTime clamps negative and non-finite values", () => {
  assert.equal(vtt.msToVttTime(-5), "00:00:00.000");
  assert.equal(vtt.msToVttTime(NaN), "00:00:00.000");
  assert.equal(vtt.msToVttTime(undefined), "00:00:00.000");
});

test("msToVttTime rounds fractional milliseconds", () => {
  assert.equal(vtt.msToVttTime(1234.6), "00:00:01.235");
});

test("buildVtt emits a WEBVTT header and numbered cues", () => {
  const out = vtt.buildVtt([
    { index: 1, start_ms: 0, end_ms: 1000, text: "Hello world" },
    { index: 2, start_ms: 2000, end_ms: 3000, text: "Second cue" }
  ]);
  assert.equal(out,
    "WEBVTT\n" +
    "\n1\n00:00:00.000 --> 00:00:01.000\nHello world\n" +
    "\n2\n00:00:02.000 --> 00:00:03.000\nSecond cue\n");
});

test("buildVtt keeps multi-line cue text as separate lines", () => {
  const out = vtt.buildVtt([
    { index: 1, start_ms: 0, end_ms: 2000, text: "Line one\nLine two" }
  ]);
  assert.match(out, /Line one\nLine two/);
});

test("buildVtt collapses blank lines inside cue text", () => {
  const out = vtt.buildVtt([
    { index: 1, start_ms: 0, end_ms: 2000, text: "Keep\n\nDrop" }
  ]);
  assert.ok(!out.includes("\n\n\n"));
  assert.match(out, /Keep\nDrop/);
});

test("buildVtt writes a single space for empty cue text", () => {
  const out = vtt.buildVtt([
    { index: 1, start_ms: 0, end_ms: 1000, text: "" }
  ]);
  assert.match(out, /00:00:01.000\n \n/);
});

test("buildVtt drops cues with invalid timing", () => {
  const out = vtt.buildVtt([
    { index: 1, start_ms: 0, end_ms: 1000, text: "ok" },
    { index: 2, start_ms: NaN, end_ms: 5, text: "bad" },
    null
  ]);
  assert.ok(out.includes("ok"));
  assert.ok(!out.includes("bad"));
});

test("buildVtt survives CRLF line breaks inside cue text", () => {
  const out = vtt.buildVtt([
    { index: 1, start_ms: 0, end_ms: 1000, text: "One\r\nTwo" }
  ]);
  assert.match(out, /One\nTwo/);
});
