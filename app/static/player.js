// Player page (design §7.2). Playback state is decided only by the rules below; the <audio>
// element has no native controls.
import { formatClock } from "./format.js";

const REPEAT_DELAY_MS = 500;

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  for (const child of children) node.append(child);
  return node;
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
    const playBtn = el("button", { type: "button", id: "btn-play", textContent: "▶ 播放" });
    const prevBtn = el("button", { type: "button", id: "btn-prev", textContent: "上一句" });
    const stopBtn = el("button", { type: "button", id: "btn-stop", textContent: "停止" });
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

    const list = el("div", { id: "sentence-list", className: "sentences" });
    const rows = sentences.map((s) => {
      const row = el("div", { className: "row" }, [
        el("span", { className: "time", textContent: formatClock(s.start) }),
        el("span", { className: "text", textContent: s.text }),
      ]);
      row.dataset.idx = String(s.idx);
      return row;
    });
    list.append(...rows);

    const bar = el("div", { className: "player-bar" }, [
      el("div", { className: "player-title" }, [
        el("a", { className: "back", href: "#/", textContent: "← 返回" }),
        el("span", { className: "title", textContent: video.title || video.url }),
      ]),
      el("div", { className: "controls" }, [playBtn, prevBtn, stopBtn, nextBtn, clock]),
      modeGroup,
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

    function cancelRepeat() {
      if (repeatTimer) {
        clearTimeout(repeatTimer);
        repeatTimer = 0;
      }
    }

    function playAudio() {
      audio.play().catch(() => {});
      startLoop();
    }

    function startFrom(i) {
      cancelRepeat();
      setCurrent(i);
      leadIn = i;
      audio.currentTime = sentences[i].clip_start;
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
      updateClock();
      if (!stopped && !audio.paused) rafId = requestAnimationFrame(tick);
    }

    function startLoop() {
      if (!rafId && !stopped) rafId = requestAnimationFrame(tick);
    }

    list.addEventListener("click", (event) => {
      const hit = event.target.closest(".time, .text");
      const row = hit?.closest(".row");
      if (row) startFrom(Number(row.dataset.idx));
    });

    playBtn.addEventListener("click", () => {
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
    stopBtn.addEventListener("click", () => {
      cancelRepeat();
      audio.pause();
    });
    modeGroup.addEventListener("change", (event) => {
      if (event.target.name !== "mode") return;
      cancelRepeat();
      leadIn = null;
      mode = event.target.value;
      check();
    });

    audio.addEventListener("play", startLoop);
    audio.addEventListener("playing", startLoop);
    audio.addEventListener("timeupdate", () => {
      check();
      updateClock();
    });
    audio.addEventListener("ended", () => {
      leadIn = null;
      if (mode !== "continuous") reachedClipEnd();
      updateClock();
    });
    for (const name of ["loadedmetadata", "durationchange", "seeked", "pause"]) {
      audio.addEventListener(name, updateClock);
    }

    setCurrent(0, false);
    updateClock();

    return () => {
      stopped = true;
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
