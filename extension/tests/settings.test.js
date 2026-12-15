"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const settings = require("../content/settings.js");

test('Persian subtitles preserve half-spaces, punctuation and mixed lines', () => {
  const text = 'مي‌كنى؟\nAPI v2.1 — یک';
  assert.equal(settings.persianText(text), 'می‌کنی؟\nAPI v2.1 — یک');
  assert.equal(settings.searchKey(text), settings.searchKey('می کنی؟ api V2.1 — یک'));
});

test("cloud model and provider survive settings validation without a key", () => {
  const engine = "api:v1:openrouter:openai/gpt-4o-mini:free";
  const saved = settings.validateSettings({engine, key: "dummy"});
  assert.equal(saved.engine, engine);
  assert.equal(saved.key, undefined);
  assert.equal(settings.validateSettings({engine: "api:v1:other:test"}).engine, "default");
});

test("validateSettings returns the defaults for empty input", () => {
  const out = settings.validateSettings(null);
  assert.deepEqual(out, settings.DEFAULTS);
});

test("validateSettings accepts valid values unchanged", () => {
  const out = settings.validateSettings({
    enabled: false,
    engine: "nllb",
    overlayMode: "bilingual",
    position: "top",
    offsetY: 120,
    fontSize: 40,
    fontPreset: "vazir",
    textColor: "#F1F5F9",
    bgColor: "#0b1222",
    bgOpacity: 0.4
  });
  assert.equal(out.enabled, false);
  assert.equal(out.engine, "nllb");
  assert.equal(out.overlayMode, "bilingual");
  assert.equal(out.position, "top");
  assert.equal(out.offsetY, 120);
  assert.equal(out.fontSize, 40);
  assert.equal(out.fontPreset, "vazir");
  assert.equal(out.textColor, "#f1f5f9"); // normalized lowercase
  assert.equal(out.bgColor, "#0b1222");
  assert.equal(out.bgOpacity, 0.4);
});

test("validateSettings clamps numeric ranges", () => {
  const out = settings.validateSettings({ fontSize: 5, offsetY: 9999, bgOpacity: -3 });
  assert.equal(out.fontSize, 10);            // min font size
  assert.equal(out.offsetY, 400);            // max offset
  assert.equal(out.bgOpacity, 0);            // min opacity
  const out2 = settings.validateSettings({ fontSize: 999, bgOpacity: 42 });
  assert.equal(out2.fontSize, 72);           // max font size
  assert.equal(out2.bgOpacity, 1);           // max opacity
});

test("validateSettings falls back on invalid enum values", () => {
  const out = settings.validateSettings({
    engine: "gpt-4", overlayMode: "both", position: "middle", fontPreset: "comic-sans"
  });
  assert.equal(out.engine, "default");
  assert.equal(out.overlayMode, "translation");
  assert.equal(out.position, "bottom");
  assert.equal(out.fontPreset, "system");
});

test("validateSettings rejects malformed colors", () => {
  const out = settings.validateSettings({
    textColor: "#fff", bgColor: "red", bgOpacity: "abc"
  });
  assert.equal(out.textColor, settings.DEFAULTS.textColor);
  assert.equal(out.bgColor, settings.DEFAULTS.bgColor);
  assert.equal(out.bgOpacity, settings.DEFAULTS.bgOpacity); // non-numeric untouched
});

test("validateSettings treats only explicit false as disabled", () => {
  assert.equal(settings.validateSettings({ enabled: false }).enabled, false);
  assert.equal(settings.validateSettings({ enabled: 0 }).enabled, true);
  assert.equal(settings.validateSettings({ enabled: undefined }).enabled, true);
});

test("validateSettings drops unknown keys", () => {
  const out = settings.validateSettings({ malicious: "x", fontSize: 20 });
  assert.equal(Object.prototype.hasOwnProperty.call(out, "malicious"), false);
  assert.equal(out.fontSize, 20);
});

test("fontStack maps presets and falls back for unknown keys", () => {
  assert.ok(settings.fontStack("vazir").includes("Vazirmatn"));
  assert.ok(settings.fontStack("unknown-key").includes("system-ui"));
});

/** chrome.storage.sync-compatible in-memory adapter. */
function mockSyncStorage() {
  const data = {};
  return {
    get: (keys) => Promise.resolve(keys === null ? { ...data } : { ...data }),
    set: (patch) => { Object.assign(data, patch || {}); return Promise.resolve(); },
    dump: () => data
  };
}

test("SettingsStore.get returns validated settings", async () => {
  const storage = mockSyncStorage();
  await storage.set({ fontSize: 500, engine: "nonsense" });
  const store = new settings.SettingsStore(storage);
  const loaded = await store.get();
  assert.equal(loaded.fontSize, 72);
  assert.equal(loaded.engine, "default");
  assert.equal(loaded.enabled, true);
});

test("SettingsStore.set merges patches on top of stored values", async () => {
  const storage = mockSyncStorage();
  await storage.set({ fontSize: 30, position: "top" });
  const store = new settings.SettingsStore(storage);
  await store.set({ fontSize: 18 });
  const saved = storage.dump();
  assert.equal(saved.fontSize, 18);
  assert.equal(saved.position, "top");       // untouched
  assert.equal(saved.engine, "default");     // defaulted on first write
});

test("SettingsStore.set ignores unknown keys", async () => {
  const storage = mockSyncStorage();
  const store = new settings.SettingsStore(storage);
  await store.set({ evil: true });
  assert.equal(Object.prototype.hasOwnProperty.call(storage.dump(), "evil"), false);
});
