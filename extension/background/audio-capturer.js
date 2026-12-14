/**
 * PersianFlow extension — tab audio capturer (Phase 5, audio mode).
 *
 * Runs inside the offscreen document (the only place Chrome lets audio
 * processing live with MV3). Contract:
 *
 *   - pulls the tab's audio via getUserMedia with chromeMediaSource "tab"
 *     (needs the manifest's tabCapture permission);
 *   - resamples to 16 kHz mono by creating the AudioContext at that rate
 *     (Chrome resamples on the way in);
 *   - converts float32 frames to little-endian int16 PCM and streams them
 *     to the local backend's /ws/transcribe WebSocket;
 *   - reports recognized segments (with optional translations) through the
 *     onSegment callback and never buffers more than one frame of audio.
 *
 * All browser APIs are injectable so the module is unit-testable in Node
 * with fakes.
 */
(function (root, factory) {
  "use strict";
  // Dependencies are resolved HERE, in the environment-aware wrapper —
  // the only place where `root`, `module` and `require` are in scope —
  // and are passed into the factory as parameters, so the factory body
  // never references environment globals (canonical UMD-with-deps form).
  if (typeof module === "object" && module.exports) {
    module.exports = factory(null);
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.audio = factory(null);
})(typeof self !== "undefined" ? self : this, function (_unused) {
  "use strict";

  var SAMPLE_RATE = 16000;       // the pipeline's canonical rate
  var FRAME_SAMPLES = 4096;      // one ScriptProcessor frame (~256 ms)
  var CONNECT_TIMEOUT_MS = 30000;
  var MAX_BUFFER_BYTES = 8 * FRAME_SAMPLES * 2;

  /** float32 [-1, 1] -> little-endian int16 PCM ArrayBuffer. */
  function floatToPcm16(samples) {
    var out = new ArrayBuffer(samples.length * 2);
    var view = new DataView(out);
    for (var i = 0; i < samples.length; i++) {
      var s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(i * 2, s < 0 ? s * 32768 : s * 32767, true);
    }
    return out;
  }

  /**
   * Capturer — one tab's audio -> one WebSocket.
   *
   * opts (all optional, defaults resolved from the environment):
   *   getUserMedia   function(constraints) -> Promise<MediaStream>
   *   AudioContext   constructor accepting {sampleRate}
   *   WebSocket      constructor (url)
   */
  function Capturer(opts) {
    opts = opts || {};
    this._getUserMedia = opts.getUserMedia || function (constraints) {
      return navigator.mediaDevices.getUserMedia(constraints);
    };
    this._AudioContext = opts.AudioContext ||
      (typeof AudioContext !== "undefined" ? AudioContext : null);
    this._WebSocket = opts.WebSocket ||
      (typeof WebSocket !== "undefined" ? WebSocket : null);
    this._pcmSink = opts.pcmSink || null;   // test hook: receives ArrayBuffers
    this.onSegment = opts.onSegment || null; // (segment, meta) per message
    this.onStatus = opts.onStatus || null;   // (phase, detail) lifecycle news
    this._ws = null;
    this._audioCtx = null;
    this._stream = null;
    this._node = null;
    this._source = null;
    this._connecting = null;
    this._connectTimer = null;
    this.running = false;
  }

  /** Start capture for a tab and wire the transcription socket. */
  Capturer.prototype.start = function (startOpts) {
    var self = this;
    if (this.running || this._connecting) {
      return Promise.reject(new Error("capturer already running"));
    }
    var mediaSourceId = (startOpts && startOpts.chromeMediaSourceId) || "";
    var baseUrl = (startOpts && startOpts.baseUrl) || "http://127.0.0.1:8000";
    var translate = !!(startOpts && startOpts.translate);
    var engine = (startOpts && startOpts.engine) || null;
    var asr = (startOpts && startOpts.asr) || null;

    if (!this._AudioContext) {
      return Promise.reject(new Error("AudioContext is unavailable"));
    }
    if (!this._WebSocket) {
      return Promise.reject(new Error("WebSocket is unavailable"));
    }

    var wsUrl = baseUrl.replace(/^http/i, "ws") + "/ws/transcribe";
    var attempt = this._connecting = {};
    function ensureCurrent() {
      if (self._connecting !== attempt) { throw new Error("capture stopped"); }
    }
    this._emitStatus("connecting");

    return Promise.resolve()
      .then(function () {
        return self._getUserMedia({
          audio: {
            mandatory: {
              chromeMediaSource: "tab",
              chromeMediaSourceId: mediaSourceId
            }
          },
          video: false
        });
      })
      .then(function (stream) {
        if (self._connecting !== attempt) {
          stream.getAudioTracks().forEach(function (track) { track.stop(); });
          ensureCurrent();
        }
        self._stream = stream;
        return self._connectSocket(wsUrl, translate, engine, asr);
      })
      .then(function () {
        ensureCurrent();
        self._audioCtx = new self._AudioContext({ sampleRate: SAMPLE_RATE });
        return self._audioCtx.resume ? self._audioCtx.resume() : null;
      })
      .then(function () {
        ensureCurrent();
        self._source = self._audioCtx.createMediaStreamSource(self._stream);
        // tabCapture suppresses the original tab's sound.
        self._source.connect(self._audioCtx.destination);
        self._node = self._audioCtx.createScriptProcessor
          ? self._audioCtx.createScriptProcessor(FRAME_SAMPLES, 1, 1)
          : self._audioCtx.createJavaScriptNode(FRAME_SAMPLES, 1, 1);
        self._node.onaudioprocess = function (event) {
          if (!self._ws || self._ws.readyState !== 1 ||
              self._ws.bufferedAmount > MAX_BUFFER_BYTES - FRAME_SAMPLES * 2) { return; }
          var samples = event.inputBuffer.getChannelData(0);
          var buffer = floatToPcm16(samples);
          if (self._pcmSink) { self._pcmSink(buffer); }
          if (self._ws && self._ws.readyState === 1 /* OPEN */) {
            try { self._ws.send(buffer); } catch (err) { /* transient */ }
          }
        };
        self._source.connect(self._node);
        // A gain-less mute node keeps the graph alive without playing audio.
        try {
          var mute = self._audioCtx.createGain
            ? self._audioCtx.createGain() : null;
          if (mute) { mute.gain.value = 0; self._node.connect(mute); }
          if (mute) { mute.connect(self._audioCtx.destination); }
        } catch (err) { /* optional */ }
        self._connecting = null;
        self.running = true;
        self._emitStatus("running");
      })
      .catch(function (err) {
        if (self._connecting === attempt) { self.stop(); }
        throw err;
      });
  };

  Capturer.prototype._connectSocket = function (wsUrl, translate, engine,
                                                 asr) {
    var self = this;
    return new Promise(function (resolve, reject) {
      var ws = new self._WebSocket(wsUrl);
      self._ws = ws;
      self._rejectConnect = reject;
      self._connectTimer = setTimeout(function () {
        reject(new Error("backend connect timeout"));
      }, CONNECT_TIMEOUT_MS);
      ws.onopen = function () {
        if (ws !== self._ws) { return; }
        var hello = {
          type: "start",
          sample_rate: SAMPLE_RATE,
          channels: 1,
          translate: !!translate
        };
        if (engine) { hello.engine = engine; }
        if (asr) { hello.asr = asr; }
        ws.send(JSON.stringify(hello));
      };
      ws.onerror = function () { /* surfaced via close/failure */ };
      ws.onmessage = function (event) {
        if (ws !== self._ws) { return; }
        var data = event.data;
        var msg = null;
        try { msg = JSON.parse(String(data)); } catch (err) { return; }
        if (!msg || typeof msg.type !== "string") { return; }
        if (msg.type === "started") {
          clearTimeout(self._connectTimer);
          self._connectTimer = null;
          self._rejectConnect = null;
          resolve();
        } else if (msg.type === "segment") {
          if (typeof self.onSegment === "function") {
            self.onSegment(msg);
          }
        } else if (msg.type === "backpressure") {
          self._emitStatus("backpressure",
            "dropped " + msg.dropped + " frame(s) — audio may lag");
        } else if (msg.type === "done") {
          self.stop();
        } else if (msg.type === "error") {
          var detail = String(msg.detail || "backend error");
          if (self._rejectConnect) { reject(new Error(detail)); return; }
          self.running = false;
          self.stop();
          self._emitStatus("error", detail);
        }
      };
      ws.onclose = function () {
        if (ws !== self._ws) { return; }
        if (self._connectTimer) {
          clearTimeout(self._connectTimer);
          self._connectTimer = null;
          reject(new Error("cannot reach the local backend"));
          return;
        }
        self.running = false;
        self.stop();
        self._emitStatus("error", "backend connection closed");
      };
    });
  };

  /** Stop capture, close the socket, release the audio graph. */
  Capturer.prototype.stop = function () {
    this._connecting = null;
    if (this._rejectConnect) { this._rejectConnect(new Error("capture stopped")); }
    this._rejectConnect = null;
    var ws = this._ws;
    this._ws = null;
    if (ws && ws.readyState === 1) {
      try { ws.send(JSON.stringify({ type: "stop" })); } catch (e) {}
    }
    if (ws && ws.readyState < 2) { try { ws.close(); } catch (e) {} }
    if (this._connectTimer) {
      clearTimeout(this._connectTimer);
      this._connectTimer = null;
    }
    if (this._node) {
      try { this._node.onaudioprocess = null; } catch (e) {}
      try { this._node.disconnect(); } catch (e) {}
    }
    this._node = null;
    if (this._source) { try { this._source.disconnect(); } catch (e) {} }
    this._source = null;
    if (this._audioCtx) {
      try { this._audioCtx.close(); } catch (e) {}
      this._audioCtx = null;
    }
    if (this._stream) {
      var tracks = this._stream.getAudioTracks ? this._stream.getAudioTracks() : [];
      for (var i = 0; i < tracks.length; i++) { tracks[i].stop(); }
      this._stream = null;
    }
    var wasRunning = this.running;
    this.running = false;
    if (wasRunning) { this._emitStatus("stopped"); }
  };

  Capturer.prototype._emitStatus = function (phase, detail) {
    if (typeof this.onStatus === "function") {
      this.onStatus(phase, detail);
    }
  };

  return {
    Capturer: Capturer,
    floatToPcm16: floatToPcm16,
    SAMPLE_RATE: SAMPLE_RATE,
    FRAME_SAMPLES: FRAME_SAMPLES
  };
});
