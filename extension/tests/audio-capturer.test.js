"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const mod = require("../background/audio-capturer.js");

test("slow sockets discard frames and disconnect releases tab audio", async () => {
  let stops = 0;
  const cap = makeCapturer({getUserMedia: async () => ({getAudioTracks: () => [{stop: () => stops++}]})});
  await cap.start({});
  const ws = FakeWebSocket.instances[0];
  const ctx = FakeAudioContext.instances[0];
  ws.bufferedAmount = 65536;
  for (let i = 0; i < 15000; i++) { ctx.pump([0.2]); }
  assert.equal(ws.sentRaw.length, 0);
  ws.bufferedAmount = 0;
  ctx.pump([0.3]);
  assert.equal(ws.sentRaw.length, 1);
  ws.close();
  ws.onclose();
  assert.equal(ctx.closed, true);
  assert.equal(stops, 1);
  assert.equal(ctx.node.onaudioprocess, null);
});

test("a late media grant cannot restart stopped capture", async () => {
  let grant, stopped = false;
  const cap = makeCapturer({getUserMedia: () => new Promise(resolve => { grant = resolve; })});
  const started = cap.start({});
  await Promise.resolve();
  cap.stop();
  grant({getAudioTracks: () => [{stop: () => { stopped = true; }}]});
  await assert.rejects(started, /stopped/);
  assert.equal(stopped, true);
  assert.equal(FakeWebSocket.instances.length, 0);
});

/** WebSocket double with manual lifecycle control. */
class FakeWebSocket {
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sentRaw = [];
    this.sentText = [];
    this.closed = false;
    FakeWebSocket.instances.push(this);
    queueMicrotask(() => {
      this.readyState = 1;
      if (this.onopen) { this.onopen(); }
      // the backend's first reply: the started handshake
      queueMicrotask(() => this.emit({ type: "started" }));
    });
  }
  send(data) {
    if (typeof data === "string") {
      this.sentText.push(JSON.parse(data));
    } else {
      this.sentRaw.push(data);
    }
  }
  close() { this.closed = true; this.readyState = 3; }
  emit(obj) { this.onmessage({ data: JSON.stringify(obj) }); }
}

/** AudioContext + graph double: one frame of float32 audio per pump(). */
class FakeAudioContext {
  constructor(opts) {
    this.sampleRate = opts && opts.sampleRate;
    this.closed = false;
    this.nodes = [];
    FakeAudioContext.instances.push(this);
  }
  resume() { return Promise.resolve(); }
  close() { this.closed = true; return Promise.resolve(); }
  createMediaStreamSource(stream) {
    this.source = {
      stream: stream,
      connect: (node) => { this.source.connected = node; },
      disconnect: () => { this.source.connected = null; }
    };
    return this.source;
  }
  createScriptProcessor(size, inCh, outCh) {
    const node = {
      bufferSize: size, onaudioprocess: null,
      connectedTo: [],
      connect: (next) => { node.connectedTo.push(next); },
      disconnect: () => { node.connectedTo = []; }
    };
    this.node = node;
    this.nodes.push(node);
    return node;
  }
  createGain() {
    var gain = {
      gain: { value: 1 }, connectedTo: [],
      connect: (next) => { gain.connectedTo.push(next); },
      disconnect: () => { gain.connectedTo = []; }
    };
    this.nodes.push(gain);
    return gain;
  }
  get destination() { return { name: "destination" }; }
  /** Feed one audio frame into the graph (the "onaudioprocess" path). */
  pump(samples) {
    var node = this.node;
    node.onaudioprocess({
      inputBuffer: {
        getChannelData: () => new Float32Array(samples)
      }
    });
  }
}

function fakeStream() {
  var stopped = [];
  return {
    getAudioTracks: () => [{ stop: () => stopped.push(1) }]
  };
}

function makeCapturer(overrides) {
  FakeWebSocket.instances = [];
  FakeAudioContext.instances = [];
  const capturer = new mod.Capturer(Object.assign({
    getUserMedia: () => Promise.resolve(fakeStream()),
    AudioContext: FakeAudioContext,
    WebSocket: FakeWebSocket
  }, overrides || {}));
  return capturer;
}

test("floatToPcm16 converts to little-endian int16 with clipping", () => {
  const out = mod.floatToPcm16([0, 0.5, -0.5, 1, -1]);
  const view = new DataView(out);
  assert.equal(view.byteLength, 10);
  assert.equal(view.getInt16(0, true), 0);
  assert.equal(view.getInt16(2, true), Math.trunc(0.5 * 32767));
  assert.equal(view.getInt16(4, true), Math.trunc(-0.5 * 32768));
  assert.equal(view.getInt16(6, true), 32767);
  assert.equal(view.getInt16(8, true), -32768);
});

test("start connects, sends the hello, wires audio, reports running", async () => {
  const capturer = makeCapturer();
  const statuses = [];
  capturer.onStatus = (phase) => statuses.push(phase);

  await capturer.start({
    chromeMediaSourceId: "abc",
    baseUrl: "http://127.0.0.1:8000",
    translate: true,
    engine: "mock",
    asr: "mock"
  });

  const ws = FakeWebSocket.instances[0];
  assert.equal(ws.url, "ws://127.0.0.1:8000/ws/transcribe");
  assert.deepEqual(ws.sentText[0], {
    type: "start",
    sample_rate: 16000,
    channels: 1,
    translate: true,
    engine: "mock",
    asr: "mock"
  });
  assert.equal(capturer.running, true);
  assert.ok(statuses.indexOf("running") !== -1);

  // audio frames flow to the socket as int16 PCM
  const ctx = FakeAudioContext.instances[0];
  assert.equal(ctx.sampleRate, 16000);
  ctx.pump([0, 0.25, -0.25]);
  assert.equal(ws.sentRaw.length, 1);
  assert.equal(ws.sentRaw[0].byteLength, 6);
});

test("segment messages reach the onSegment callback", async () => {
  const capturer = makeCapturer();
  await capturer.start({ chromeMediaSourceId: "x" });
  const ws = FakeWebSocket.instances[0];
  const seen = [];
  capturer.onSegment = (seg) => seen.push(seg);
  ws.emit({ type: "segment", start: 1, end: 2, text: "hello",
            translation: "سلام" });
  assert.deepEqual(seen[0], { type: "segment", start: 1, end: 2,
    text: "hello", translation: "سلام" });
});

test("backpressure and error messages surface through onStatus", async () => {
  const capturer = makeCapturer();
  await capturer.start({ chromeMediaSourceId: "x" });
  const ws = FakeWebSocket.instances[0];
  const statuses = [];
  capturer.onStatus = (phase, detail) => statuses.push([phase, detail]);
  ws.emit({ type: "backpressure", dropped: 3 });
  ws.emit({ type: "error", detail: "boom" });
  assert.deepEqual(statuses[0], ["backpressure", "dropped 3 frame(s) — audio may lag"]);
  assert.deepEqual(statuses[1], ["error", "boom"]);
});

test("stop sends the stop control, closes the socket and graph", async () => {
  const capturer = makeCapturer();
  await capturer.start({ chromeMediaSourceId: "x" });
  const ws = FakeWebSocket.instances[0];
  const ctx = FakeAudioContext.instances[0];

  capturer.stop();
  assert.equal(ws.sentText[ws.sentText.length - 1].type, "stop");
  assert.equal(ws.closed, true);
  assert.equal(ctx.closed, true);
  assert.equal(capturer.running, false);
});

test("stop without a socket is safe", () => {
  const capturer = makeCapturer();
  capturer.stop();
  assert.equal(capturer.running, false);
});

test("start twice rejects", async () => {
  const capturer = makeCapturer();
  await capturer.start({ chromeMediaSourceId: "x" });
  await assert.rejects(() => capturer.start({ chromeMediaSourceId: "y" }),
    /already running/);
});

test("backend connect failure rejects the start promise and cleans up", async () => {
  const capturer = makeCapturer({
    WebSocket: class extends FakeWebSocket {
      constructor(url) {
        super(url);
        queueMicrotask(() => { this.onclose(); });
      }
    }
  });
  await assert.rejects(
    () => capturer.start({ chromeMediaSourceId: "x" }),
    /cannot reach the local backend/);
  assert.equal(capturer.running, false);
});

test("getUserMedia failure rejects and does not open a socket", async () => {
  const capturer = makeCapturer({
    getUserMedia: () => Promise.reject(new Error("no tab"))
  });
  FakeWebSocket.instances = [];
  await assert.rejects(() => capturer.start({ chromeMediaSourceId: "x" }),
    /no tab/);
  assert.equal(FakeWebSocket.instances.length, 0);
});
