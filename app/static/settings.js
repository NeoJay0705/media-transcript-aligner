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
  const promptInput = el("textarea", { id: "translation-prompt", rows: 10 });
  const resetBtn = el("button", { type: "button", id: "reset-prompt", textContent: "恢復預設" });
  const saveBtn = el("button", { type: "submit", id: "save-btn", textContent: "儲存" });
  const controls = [keyInput, modelInput, promptInput, resetBtn, saveBtn];
  let defaultPrompt = "";
  // true once the prompt came from the server (initial GET or a successful PUT); until then it is
  // neither editable nor sent, so a stored custom prompt can't be overwritten with an empty box
  let promptLoaded = false;
  // disabled until the initial GET /api/settings settles, so nothing can be saved over unseen values
  for (const control of controls) control.disabled = true;
  const saveStatus = el("span", { id: "save-status", className: "save-status", role: "status" });

  const form = el("form", { id: "settings-form", className: "settings-form" }, [
    el("label", { htmlFor: "api-key", textContent: "Gemini API key" }),
    el("div", {}, [
      el("div", { className: "key-row" }, [keyInput, keyStatus]),
      el("div", { className: "hint", textContent: "（留空表示不變更）" }),
    ]),
    el("label", { htmlFor: "model", textContent: "模型" }),
    modelInput,
    el("label", { htmlFor: "translation-prompt", textContent: "翻譯提示詞" }),
    el("div", {}, [
      promptInput,
      el("div", {
        className: "hint",
        textContent: "（只影響之後的翻譯；已翻好的句子請按「重新翻譯」）",
      }),
    ]),
    el("div", { className: "settings-actions" }, [saveStatus, resetBtn, saveBtn]),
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

  resetBtn.addEventListener("click", () => {
    if (resetBtn.disabled) return;
    promptInput.value = defaultPrompt;
    showStatus("已填入預設，按儲存後生效");
  });

  function applyPrompt(body) {
    if (
      typeof body?.translation_prompt !== "string" ||
      typeof body?.default_translation_prompt !== "string"
    ) {
      return; // malformed body: keep the previous state so a later save cannot wipe the prompt
    }
    defaultPrompt = body.default_translation_prompt;
    promptInput.value = body.translation_prompt;
    promptLoaded = true;
  }

  function enableControls() {
    for (const control of controls) {
      control.disabled = !promptLoaded && (control === promptInput || control === resetBtn);
    }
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
        applyPrompt(body);
      }
    } catch {
      if (!disposed && generation === startedAt) showStatus("無法載入設定", true);
    } finally {
      if (!disposed) enableControls();
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (saveBtn.disabled) return; // initial load pending or a save in flight
    generation += 1;
    saveBtn.disabled = true;
    resetBtn.disabled = true;
    showStatus("");
    const payload = { api_key: keyInput.value, model: modelInput.value.trim() };
    if (promptLoaded) payload.translation_prompt = promptInput.value;
    try {
      const res = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await res.json().catch(() => ({}));
      if (disposed) return;
      if (!res.ok) {
        showStatus(body.message ?? "儲存失敗", true);
      } else {
        keyInput.value = "";
        applyStatus(body);
        modelInput.value = body.model ?? modelInput.value;
        applyPrompt(body);
        showStatus("已儲存");
      }
    } catch {
      if (!disposed) showStatus("無法連線到伺服器", true);
    } finally {
      if (!disposed) enableControls();
    }
  });

  load();

  return () => {
    disposed = true;
  };
}
