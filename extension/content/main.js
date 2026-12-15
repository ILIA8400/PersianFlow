/**
 * PersianFlow extension — content script entry point.
 *
 * Orchestrates the modules on /watch pages:
 *
 *   navigation -> locate player -> replay cached session (REST) or
 *   fetch the timedtext cue list (strategy A) -> progressive translation
 *   over /ws/subtitles -> RTL overlay synced to video.currentTime.
 *   When timedtext is unavailable (live streams, blocked formats), fall
 *   back to the live DOM caption observer (strategy B).
 *
 * Robustness rules implemented here:
 *   - every async job carries a sequence number; a navigation invalidates
 *     all older jobs, so results are never applied to the wrong video;
 *   - SPA navigation is detected via YouTube's `yt-navigate-finish` event
 *     with an URL polling fallback;
 *   - the overlay is rebuilt per navigation, so player DOM replacement
 *     cannot leave stale UI behind.
 */
(function () {
  "use strict";

  if (self.__persianflowInjected) { return; }
  self.__persianflowInjected = true;

  var PF = self.PersianFlow;
  if (!PF) { return; }

  function streamCues(cues, options) {
    return new Promise(function (resolve, reject) {
      var port = chrome.runtime.connect({name: "pf-subtitles"});
      function finish(err, value) {
        options.signal.removeEventListener("abort", cancel);
        port.disconnect();
        if (err) { reject(err); } else { resolve(value); }
      }
      function cancel() { finish(PF.backend.BackendError("cancelled", "Video changed")); }
      options.signal.addEventListener("abort", cancel, {once: true});
      port.onDisconnect.addListener(function () {
        finish(PF.backend.BackendError("down", "Subtitle connection lost"));
      });
      port.onMessage.addListener(function (msg) {
        if (msg.error) { finish(PF.backend.BackendError(msg.kind, msg.error)); }
        else if (msg.result) { finish(null, msg.result); }
        else { options.onProgress(msg.done, msg.total); }
      });
      port.postMessage({cues: cues, engine: options.engine});
    });
  }
  var settingsStore = null;
  var sessionCache = null;
  var resizeObserver = null;
  var audioCueBox = null;   // Phase 5: live audio-mode cues
  var controller = null;

  function requestLocal(message) {
    return chrome.runtime.sendMessage(message).then(function (reply) {
      if (!reply || reply.error) {
        throw PF.backend.BackendError(reply && reply.kind || "down", reply && reply.error);
      }
      return reply.data;
    });
  }

  var state = {
    settings: null,
    videoId: null,
    jobSeq: 0,          // invalidates stale async work on navigation
    player: null,
    video: null,
    replayMs: null,
    overlay: null,
    sync: null,
    liveObserver: null,
    lastStatus: { phase: "starting" }
  };

  // ------------------------------------------------------------------ //
  // status reporting                                                     //
  // ------------------------------------------------------------------ //
  function postStatus(patch) {
    var status = Object.assign({}, state.lastStatus, patch);
    status.videoId = state.videoId;
    status.enabled = state.settings ? state.settings.enabled : false;
    state.lastStatus = status;
    if (patch.phase === 'backend-down' && !reconnecting) reconnect();
    try {
      if (typeof chrome !== "undefined" && chrome.runtime &&
          chrome.runtime.sendMessage) {
        chrome.runtime.sendMessage({ type: "pf-status", payload: status });
      }
    } catch (err) { /* popup closed — not an error */ }
    return status;
  }

  var reconnecting = false;
  async function reconnect() {
    reconnecting = true;
    try {
      while (state.lastStatus.phase === 'backend-down' && chrome.runtime.id) {
        await new Promise(resolve => setTimeout(resolve, 5000));
        if (state.lastStatus.phase !== 'backend-down') break;
        const available = await chrome.runtime.sendMessage({type:'pf-check-service'});
        if (available && state.lastStatus.phase === 'backend-down' && state.videoId && state.settings.enabled) {
          teardownOverlay();
          runPipeline(++state.jobSeq);
          break;
        }
      }
    } catch (_) { /* Extension reloaded. */ }
    finally { reconnecting = false; }
  }

  // ------------------------------------------------------------------ //
  // environment helpers                                                 //
  // ------------------------------------------------------------------ //
  function currentVideoId() {
    try {
      if (location.pathname === "/watch") {
        return new URLSearchParams(location.search).get("v");
      }
      if (location.pathname.indexOf("/shorts/") === 0) {
        return location.pathname.split("/")[2] || null;
      }
    } catch (err) { /* malformed URL — treat as no video */ }
    return null;
  }

  function waitForVideo(seq, timeoutMs) {
    return new Promise(function (resolve) {
      var deadline = Date.now() + (timeoutMs || 20000);
      (function poll() {
        if (seq !== state.jobSeq) { resolve(null); return; }
        var video = PF.captions.findVideo(document, location.pathname);
        if (video) { resolve(video); return; }
        if (Date.now() > deadline) { resolve(null); return; }
        setTimeout(poll, 250);
      })();
    });
  }

  function resolvePlayer(video) {
    return video.closest('#movie_player, .html5-video-player') || video.parentNode;
  }

  function engineName() {
    return state.settings ? state.settings.engine : "default";
  }

  // ------------------------------------------------------------------ //
  // teardown                                                             //
  // ------------------------------------------------------------------ //
  function teardownOverlay() {
    transcript = [];
    if (controller) { controller.abort(); controller = null; }
    document.removeEventListener("fullscreenchange", onGeometryChange);
    window.removeEventListener("resize", onGeometryChange);
    state.player = null;
    state.video = null;
    state.replayMs = null;
    if (state.liveObserver) {
      state.liveObserver.stop();
      state.liveObserver = null;
    }
    if (state.sync) {
      state.sync.destroy();
      state.sync = null;
    }
    if (resizeObserver) {
      try { resizeObserver.disconnect(); } catch (err) { /* noop */ }
      resizeObserver = null;
    }
    if (state.overlay) {
      state.overlay.destroy();
      state.overlay = null;
    }
  }

  // ------------------------------------------------------------------ //
  // overlay + sync adoption                                              //
  // ------------------------------------------------------------------ //
  function ensureOverlay(player, video) {
    if (!state.overlay) {
      state.overlay = new PF.overlay.Overlay(player, state.settings, document);
      state.overlay.setPill("");
      resizeObserver = new ResizeObserver(function () {
        if (state.overlay) { state.overlay.relayout(); }
      });
      resizeObserver.observe(player);
      document.addEventListener("fullscreenchange", onGeometryChange);
      window.addEventListener("resize", onGeometryChange);
    }
    if (!state.sync) {
      state.sync = new PF.sync.SyncController(video, {
        onActiveChange: onActiveCueChange
      });
      state.sync.delayMs = state.settings.delayMs;
    }
  }

  function onGeometryChange() {
    if (state.overlay) { state.overlay.relayout(); }
  }

  function onActiveCueChange(cue) {
    if (!state.overlay) { return; }
    if (!cue) {
      state.overlay.hide();
      return;
    }
    state.replayMs = cue.start_ms;
    state.overlay.show({
      source: cue.sourceText || null,
      translation: cue.text
    });
  }

  var transcript = [];
  function saveTranscript(cues) {
    transcript = cues;
    if (state.settings.history && cues.length && state.videoId) {
      chrome.runtime.sendMessage({type: 'pf-history', id: state.videoId, title: document.title,
        cues: cues.map(({start_ms, end_ms, text}) => ({start_ms, end_ms, text}))}).catch(() => {});
    }
  }

  function adoptTranslatedCues(sourceCues, wireCues, meta) {
    var sourceTextByIdx = new Map();
    sourceCues.forEach(function (cue) {
      sourceTextByIdx.set(cue.index, cue.text);
    });
    var merged = PF.store.mergeTranslatedCues(sourceCues, wireCues);
    merged.forEach(function (cue) {
      cue.text = PF.settings.persianText(cue.text);
      cue.sourceText = sourceTextByIdx.get(cue.index) || "";
    });
    var displayCues = PF.store.normalizeCueList(merged);
    saveTranscript(displayCues);
    // Keep sourceText on the surviving (reindexed) cues.
    state.sync.setCues(displayCues);
    state.sync.start();
    state.overlay.setPill("");
    postStatus({
      phase: "ready",
      strategy: meta.strategy,
      cached: !!meta.cached,
      counts: { source: sourceCues.length, translated: displayCues.length },
      progress: null,
      error: null
    });
  }

  // ------------------------------------------------------------------ //
  // pipeline                                                             //
  // ------------------------------------------------------------------ //
  function runPipeline(seq) {
    var videoId = state.videoId;
    if (!state.settings.enabled) {
      teardownOverlay();
      postStatus({ phase: "disabled", progress: null, error: null });
      return;
    }

    controller = new AbortController();
    postStatus({ phase: "locating", strategy: null, counts: null, progress: null,
      error: null });

    waitForVideo(seq).then(function (video) {
      if (seq !== state.jobSeq || !video) {
        if (seq === state.jobSeq && !video) {
          postStatus({ phase: "error", error: "No <video> element found." });
        }
        return null;
      }
      var player = resolvePlayer(video);
      state.player = player;
      state.video = video;
      ensureOverlay(player, video);
      return tryCachedSession(videoId, seq)
        .then(function (handled) {
          // Propagate `true` when this stage handled the job (session
          // replay shown, or the pipeline became stale) so the next
          // stage never interprets `null` as "not handled" and starts
          // live capture over an already-replayed video.
          if (seq !== state.jobSeq || handled) { return true; }
          return runTimedtextPipeline(videoId, seq);
        })
        .then(function (handled) {
          if (seq !== state.jobSeq || handled) { return null; }
          return runLiveCapturePipeline(videoId, seq);
        });
    }).catch(function (err) {
      if (seq !== state.jobSeq) { return; }
      teardownOverlay();
      postStatus({ phase: "error",
        error: String((err && err.message) || err) });
    });
  }

  /** Session replay: show a previously translated cue set, if still known. */
  function tryCachedSession(videoId, seq) {
    return sessionCache.get(videoId, engineName()).then(function (record) {
      if (seq !== state.jobSeq || !record) { return false; }
      return requestLocal({type: "pf-session", id: record.sessionId}).then(function (cues) {
        if (seq !== state.jobSeq) { return false; }
        if (!cues) {
          sessionCache.remove(videoId, engineName());
          return false;
        }
        adoptTranslatedCues(cues, cues, { strategy: "session-replay",
          cached: true });
        return true;
      }, function () { return false; }); // backend down -> normal pipeline
    });
  }

  /** Strategy A: timedtext cue list + progressive WebSocket translation. */
  function runTimedtextPipeline(videoId, seq) {
    var init = { credentials: "include", signal: controller.signal };
    return fetch(location.href, init)
      .then(function (res) { return res.text(); })
      .then(function (html) {
        if (seq !== state.jobSeq) { return true; }
        var playerResponse = PF.captions.extractPlayerResponse(html);
        var tracks = PF.captions.captionTracksFrom(playerResponse);
        var track = PF.captions.pickEnglishTrack(tracks);
        if (!track || !track.baseUrl) { return false; }
        postStatus({ phase: "capturing", strategy: "timedtext" });
        return fetch(track.baseUrl + "&fmt=json3", init)
          .then(function (res) {
            if (!res.ok) { return false; }
            return res.json().then(function (json3) {
              if (seq !== state.jobSeq) { return true; }
              var sourceCues = PF.store.normalizeCueList(
                PF.captions.parseJson3(json3));
              if (!sourceCues.length) { return false; }
              return translateSourceCues(videoId, sourceCues, seq);
            });
          });
      })
      .catch(function () {
        if (seq !== state.jobSeq) { return true; }
        return false;
      });
  }

  function translateSourceCues(videoId, sourceCues, seq) {
    postStatus({ phase: "translating", strategy: "timedtext",
      counts: { source: sourceCues.length, translated: 0 },
      progress: { done: 0, total: 0 } });
    state.overlay.setPill(state.settings.english ? 'Translating subtitles…' : 'در حال ترجمه…');
    return streamCues(sourceCues, {
      signal: controller.signal,
      engine: engineName(),
      onProgress: function (done, total) {
        if (seq !== state.jobSeq) { return; }
        state.overlay.setPill((state.settings.english ? 'Translating · ' : 'ترجمه · ') + done + '/' + total);
        postStatus({ progress: { done: done, total: total },
          counts: { source: sourceCues.length, translated: done } });
      }
    }).then(function (result) {
      if (seq !== state.jobSeq) { return true; }
      if (result.sessionId) {
        sessionCache.put(videoId, engineName(), {
          sessionId: result.sessionId,
          cueCount: sourceCues.length
        });
      }
      adoptTranslatedCues(sourceCues, result.cues,
        { strategy: "timedtext", cached: false });
      return true;
    }, function (err) {
      if (seq !== state.jobSeq) { return true; }
      if (err && err.kind === "down") {
        state.overlay.setPill(state.settings.english ? 'Open PersianFlow' : 'برنامه پرشین‌فلو را باز کنید');
        postStatus({ phase: "backend-down",
          error: String(err.message || err) });
      } else {
        state.overlay.setPill(state.settings.english ? 'Translation failed — see popup' : 'خطای ترجمه، افزونه را بررسی کنید');
        postStatus({ phase: "error", error: String(err.message || err) });
      }
      return true; // do not fall through to strategy B on backend errors
    });
  }

  /**
   * Strategy B: live DOM captions — each new visible caption line is
   * translated once (TranslationIndex + in-flight guard) and shown while
   * YouTube keeps its own caption window visible.
   */
  function runLiveCapturePipeline(videoId, seq) {
    if (!state.overlay) { return true; }
    var index = new PF.store.TranslationIndex();
    var busy = false;
    var visibleText = "";
    state.overlay.setPill(state.settings.english ? 'Enable CC or use audio mode' : 'زیرنویس CC یا حالت صوتی را روشن کنید');
    postStatus({ phase: "live-capture", strategy: "live-dom",
      progress: null, error: null });
    function display(text) {
      if (!text) { state.overlay.hide(); return; }
      var known = index.get(text);
      if (known !== null) {
        state.overlay.show({ source: text, translation: known });
        return;
      }
      state.overlay.hide();
      // Keep only the latest visible line while a slow translation runs.
      if (busy) { return; }
      busy = true;
      requestLocal({type: "pf-live-translate", text: text, engine: engineName()}).then(function (data) {
        if (seq !== state.jobSeq) { return; }
        state.overlay.setPill("");
        var translation = PF.settings.persianText(data.translation);
        index.put(text, translation);
        postStatus({ phase: "live-capture", error: null,
          counts: { source: index.size(), translated: index.size() } });
        if (visibleText === text) {
          state.overlay.show({ source: text, translation: translation });
        }
      }).catch(function (err) {
        if (seq !== state.jobSeq) { return; }
        state.overlay.setPill(state.settings.english ? 'Translation failed — see popup' : 'خطای ترجمه، افزونه را بررسی کنید');
        postStatus({ phase: err.kind === "down" ? "backend-down" : "error", error: String(err.message || err) });
      }).finally(function () {
        busy = false;
        if (seq === state.jobSeq && visibleText !== text) { display(visibleText); }
      });
    }
    state.liveObserver = PF.captions.createLiveCaptionObserver(state.player, {
      onCaption: function (sample) {
        if (seq !== state.jobSeq) { return; }
        visibleText = sample.text;
        // Remember when CC appeared, before translation latency.
        if (visibleText) { state.replayMs = sample.timeMs; }
        display(visibleText);
      }
    });
    state.liveObserver.start();
    return true;
  }

  // ------------------------------------------------------------------ //
  // navigation                                                           //
  // ------------------------------------------------------------------ //
  var lastHref = null;

  function onNavigation() {
    if (!state.settings) { return; }
    // A player or its video can be replaced without a URL change.
    var replaced = state.video && (!state.video.isConnected ||
      resolvePlayer(state.video) !== state.player ||
      PF.captions.findVideo(document, location.pathname) !== state.video);
    if (!replaced && location.href === lastHref) { return; }
    if (!replaced && lastHref && currentVideoId() === state.videoId && state.player) {
      lastHref = location.href;
      return;
    }
    lastHref = location.href;
    state.jobSeq++;
    teardownOverlay();
    state.videoId = currentVideoId();
    if (!state.videoId) {
      postStatus({ phase: "not-watch-page", progress: null, error: null });
      return;
    }
    runPipeline(state.jobSeq);
  }

  // ------------------------------------------------------------------ //
  // settings                                                             //
  // ------------------------------------------------------------------ //
  function applySettings(next) {
    var previous = state.settings;
    state.settings = next;
    if (state.sync) { state.sync.delayMs = next.delayMs; }
    if (next.history && !previous.history) { saveTranscript(transcript); }
    if (state.overlay) { state.overlay.applySettings(next); }
    if (audioCueBox) { audioCueBox._settings = next; }
    if (state.videoId && previous && (previous.enabled !== next.enabled || previous.engine !== next.engine)) {
      state.jobSeq++;
      teardownOverlay();
      runPipeline(state.jobSeq);
    }
  }

  // ------------------------------------------------------------------ //
  // popup messaging                                                      //
  // ------------------------------------------------------------------ //
  function wireMessaging() {
    if (typeof chrome === "undefined" || !chrome.runtime) { return; }
    chrome.runtime.onMessage.addListener(function (msg, sender, respond) {
      if (!msg || typeof msg !== "object") { return false; }
      if (msg.type === 'pf-transcript') {
        respond({id: state.videoId, title: document.title, cues: transcript});
        return false;
      }
      if (msg.type === 'pf-seek' && msg.id === state.videoId && Number.isFinite(msg.ms)) {
        const video = document.querySelector('video');
        if (video) video.currentTime = msg.ms / 1000;
        respond({ok: !!video});
        return false;
      }
      if (msg.type === "pf-get-status") {
        respond(state.lastStatus);
        return false;
      }
      if (msg.type === "pf-retranslate") {
        state.jobSeq++;
        teardownOverlay();
        if (state.videoId) {
          var seq = state.jobSeq;
          sessionCache.remove(state.videoId, engineName())
            .then(function () {
              if (seq === state.jobSeq) { runPipeline(seq); }
            });
        }
        respond({ ok: true });
        return false;
      }
      return false;
    });
  }

  // ------------------------------------------------------------------ //
  // bootstrap                                                            //
  // ------------------------------------------------------------------ //
  function init() {
    const font = new FontFace('Vazirmatn', `url(${chrome.runtime.getURL('fonts/Vazirmatn-Regular.woff2')})`);
    font.load().then(face => document.fonts.add(face)).catch(() => {});
    var storage = (typeof chrome !== "undefined" && chrome.storage)
      ? chrome.storage.local
      : null;
    sessionCache = new PF.store.VideoSessionCache(storage || memoryStorage());
    settingsStore = new PF.settings.SettingsStore(
      (typeof chrome !== "undefined" && chrome.storage)
        ? chrome.storage.sync : memoryStorage());
    wireMessaging();

    if (PF.audioCues) {   // Phase 5: attach the live audio cue box
      PF.audioCues.injectStyles(document);
      audioCueBox = new PF.audioCues.LiveCueBox({ doc: document });
      audioCueBox.attach(PF.settings.DEFAULTS);
    }

    settingsStore.get().then(function (settings) {
      state.settings = settings;
      if (audioCueBox) { audioCueBox._settings = settings; }
      lastHref = null;
      onNavigation();
    });

    if (typeof chrome !== "undefined" && chrome.storage &&
        chrome.storage.onChanged) {
      chrome.storage.onChanged.addListener(function (_changes, area) {
        if (area !== "sync") { return; }
        settingsStore.get().then(applySettings);
      });
    }

    document.addEventListener("yt-navigate-finish", onNavigation);
    setInterval(function () {
      onNavigation();
      if (!state.settings || !state.videoId || !chrome.runtime.id) return;
      const video = state.video || PF.captions.findVideo(document, location.pathname);
      const controls = video && resolvePlayer(video).querySelector('.ytp-right-controls');
      if (!controls) return;
      let button = controls.querySelector('.pf-player-toggle');
      if (!button) {
        button = document.createElement('button');
        button.className = 'ytp-button pf-player-toggle';
        button.textContent = 'فا';
        button.lang = 'fa';
        button.style.cssText = 'display:inline-flex;align-items:center;justify-content:center;text-align:center;padding:0;min-width:36px;font:bold 19px/1 Tahoma;vertical-align:middle';
        button.addEventListener('click', e => {
          e.stopPropagation();
          if (!e.isTrusted) return;
          if (e.shiftKey) {
            const current = state.video;
            if (!current || !Number.isFinite(state.replayMs) || state.player.classList.contains('ad-showing')) return;
            const start = state.replayMs / 1000;
            if (start > current.currentTime + 0.001) return;
            current.currentTime = start;
            current.play().catch(() => {});
            return;
          }
          chrome.storage.sync.set({enabled: !state.settings.enabled});
        });
        controls.prepend(button);
      }
      button.title = state.settings.english
        ? 'Persian subtitles · Alt+Shift+P · Shift+click to replay the last caption'
        : 'زیرنویس فارسی · Alt+Shift+P · تکرار آخرین زیرنویس با Shift و کلیک';
      button.setAttribute('aria-pressed', String(state.settings.enabled));
      button.style.color = state.settings.enabled ? '#55e6cc' : 'white';
    }, 800);
  }

  /** In-memory chrome.storage stand-in for environments without chrome. */
  function memoryStorage() {
    var data = {};
    return {
      get: function (keys) {
        if (keys === null) {
          return Promise.resolve(Object.assign({}, data));
        }
        var out = {};
        (Array.isArray(keys) ? keys : [keys]).forEach(function (key) {
          out[key] = data[key];
        });
        return Promise.resolve(out);
      },
      set: function (patch) {
        Object.assign(data, patch || {});
        return Promise.resolve();
      }
    };
  }

  init();
})();
