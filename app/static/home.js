// Home page: URL form + history list with polling (design §6, §7.1).
import { formatDuration, formatOpened, formatSize, isActive, statusText } from "./format.js";

const POLL_MS = 1000;

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  for (const child of children) node.append(child);
  return node;
}

async function postUrl(url) {
  const res = await fetch("/api/videos", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
  const body = await res.json().catch(() => ({}));
  return { ok: res.ok, body };
}

export function mountHome(root) {
  let disposed = false;
  let timer = 0;
  let generation = 0;

  const input = el("input", {
    id: "url-input",
    type: "text",
    placeholder: "https://www.youtube.com/watch?v=...",
    autocomplete: "off",
  });
  const submit = el("button", { type: "submit", id: "submit-btn", textContent: "處理" });
  const form = el("form", { id: "submit-form", className: "url-form" }, [
    el("label", { htmlFor: "url-input", textContent: "YouTube 網址" }),
    input,
    submit,
  ]);
  const message = el("p", { id: "message", className: "message", role: "alert" });
  const total = el("span", { id: "total-size", textContent: "-" });
  const tbody = el("tbody");
  const head = el("tr");
  for (const name of ["標題", "長度", "狀態", "大小", "最後開啟", ""]) {
    head.append(el("th", { textContent: name }));
  }
  const table = el("table", { id: "history", className: "history" }, [
    el("thead", {}, [head]),
    tbody,
  ]);

  root.append(
    el("header", { className: "topbar" }, [
      el("h1", { textContent: "media-transcript-aligner" }),
      el("a", { id: "settings-link", href: "#/settings", textContent: "設定" }),
    ]),
    el("main", { className: "page" }, [
      form,
      message,
      el("div", { className: "history-head" }, [
        el("h2", { textContent: "歷史清單" }),
        el("span", {}, ["總佔用空間：", total]),
      ]),
      table,
    ]),
  );

  function showMessage(text) {
    message.textContent = text;
  }

  function actionButton(label, className, handler) {
    return el("button", { type: "button", className, textContent: label, onclick: handler });
  }

  async function retry(video) {
    showMessage("");
    try {
      const { ok, body } = await postUrl(video.url);
      if (!ok) showMessage(body.message ?? "重試失敗");
    } catch {
      showMessage("無法連線到伺服器");
    }
    refresh();
  }

  async function remove(video) {
    if (!confirm(`確定要刪除「${video.title || video.url}」？`)) return;
    showMessage("");
    try {
      const res = await fetch(`/api/videos/${encodeURIComponent(video.id)}`, { method: "DELETE" });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        showMessage(body.message ?? "刪除失敗");
      }
    } catch {
      showMessage("無法連線到伺服器");
    }
    refresh();
  }

  function titleCell(video) {
    const label = video.title || video.url;
    if (video.status === "ready") {
      return el("a", { className: "title-link", href: `#/v/${video.id}`, textContent: label });
    }
    return el("span", { className: "title-text", textContent: label });
  }

  function render(data) {
    total.textContent = formatSize(data.total_size_bytes);
    const rows = data.videos.map((video) => {
      const actions = el("td", { className: "actions" });
      if (video.status === "failed") actions.append(actionButton("重試", "retry", () => retry(video)));
      if (video.status === "queued" || video.status === "ready" || video.status === "failed") {
        actions.append(actionButton("刪除", "delete", () => remove(video)));
      }
      const row = el("tr", {}, [
        el("td", { className: "title" }, [titleCell(video)]),
        el("td", { className: "duration", textContent: formatDuration(video.duration) }),
        el("td", { className: "status", textContent: statusText(video) }),
        el("td", { className: "size", textContent: formatSize(video.size_bytes) }),
        el("td", { className: "opened", textContent: formatOpened(video.last_opened_at) }),
        actions,
      ]);
      row.dataset.id = video.id;
      row.dataset.status = video.status;
      return row;
    });
    tbody.replaceChildren(...rows);
  }

  async function refresh() {
    clearTimeout(timer);
    timer = 0;
    const mine = ++generation;
    let data = null;
    try {
      const res = await fetch("/api/videos");
      data = await res.json();
      if (!res.ok || !Array.isArray(data?.videos)) throw new Error("bad response");
    } catch {
      if (!disposed && mine === generation) {
        showMessage("無法連線到伺服器");
        timer = setTimeout(refresh, POLL_MS * 2);
      }
      return;
    }
    if (disposed || mine !== generation) return;
    render(data);
    if (data.videos.some(isActive)) timer = setTimeout(refresh, POLL_MS);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const url = input.value.trim();
    if (!url) return;
    showMessage("");
    submit.disabled = true;
    try {
      const { ok, body } = await postUrl(url);
      if (disposed) return;
      if (!ok) {
        showMessage(body.message ?? "送出失敗");
      } else if (body.status === "ready") {
        location.hash = `#/v/${body.id}`;
        return;
      } else {
        if (input.value.trim() === url) input.value = "";
      }
    } catch {
      showMessage("無法連線到伺服器");
    } finally {
      submit.disabled = false;
    }
    refresh();
  });

  refresh();

  return () => {
    disposed = true;
    clearTimeout(timer);
  };
}
