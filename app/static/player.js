// Player page (design §7.2). Playback state is decided only by the rules below; the <audio>
// element has no native controls.
import { formatClock } from "./format.js";

const REPEAT_DELAY_MS = 500;
// The spoken word is lit this long after its Whisper timestamp (word-highlight design §2, W6).
const HIGHLIGHT_DELAY_SECONDS = 0.4;
const ORIGIN_TOLERANCE_SECONDS = 0.05; // currentTime jitter around a play/seek origin
const CONTEXT_KEY = "mta.contextN";
const CONTEXT_DEFAULT = 3;
const FALLBACK_ERROR = "翻譯失敗，請重試";

function clampContext(value) {
  const raw = String(value).trim();
  if (raw === "") return CONTEXT_DEFAULT;
  const n = Math.trunc(Number(raw));
  if (!Number.isFinite(n)) return CONTEXT_DEFAULT;
  return Math.min(10, Math.max(0, n));
}

function storedContext() {
  try {
    const raw = localStorage.getItem(CONTEXT_KEY);
    return raw === null ? CONTEXT_DEFAULT : clampContext(raw);
  } catch {
    return CONTEXT_DEFAULT;
  }
}

async function requestTranslation(videoId, idx, contextN) {
  try {
    const res = await fetch(`/api/videos/${encodeURIComponent(videoId)}/sentences/${idx}/translate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ context_n: contextN }),
    });
    const body = await res.json().catch(() => ({}));
    if (res.ok && typeof body.translation === "string") return { ok: true, translation: body.translation };
    return { ok: false, error: body.error, message: body.message || FALLBACK_ERROR };
  } catch {
    return { ok: false, error: "network", message: FALLBACK_ERROR };
  }
}

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  for (const child of children) node.append(child);
  return node;
}

// Content of a `.text` element for one sentence: one <span class="w"> per word, the whitespace
// between words as plain text nodes outside the spans. Returns { nodes, times } or null when the
// sentence has no usable words (then the caller renders plain text). Each span carries its word's
// start/end in `times`. The text content always equals
// `text` exactly; if the words do not reassemble to it, null is returned.
function buildWordNodes(text, words) {
  if (!Array.isArray(words) || words.length === 0) return null;
  const nodes = [];
  const times = [];
  let pending = ""; // whitespace seen since the last span
  for (const word of words) {
    const raw = String(word[0]);
    const lead = raw.match(/^\s*/)[0];
    const trail = raw.slice(lead.length).match(/\s*$/)[0];
    const body = raw.slice(lead.length, raw.length - trail.length);
    pending += lead;
    if (body !== "") {
      if (times.length > 0 && pending !== "") nodes.push(document.createTextNode(pending));
      pending = "";
      const span = el("span", { className: "w", textContent: body });
      nodes.push(span);
      times.push({ start: word[1], end: word[2], span });
    }
    pending += trail;
  }
  if (times.length === 0) return null;
  const rendered = nodes.map((n) => n.textContent).join("");
  if (rendered !== text) return null;
  return { nodes, times };
}

export function mountPlayer(root, videoId) {
  let disposed = false;
  let teardown = () => {};

  function showError(text) {
    root.replaceChildren(
      el("main", { className: "page" }, [
        el("a", { className: "back", href: "#/", textContent: "← 返回" }),
        el("p", { id: "message", className: "message", textContent: text }),
      ]),
    );
  }

  async function load() {
    let video;
    try {
      const res = await fetch(`/api/videos/${encodeURIComponent(videoId)}`);
      const body = await res.json();
      if (!res.ok) {
        if (!disposed) showError(body.message ?? "無法載入影片");
        return;
      }
      video = body;
    } catch {
      if (!disposed) showError("無法連線到伺服器");
      return;
    }
    if (disposed) return;
    if (video.status !== "ready" || !video.sentences) {
      showError("這部影片還沒有處理完成");
      return;
    }
    teardown = start(video);
  }

  function start(video) {
    const sentences = video.sentences;
    let mode = "single"; // single | repeat | continuous
    let current = 0;
    let repeatTimer = 0;
    let rafId = 0;
    let stopped = false;
    // Sentence chosen by a click/prev/next whose lead-in (clip_start < start) is still playing.
    // The literal "last i with start[i] <= t" rule would flash the previous sentence there.
    let leadIn = null;

    const audio = el("audio", {
      preload: "auto",
      src: `/media/${encodeURIComponent(video.id)}/audio.m4a`,
    });
    // R22: one toggle. data-state is "playing" (shows 暫停) while audio plays or a repeat wait is
    // pending, otherwise "paused" (shows 播放).
    const playBtn = el("button", { type: "button", id: "btn-play", textContent: "▶ 播放" });
    playBtn.dataset.state = "paused";
    const prevBtn = el("button", { type: "button", id: "btn-prev", textContent: "上一句" });
    const nextBtn = el("button", { type: "button", id: "btn-next", textContent: "下一句" });
    const clock = el("span", { id: "clock", className: "clock" });

    const modeGroup = el("div", { className: "modes" }, ["模式："]);
    for (const [value, label] of [
      ["single", "單句停"],
      ["repeat", "單句重複"],
      ["continuous", "連續"],
    ]) {
      const radio = el("input", { type: "radio", name: "mode", value, checked: value === mode });
      modeGroup.append(el("label", {}, [radio, label]));
    }

    const contextInput = el("input", {
      type: "number",
      id: "context-n",
      min: "0",
      max: "10",
      step: "1",
      value: String(storedContext()),
    });
    const contextLabel = el("label", { className: "context" }, ["上下文句數 N（前後各 N 句）：", contextInput]);
    // Clamp to an integer 0-10 (blank -> 3), show it, and remember it: the displayed, sent and
    // reloaded values always agree.
    function commitContext() {
      const n = clampContext(contextInput.value);
      contextInput.value = String(n);
      try {
        localStorage.setItem(CONTEXT_KEY, String(n));
      } catch {
        // storage unavailable: the value just is not remembered
      }
      return n;
    }
    contextInput.addEventListener("change", commitContext);

    // Translation line under a sentence. Its elements must not use the .time/.text classes, which
    // are the only click targets that start playback.
    const list = el("div", { id: "sentence-list", className: "sentences" });
    // wordTimes[i]: [{ start, end, span }] for sentence i, or null when it has no word timings
    const wordTimes = [];
    const rows = sentences.map((s, i) => {
      const built = buildWordNodes(s.text, s.words);
      wordTimes[i] = built ? built.times : null;
      const textEl = el("span", { className: "text" });
      if (built) textEl.append(...built.nodes);
      else textEl.textContent = s.text;
      const trText = el("span", { className: "tr-text" });
      const trError = el("span", { className: "tr-error", role: "alert" });
      const trBtn = el("button", { type: "button", className: "tr-btn" });
      const row = el("div", { className: "row" }, [
        el("span", { className: "time", textContent: formatClock(s.start) }),
        el("div", { className: "content" }, [
          textEl,
          el("div", { className: "tr-line" }, [
            el("div", { className: "tr-main" }, [trText, trError]),
            trBtn,
          ]),
        ]),
      ]);
      row.dataset.idx = String(s.idx);
      const render = () => {
        trText.textContent = s.translation ?? "";
        trBtn.textContent = s.translation ? "重新翻譯" : "翻譯";
      };
      render();
      let pending = false;
      trBtn.addEventListener("click", async () => {
        if (pending) return;
        pending = true;
        trBtn.disabled = true;
        trBtn.textContent = "翻譯中…";
        trError.replaceChildren();
        const result = await requestTranslation(video.id, s.idx, commitContext());
        pending = false;
        trBtn.disabled = false;
        if (result.ok) {
          s.translation = result.translation;
        } else if (result.error === "no_api_key") {
          trError.replaceChildren(
            el("a", { href: "#/settings", textContent: result.message }),
          );
        } else {
          trError.textContent = result.message;
        }
        render();
      });
      return row;
    });
    list.append(...rows);

    const bar = el("div", { className: "player-bar" }, [
      el("div", { className: "player-title" }, [
        el("a", { className: "back", href: "#/", textContent: "← 返回" }),
        el("span", { className: "title", textContent: video.title || video.url }),
      ]),
      el("div", { className: "controls" }, [playBtn, prevBtn, nextBtn, clock]),
      el("div", { className: "options" }, [modeGroup, contextLabel]),
    ]);
    root.replaceChildren(bar, list, audio);

    function updateClock() {
      const duration = Number.isFinite(audio.duration) ? audio.duration : video.duration;
      clock.textContent = `${formatClock(audio.currentTime)} / ${formatClock(duration)}`;
    }

    function setCurrent(i, scroll = true) {
      if (rows.length === 0) return;
      const changed = i !== current;
      if (changed) rows[current].classList.remove("current");
      current = i;
      list.dataset.current = String(i);
      rows[i].classList.add("current");
      if (changed && scroll) {
        // keep the row clear of the sticky control bar
        rows[i].style.scrollMarginTop = `${bar.offsetHeight + 8}px`;
        rows[i].scrollIntoView({ block: "nearest" });
      }
    }

    // Word highlight (W1): at most one `.word-now`. Searched only in the current sentence, plus the
    // previous one in continuous mode (its last word may still be sounding after the row switch).
    let litSpan = null;
    // audio.currentTime when the current playback run started / the position last jumped. Only words
    // whose audio began at or after it were actually played in this run (W1).
    let playOrigin = 0;
    function setLit(span) {
      if (span === litSpan) return;
      if (litSpan) litSpan.classList.remove("word-now");
      litSpan = span;
      if (span) span.classList.add("word-now");
    }

    function updateHighlight() {
      if (stopped || sentences.length === 0 || audio.paused || audio.ended) {
        setLit(null);
        return;
      }
      const t = audio.currentTime - HIGHLIGHT_DELAY_SECONDS;
      const scope = mode === "continuous" && current > 0 ? [current, current - 1] : [current];
      for (const i of scope) {
        const words = wordTimes[i];
        if (!words) continue;
        const hit = words.find(
          (w) => w.start <= t && t < w.end && w.start >= playOrigin - ORIGIN_TOLERANCE_SECONDS,
        );
        if (hit) {
          setLit(hit.span);
          return;
        }
      }
      setLit(null);
    }

    function updateToggle() {
      // an ended <audio> reports paused === false, but it is not playing
      const playing = (!audio.paused && !audio.ended) || repeatTimer !== 0;
      playBtn.dataset.state = playing ? "playing" : "paused";
      playBtn.textContent = playing ? "❚❚ 暫停" : "▶ 播放";
    }

    function cancelRepeat() {
      if (repeatTimer) {
        clearTimeout(repeatTimer);
        repeatTimer = 0;
      }
      updateToggle();
    }

    function playAudio() {
      // the `play` event is queued asynchronously; a frame may run before it
      if (audio.paused) playOrigin = audio.currentTime;
      audio.play().catch(() => {
        // autoplay blocked / interrupted: reflect the real state and stop the loop
        updateToggle();
        if (audio.paused && rafId) {
          cancelAnimationFrame(rafId);
          rafId = 0;
        }
      });
      updateToggle();
      startLoop();
    }

    function startFrom(i) {
      cancelRepeat();
      setLit(null);
      setCurrent(i);
      leadIn = i;
      audio.currentTime = sentences[i].clip_start;
      playOrigin = audio.currentTime;
      playAudio();
    }

    // last i with start[i] <= t (binary search); 0 before the first sentence
    function sentenceAt(t) {
      let lo = 0;
      let hi = sentences.length - 1;
      let found = 0;
      while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (sentences[mid].start <= t) {
          found = mid;
          lo = mid + 1;
        } else {
          hi = mid - 1;
        }
      }
      return found;
    }

    function reachedClipEnd() {
      audio.pause();
      if (mode === "repeat" && !repeatTimer) {
        repeatTimer = setTimeout(() => {
          repeatTimer = 0;
          if (stopped || mode !== "repeat") return;
          audio.currentTime = sentences[current].clip_start;
          playAudio();
        }, REPEAT_DELAY_MS);
      }
      updateToggle();
    }

    function check() {
      if (stopped || sentences.length === 0 || audio.paused) return;
      if (mode === "continuous") {
        const t = audio.currentTime;
        let i = sentenceAt(t);
        if (leadIn !== null) {
          if (t >= sentences[leadIn].start || t < sentences[leadIn].clip_start - 0.05) leadIn = null;
          else i = leadIn;
        }
        setCurrent(i);
      } else if (audio.currentTime >= sentences[current].clip_end) {
        reachedClipEnd();
      }
    }

    function tick() {
      rafId = 0;
      check();
      updateHighlight();
      updateClock();
      if (!stopped && !audio.paused && !audio.ended) rafId = requestAnimationFrame(tick);
    }

    function startLoop() {
      if (!rafId && !stopped) rafId = requestAnimationFrame(tick);
    }

    list.addEventListener("click", (event) => {
      const hit = event.target.closest(".time, .text"); // translation elements never match
      const row = hit?.closest(".row");
      if (row) startFrom(Number(row.dataset.idx));
    });

    playBtn.addEventListener("click", () => {
      if (playBtn.dataset.state === "playing") {
        // 暫停 (the old 停止): pause and cancel a pending repeat
        cancelRepeat();
        audio.pause();
        setLit(null);
        updateToggle();
        return;
      }
      if (sentences.length === 0) return;
      if (mode === "continuous") {
        cancelRepeat();
        playAudio();
      } else {
        startFrom(current);
      }
    });
    prevBtn.addEventListener("click", () => {
      if (sentences.length > 0) startFrom(Math.max(0, current - 1));
    });
    nextBtn.addEventListener("click", () => {
      if (sentences.length > 0) startFrom(Math.min(sentences.length - 1, current + 1));
    });
    modeGroup.addEventListener("change", (event) => {
      if (event.target.name !== "mode") return;
      cancelRepeat();
      leadIn = null;
      mode = event.target.value;
      check();
      updateHighlight();
    });

    audio.addEventListener("play", () => {
      playOrigin = audio.currentTime;
      updateToggle();
      startLoop();
    });
    audio.addEventListener("playing", startLoop);
    audio.addEventListener("pause", () => {
      setLit(null);
      updateToggle();
    });
    audio.addEventListener("timeupdate", () => {
      check();
      updateHighlight();
      updateClock();
    });
    audio.addEventListener("ended", () => {
      leadIn = null;
      if (mode !== "continuous") reachedClipEnd();
      setLit(null);
      updateToggle(); // continuous: ended counts as not playing, so this shows 播放
      updateClock();
    });
    audio.addEventListener("seeked", () => {
      playOrigin = audio.currentTime;
    });
    for (const name of ["loadedmetadata", "durationchange", "seeked", "pause"]) {
      audio.addEventListener(name, updateClock);
    }

    setCurrent(0, false);
    updateClock();

    return () => {
      stopped = true;
      setLit(null);
      cancelRepeat();
      if (rafId) cancelAnimationFrame(rafId);
      rafId = 0;
      audio.pause();
      audio.removeAttribute("src");
      audio.load();
    };
  }

  load();

  return () => {
    disposed = true;
    teardown();
  };
}
