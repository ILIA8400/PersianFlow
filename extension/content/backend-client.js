/**
 * PersianFlow extension — local backend client (REST + WebSocket).
 *
 * All network traffic of the extension goes through this adapter and
 * targets 127.0.0.1 only. `fetchLike`/`WebSocketLike` are injectable so
 * the message handling can be exercised with fakes in tests.
 *
 * Used endpoints (Phase 3 contract):
 *   GET  /api/health
 *   GET  /api/models
 *   POST /api/translate                  {text, engine?, ...}
 *   GET  /api/subtitles/sessions/{id}    replay translated cues
 *   WS   /ws/subtitles                   progressive subtitle translation
 */
(function (root, factory) {
  "use strict";
  // Dependencies are resolved HERE, in the environment-aware wrapper —
  // the only place where `root`, `module` and `require` are in scope —
  // and are passed into the factory as parameters, so the factory body
  // never references environment globals (canonical UMD-with-deps form).
  var vtt = (typeof module === "object" && module.exports)
    ? require("./vtt.js")
    : (root.PersianFlow && root.PersianFlow.vtt);
  if (!vtt) {
    throw new Error(
      "PersianFlow: content/vtt.js must run before " +
      "content/backend-client.js (see manifest.json script order).");
  }
  if (typeof module === "object" && module.exports) {
    module.exports = factory(vtt);
    return;
  }
  root.PersianFlow = root.PersianFlow || {};
  root.PersianFlow.backend = factory(vtt);
})(typeof self !== "undefined" ? self : this, function (vtt) {
  "use strict";

  var OPEN_TIMEOUT_MS = 5000;

  /** Error with a machine-readable `kind` for status reporting. */
  function BackendError(kind, detail) {
    var err = new Error(detail || kind);
    err.kind = kind; // "down" | "timeout" | "error" | "unknown-session"
    return err;
  }

  function BackendClient(options) {
    options = options || {};
    this.baseUrl = options.baseUrl || "http://127.0.0.1:8000";
    this._fetch = options.fetchLike || (typeof fetch === "function" ? fetch.bind(globalThis) : null);
    this._WebSocket = options.WebSocketLike ||
      (typeof WebSocket === "function" ? WebSocket : null);
    this._openTimeoutMs = options.openTimeoutMs || OPEN_TIMEOUT_MS;
  }

  BackendClient.prototype._json = function (path, init) {
    var self = this;
    var url = this.baseUrl + path;
    return this._fetch(url, init).then(function (res) {
      return res.text().then(function (body) {
        var data = null;
        try { data = body ? JSON.parse(body) : null; }
        catch (err) { data = null; }
        if (!res.ok) {
          var message = (data && data.detail) ? data.detail
            : ("HTTP " + res.status);
          throw BackendError(
            res.status === 404 ? "unknown-session" : "error", message);
        }
        return data;
      });
    }, function (err) {
      throw BackendError("down", "Cannot reach the local server (" +
        (err && err.message ? err.message : "network error") + ")");
    });
  };

  BackendClient.prototype.health = function () {
    return this._json("/api/health");
  };

  BackendClient.prototype.models = function () {
    return this._json("/api/models");
  };

  /** Translate one line (live caption fallback path). */
  BackendClient.prototype.translateText = function (text, options) {
    var body = {
      text: String(text || ""),
      source_lang: "en",
      target_lang: "fa"
    };
    if (options && options.engine && options.engine !== "default") {
      body.engine = options.engine;
    }
    return this._json("/api/translate", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (data) {
      if (!data || typeof data.translation !== "string") {
        throw BackendError("error", "Malformed /api/translate response.");
      }
      return data;
    });
  };

  // NLLB can omit everything after the first sentence. Keep wrapped lines
  // together and translate sentences in order, with only one request in flight.
  BackendClient.prototype.translateLiveCaption = async function (text, options) {
    if ((options && options.engine && !["default", "nllb"].includes(options.engine)) ||
        typeof Intl.Segmenter !== "function") {
      return this.translateText(text, options);
    }
    var segments = new Intl.Segmenter("en", {granularity: "sentence"});
    var translations = [];
    for (var part of segments.segment(text)) {
      var sentence = part.segment.trim();
      if (!sentence) { continue; }
      var result = await this.translateText(sentence, options);
      translations.push(result.translation);
    }
    return {translation: translations.join(" ")};
  };

  /** Fetch stored cues by session id; resolves null when unknown/expired. */
  BackendClient.prototype.fetchSessionCues = function (sessionId) {
    return this._json("/api/subtitles/sessions/" + encodeURIComponent(sessionId))
      .then(function (data) {
        return (data && Array.isArray(data.cues)) ? data.cues : null;
      })
      .catch(function (err) {
        if (err && err.kind === "unknown-session") { return null; }
        throw err;
      });
  };

  /**
   * Progressive subtitle translation over `/ws/subtitles`.
   *
   * Sends the cue list as a WebVTT document, reports `progress` events
   * through `onProgress(done, total)` and resolves with the translated
   * cue list plus the server-assigned session id (for later replay).
   */
  BackendClient.prototype.translateCuesProgressive = function (cues, options) {
    options = options || {};
    var self = this;
    var engine = options.engine && options.engine !== "default"
      ? options.engine : undefined;
    var content = vtt.buildVtt(cues);

    return new Promise(function (resolve, reject) {
      if (!self._WebSocket) {
        reject(BackendError("down", "WebSocket is unavailable."));
        return;
      }
      var wsUrl = self.baseUrl.replace(/^http/, "ws") + "/ws/subtitles";
      var socket;
      try {
        socket = new self._WebSocket(wsUrl);
      } catch (err) {
        reject(BackendError("down", String(err && err.message || err)));
        return;
      }

      var settled = false;
      var translatedCues = null;
      var openTimer = setTimeout(function () {
        finish(BackendError("timeout", "The local server did not accept " +
          "the WebSocket connection in time."));
      }, self._openTimeoutMs);

      function cleanup() {
        clearTimeout(openTimer);
        if (options.signal) { options.signal.removeEventListener("abort", cancel); }
        socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null;
        try { socket.close(); }
        catch (err) { /* already closed */ }
      }

      function finish(err, out) {
        if (settled) { return; }
        settled = true;
        cleanup();
        if (err) { reject(err); } else { resolve(out); }
      }

      function cancel() { finish(BackendError("cancelled", "Video changed")); }
      if (options.signal) {
        if (options.signal.aborted) { cancel(); return; }
        options.signal.addEventListener("abort", cancel, {once: true});
      }
      socket.onopen = function () {
        clearTimeout(openTimer);
        var payload = {
          content: content,
          format: "vtt",
          source_lang: "en",
          target_lang: "fa"
        };
        if (engine) { payload.engine = engine; }
        socket.send(JSON.stringify(payload));
      };

      socket.onerror = function () {
        finish(BackendError("down", "WebSocket connection to the local " +
          "server failed."));
      };

      socket.onclose = function () {
        finish(BackendError("down", "The local server closed the " +
          "WebSocket connection."));
      };

      socket.onmessage = function (event) {
        var msg;
        try { msg = JSON.parse(event.data); }
        catch (err) { return; }
        if (msg.type === "progress") {
          if (options.onProgress) {
            options.onProgress(msg.done || 0, msg.total || 0);
          }
        } else if (msg.type === "cues") {
          translatedCues = Array.isArray(msg.cues) ? msg.cues : [];
        } else if (msg.type === "done") {
          if (translatedCues === null) {
            finish(BackendError("error", "The server finished without " +
              "sending translated cues."));
          } else {
            finish(null, { cues: translatedCues, sessionId: msg.session_id });
          }
        } else if (msg.type === "error") {
          finish(BackendError("error", String(msg.detail || "Unknown " +
            "server error.")));
        }
      };
    });
  };

  return { BackendClient: BackendClient, BackendError: BackendError };
});
