"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const overlay = require("../content/overlay.js");

test("effectiveFontSize keeps the requested size on large players", () => {
  assert.equal(overlay.effectiveFontSize(28, 1280), 28);
  assert.equal(overlay.effectiveFontSize(28, 800), 28);
});

test("effectiveFontSize scales down on small players", () => {
  // width/22 = 14 for a 308 px player -> below the 28 px request
  assert.equal(overlay.effectiveFontSize(28, 308), 14);
});

test("effectiveFontSize never drops below the 12 px floor", () => {
  assert.equal(overlay.effectiveFontSize(28, 100), 12);
  assert.equal(overlay.effectiveFontSize(28, 0), 12);
});

test("effectiveFontSize keeps the floor coherent with tiny requests", () => {
  assert.equal(overlay.effectiveFontSize(11, 1280), 11);
});

test("hexToRgba converts hex plus opacity", () => {
  assert.equal(overlay.hexToRgba("#ff8000", 0.5), "rgba(255,128,0,0.5)");
  assert.equal(overlay.hexToRgba("#000000", 0), "rgba(0,0,0,0)");
  assert.equal(overlay.hexToRgba("#ffffff", 1), "rgba(255,255,255,1)");
});
