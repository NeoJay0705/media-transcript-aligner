// Settings page (design §7.3): Gemini API key (write-only) and model.

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  for (const child of children) node.append(child);
  return node;
}

export function mountSettings(root) {
  let disposed = false;
  let generation = 0; // bumped by every save; a load that started earlier must not overwrite it

  const keyInput = el("input", {
    id: "api-key",
    type: "password",
    autocomplete: "new-password",
    value: "",
  });
  const keyStatus = el("span", { id: "key-status", className: "key-status" });
  const modelInput = el("input", { id: "model", type: "text", autocomplete: "off" });
  const saveBtn = el("button", { type: "submit", id: "save-btn", textContent: "儲存" });
  // disabled until the initial GET /api/settings settles, so nothing can be saved over unseen values
  for (const control of [keyInput, modelInput, saveBtn]) control.disabled = true;
  const saveStatus = el("span", { id: "save-status", className: "save-status", role: "status" });

  const form = el("form", { id: "settings-form", className: "settings-form" }, [
    el("label", { htmlFor: "api-key", textContent: "Gemini API key" }),
    el("div", {}, [
      el("div", { className: "key-row" }, [keyInput, keyStatus]),
      el("div", { className: "hint", textContent: "（留空表示不變更）" }),
    ]),
    el("label", { htmlFor: "model", textContent: "模型" }),
    modelInput,
    el("div", { className: "settings-actions" }, [saveStatus, saveBtn]),
  ]);

  root.append(
    el("main", { className: "page" }, [
      el("div", { className: "settings-head" }, [
        el("a", { className: "back", href: "#/", textContent: "← 返回" }),
        el("h2", { textContent: "設定" }),
      ]),
      form,
    ]),
  );

  function showStatus(text, isError = false) {
    saveStatus.textContent = text;
    saveStatus.classList.toggle("error", isError);
  }

  function applyStatus(body) {
    keyStatus.textContent = body.api_key_set ? "已設定" : "未設定";
    keyStatus.dataset.set = body.api_key_set ? "true" : "false";
  }

  async function load() {
    const startedAt = generation;
    try {
      const res = await fetch("/api/settings");
      const body = await res.json();
      if (disposed) return;
      if (!res.ok) throw new Error("load failed");
      if (generation === startedAt) {
        applyStatus(body);
        modelInput.value = body.model ?? "";
      }
    } catch {
      if (!disposed && generation === startedAt) showStatus("無法載入設定", true);
    } finally {
      if (!disposed) for (const control of [keyInput, modelInput, saveBtn]) control.disabled = false;
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (saveBtn.disabled) return; // initial load pending or a save in flight
    generation += 1;
    saveBtn.disabled = true;
    showStatus("");
    try {
      const res = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: keyInput.value, model: modelInput.value.trim() }),
      });
      const body = await res.json().catch(() => ({}));
      if (disposed) return;
      if (!res.ok) {
        showStatus(body.message ?? "儲存失敗", true);
      } else {
        keyInput.value = "";
        applyStatus(body);
        modelInput.value = body.model ?? modelInput.value;
        showStatus("已儲存");
      }
    } catch {
      if (!disposed) showStatus("無法連線到伺服器", true);
    } finally {
      saveBtn.disabled = false;
    }
  });

  load();

  return () => {
    disposed = true;
  };
}
