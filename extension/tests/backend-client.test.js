"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const mod = require("../content/backend-client.js");

test("live NLLB translates each sentence including a trailing fragment in order", async () => {
  const client = new mod.BackendClient();
  const requests = [];
  let pending = false;
  client.translateText = async (text, options) => {
    assert.equal(pending, false);
    assert.equal(options.engine, "nllb");
    pending = true;
    requests.push(text);
    await Promise.resolve();
    pending = false;
    return { translation: String(requests.length) };
  };
  const result = await client.translateLiveCaption("It costs 3.50 today. But tomorrow", {engine: "nllb"});
  assert.deepEqual(requests, ["It costs 3.50 today.", "But tomorrow"]);
  assert.equal(result.translation, "1 2");
});

test("navigation discards an in-progress translation and closes its socket", async () => {
  FakeWebSocket.instances = [];
  const ctrl = new AbortController();
  const client = new mod.BackendClient({WebSocketLike: FakeWebSocket});
  const result = client.translateCuesProgressive([], {signal: ctrl.signal});
  await Promise.resolve();
  ctrl.abort();
  await assert.rejects(result, {kind: "cancelled"});
  assert.equal(FakeWebSocket.instances[0].closed, true);
});

/** Scriptable WebSocket double. */
class FakeWebSocket {
  constructor(url) {
    this.url = url;
    this.sent = [];
    this.closed = false;
    FakeWebSocket.instances.push(this);
    queueMicrotask(() => { if (this.onopen) { this.onopen(); } });
  }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.closed = true; }
  emit(obj) { this.onmessage({ data: JSON.stringify(obj) }); }
  fail() { this.onerror(); }
  drop() { this.onclose(); }
}

test("translateCuesProgressive streams progress and resolves with cues", async () => {
  FakeWebSocket.instances = [];
  const client = new mod.BackendClient({
    baseUrl: "http://127.0.0.1:8000",
    WebSocketLike: FakeWebSocket
  });

  const progress = [];
  const pending = client.translateCuesProgressive([
    { index: 1, start_ms: 0, end_ms: 1000, text: "Hi" }
  ], { engine: "nllb", onProgress: (d, t) => progress.push([d, t]) });

  const socket = FakeWebSocket.instances[0];
  assert.equal(socket.url, "ws://127.0.0.1:8000/ws/subtitles");
  await new Promise((r) => setTimeout(r, 1)); // wait for onopen + send
  assert.equal(socket.sent[0].format, "vtt");
  assert.equal(socket.sent[0].engine, "nllb");
  assert.match(socket.sent[0].content, /^WEBVTT/);

  socket.emit({ type: "progress", done: 0, total: 3 });
  socket.emit({ type: "progress", done: 3, total: 3 });
  socket.emit({ type: "cues", cues: [
    { index: 1, start_ms: 0, end_ms: 1000, text: "سلام" }
  ] });
  socket.emit({ type: "done", count: 1, session_id: "sess-42" });

  const result = await pending;
  assert.deepEqual(progress, [[0, 3], [3, 3]]);
  assert.equal(result.sessionId, "sess-42");
  assert.equal(result.cues[0].text, "سلام");
  assert.equal(socket.closed, true); // cleaned up after done
});

test("translateCuesProgressive omits the engine field for the default", async () => {
  FakeWebSocket.instances = [];
  const client = new mod.BackendClient({ WebSocketLike: FakeWebSocket });
  const pending = client.translateCuesProgressive(
    [{ index: 1, start_ms: 0, end_ms: 10, text: "x" }], { engine: "default" });
  const socket = FakeWebSocket.instances[0];
  await new Promise((r) => setTimeout(r, 1));
  assert.equal(socket.sent[0].engine, undefined);
  socket.emit({ type: "cues", cues: [] });
  socket.emit({ type: "done", session_id: null });
  await pending;
});

test("translateCuesProgressive rejects on server error messages", async () => {
  FakeWebSocket.instances = [];
  const client = new mod.BackendClient({ WebSocketLike: FakeWebSocket });
  const pending = client.translateCuesProgressive(
    [{ index: 1, start_ms: 0, end_ms: 10, text: "x" }], {});
  const socket = FakeWebSocket.instances[0];
  await new Promise((r) => setTimeout(r, 1));
  socket.emit({ type: "error", detail: "boom" });
  await assert.rejects(pending, (err) => err.kind === "error");
});

test("translateCuesProgressive rejects when done arrives without cues", async () => {
  FakeWebSocket.instances = [];
  const client = new mod.BackendClient({ WebSocketLike: FakeWebSocket });
  const pending = client.translateCuesProgressive(
    [{ index: 1, start_ms: 0, end_ms: 10, text: "x" }], {});
  const socket = FakeWebSocket.instances[0];
  await new Promise((r) => setTimeout(r, 1));
  socket.emit({ type: "done", session_id: "s" });
  await assert.rejects(pending, (err) => err.kind === "error");
});

test("translateCuesProgressive reports a broken socket as backend-down", async () => {
  FakeWebSocket.instances = [];
  const client = new mod.BackendClient({ WebSocketLike: FakeWebSocket });
  const pending = client.translateCuesProgressive(
    [{ index: 1, start_ms: 0, end_ms: 10, text: "x" }], {});
  const socket = FakeWebSocket.instances[0];
  await new Promise((r) => setTimeout(r, 1));
  socket.fail();
  await assert.rejects(pending, (err) => err.kind === "down");
});

/** fetch() double with queued responses. */
function fakeFetch(responses) {
  const calls = [];
  const fn = (url, init) => {
    calls.push({ url, init });
    const next = responses.length ? responses.shift()
      : { ok: false, status: 404, body: '{"detail":"none"}' };
    return Promise.resolve({
      ok: next.ok,
      status: next.status,
      text: () => Promise.resolve(next.body)
    });
  };
  fn.calls = calls;
  return fn;
}

test("health resolves with the JSON body and passes CORS through", async () => {
  const fetchLike = fakeFetch([
    { ok: true, status: 200, body: '{"status":"ok","default_engine":"nllb"}' }
  ]);
  const client = new mod.BackendClient({ fetchLike });
  const health = await client.health();
  assert.equal(health.default_engine, "nllb");
  assert.equal(fetchLike.calls[0].url, "http://127.0.0.1:8000/api/health");
});

test("network failures surface as kind=down", async () => {
  const client = new mod.BackendClient({
    fetchLike: () => Promise.reject(new Error("no route"))
  });
  await assert.rejects(client.health(), (err) => err.kind === "down");
});

test("translateText posts the expected JSON body", async () => {
  const fetchLike = fakeFetch([
    { ok: true, status: 200, body: '{"translation":"سلام","engine":"nllb"}' }
  ]);
  const client = new mod.BackendClient({ fetchLike });
  const data = await client.translateText("Hello", { engine: "nllb" });
  assert.equal(data.translation, "سلام");
  const call = fetchLike.calls[0];
  assert.equal(call.url, "http://127.0.0.1:8000/api/translate");
  assert.equal(call.init.method, "POST");
  const body = JSON.parse(call.init.body);
  assert.equal(body.text, "Hello");
  assert.equal(body.engine, "nllb");
  assert.equal(body.source_lang, "en");
  assert.equal(body.target_lang, "fa");
});

test("translateText omits the engine for the server default", async () => {
  const fetchLike = fakeFetch([
    { ok: true, status: 200, body: '{"translation":"x"}' }
  ]);
  const client = new mod.BackendClient({ fetchLike });
  await client.translateText("Hi", { engine: "default" });
  assert.equal(JSON.parse(fetchLike.calls[0].init.body).engine, undefined);
});

test("fetchSessionCues returns cues on success", async () => {
  const fetchLike = fakeFetch([
    { ok: true, status: 200,
      body: '{"cues":[{"index":1,"start_ms":0,"end_ms":9,"text":"a"}]}' }
  ]);
  const client = new mod.BackendClient({ fetchLike });
  const cues = await client.fetchSessionCues("sess-9");
  assert.equal(cues.length, 1);
  assert.equal(fetchLike.calls[0].url,
    "http://127.0.0.1:8000/api/subtitles/sessions/sess-9");
});

test("fetchSessionCues resolves null for unknown or expired sessions", async () => {
  const fetchLike = fakeFetch([
    { ok: false, status: 404, body: '{"detail":"Unknown or expired"}' }
  ]);
  const client = new mod.BackendClient({ fetchLike });
  assert.equal(await client.fetchSessionCues("gone"), null);
});

test("HTTP error details are surfaced with kind=error", async () => {
  const fetchLike = fakeFetch([
    { ok: false, status: 503, body: '{"detail":"Engine load failed: x"}' }
  ]);
  const client = new mod.BackendClient({ fetchLike });
  await assert.rejects(client.models(), (err) =>
    err.kind === "error" && /Engine load failed/.test(err.message));
});
