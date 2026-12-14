"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const store = require("../content/cue-store.js");

test("long live streams retain recent translations and evict old ones", () => {
  const index = new store.TranslationIndex();
  for (let i = 0; i < 10000; i++) { index.put(String(i), "translation"); }
  assert.equal(index.size(), 1024);
  assert.equal(index.has("0"), false);
  assert.equal(index.has("9999"), true);
});

test("TranslationIndex stores and reads by normalized text", () => {
  const index = new store.TranslationIndex();
  index.put("  Hello   world ", "سلام دنیا");
  assert.equal(index.has("Hello world"), true);
  assert.equal(index.get("Hello world"), "سلام دنیا");
  assert.equal(index.get("  HELLO   WORLD "), null);
});

test("TranslationIndex ignores zero-width and bidi control characters", () => {
  const index = new store.TranslationIndex();
  index.put("Hel\u200blo\u202C", "x");
  assert.equal(index.has("Hello"), true);
});

test("TranslationIndex never indexes empty keys", () => {
  const index = new store.TranslationIndex();
  index.put("", "ignored");
  index.put("   ", "ignored");
  index.put(null, "ignored");
  assert.equal(index.size(), 0);
});

test("TranslationIndex clear empties the index", () => {
  const index = new store.TranslationIndex();
  index.put("a", "1");
  index.clear();
  assert.equal(index.size(), 0);
  assert.equal(index.has("a"), false);
});

/** chrome.storage.local-compatible in-memory adapter. */
function mockStorage() {
  const data = {};
  return {
    get(keys) {
      if (keys === null) { return Promise.resolve({ ...data }); }
      if (typeof keys === "string") {
        return Promise.resolve({ [keys]: data[keys] });
      }
      const out = {};
      keys.forEach((key) => { out[key] = data[key]; });
      return Promise.resolve(out);
    },
    set(patch) {
      Object.assign(data, patch || {});
      return Promise.resolve();
    }
  };
}

test("VideoSessionCache stores and returns session records", async () => {
  const cache = new store.VideoSessionCache(mockStorage());
  await cache.put("abc123", "nllb", {
    sessionId: "sess-1", cueCount: 10
  });
  const record = await cache.get("abc123", "nllb");
  assert.equal(record.sessionId, "sess-1");
  assert.equal(record.cueCount, 10);
  assert.equal(await cache.get("abc123", "ollama"), null);
});

test("VideoSessionCache evicts the oldest entries beyond the cap", async () => {
  const cache = new store.VideoSessionCache(mockStorage(), { maxEntries: 3 });
  await cache.put("v1", "nllb", { sessionId: "s1" });
  await new Promise((r) => setTimeout(r, 2));
  await cache.put("v2", "nllb", { sessionId: "s2" });
  await new Promise((r) => setTimeout(r, 2));
  await cache.put("v3", "nllb", { sessionId: "s3" });
  await new Promise((r) => setTimeout(r, 2));
  await cache.put("v4", "nllb", { sessionId: "s4" });

  assert.equal((await cache.get("v1", "nllb")), null);
  assert.equal((await cache.get("v2", "nllb")).sessionId, "s2");
  assert.equal((await cache.get("v3", "nllb")).sessionId, "s3");
  assert.equal((await cache.get("v4", "nllb")).sessionId, "s4");
});

test("VideoSessionCache.remove deletes a single record", async () => {
  const cache = new store.VideoSessionCache(mockStorage());
  await cache.put("v1", "mock", { sessionId: "s1" });
  await cache.put("v2", "mock", { sessionId: "s2" });
  await cache.remove("v1", "mock");
  assert.equal(await cache.get("v1", "mock"), null);
  assert.equal((await cache.get("v2", "mock")).sessionId, "s2");
});

test("VideoSessionCache keys separate engines per video", () => {
  assert.equal(store.VideoSessionCache.keyFor("vid", "nllb"), "vid|nllb");
});

test("normalizeCueList sorts by start time and reindexes", () => {
  const out = store.normalizeCueList([
    { index: 7, start_ms: 4000, end_ms: 5000, text: "late" },
    { index: 2, start_ms: 1000, end_ms: 2000, text: "early" }
  ]);
  assert.deepEqual(out.map((c) => c.index), [1, 2]);
  assert.deepEqual(out.map((c) => c.text), ["early", "late"]);
});

test("normalizeCueList drops invalid and empty-text cues", () => {
  const out = store.normalizeCueList([
    { index: 1, start_ms: 0, end_ms: 1000, text: "ok" },
    { index: 2, start_ms: 500, end_ms: 100, text: "reversed" },   // end <= start
    { index: 3, start_ms: -1, end_ms: 100, text: "negative" },     // start < 0
    { index: 4, start_ms: 0, end_ms: 1000, text: "   " },          // empty text
    { index: 5, start_ms: NaN, end_ms: 100, text: "nan" }          // NaN timing
  ]);
  assert.deepEqual(out.map((c) => c.text), ["ok"]);
  assert.equal(out[0].index, 1);
});

test("mergeTranslatedCues applies translations by index and keeps timing", () => {
  const source = [
    { index: 1, start_ms: 0, end_ms: 1000, text: "one" },
    { index: 2, start_ms: 1000, end_ms: 2000, text: "two" }
  ];
  const wire = [
    { index: 1, start_ms: 0, end_ms: 1000, text: "یک" },
    { index: 2, start_ms: 1000, end_ms: 2000, text: "دو" }
  ];
  const merged = store.mergeTranslatedCues(source, wire);
  assert.deepEqual(merged.map((c) => c.text), ["یک", "دو"]);
  assert.deepEqual(merged.map((c) => c.start_ms), [0, 1000]);
  assert.deepEqual(merged.map((c) => c.end_ms), [1000, 2000]);
});

test("mergeTranslatedCues falls back to source text for missing cues", () => {
  const source = [
    { index: 1, start_ms: 0, end_ms: 1000, text: "one" },
    { index: 2, start_ms: 1000, end_ms: 2000, text: "two" }
  ];
  const wire = [{ index: 1, start_ms: 0, end_ms: 1000, text: "یک" }];
  const merged = store.mergeTranslatedCues(source, wire);
  assert.deepEqual(merged.map((c) => c.text), ["یک", "two"]);
});
