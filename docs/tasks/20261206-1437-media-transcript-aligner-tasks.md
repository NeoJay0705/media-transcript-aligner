# Tasks：media-transcript-aligner

狀態：待使用者審查（第 1 版）
設計：docs/design/20261206-1437-media-transcript-aligner-design.md
需求：docs/requirements/20261206-0133-media-transcript-aligner.md

## 執行規則

- 全部依序執行（後一個 task 依賴前一個的產出）；每個 task 由 main agent 驗收通過才進下一個。
- 執行者：system-execution-agent；審查：review-agent-neon。
- 每個 task 驗收通過 = 一個 commit 點（commit 前做提交前資安檢查）。
- 每個 task 結束時 ruff（Python）／Biome（JS）必須無錯誤。
- 測試影片：https://www.youtube.com/watch?v=OPZCQk8jF-I（3772s）。

## 迭代 1：貼網址 → 處理 → 逐句播放、快取管理

### T1 專案骨架與執行環境
- 內容：pyproject.toml（uv、PyTorch cu128 index、faster-whisper、deepmultilingualpunctuation、transformers<5、av<17、fastapi、uvicorn、yt-dlp、httpx；dev：pytest、ruff、playwright）、biome.json、scripts/run.sh（設定 CUDA 函式庫路徑、啟動 127.0.0.1:8000）、最小 FastAPI app 提供空白首頁；deno 安裝到使用者目錄；.gitignore 補上需要的項目。
- 驗收：
  - `uv sync` 成功；run.sh 啟動後 `curl 127.0.0.1:8000/` 回 200，且 `ss -ltn` 顯示只監聽 127.0.0.1。
  - 在 run.sh 的環境下：`torch.cuda.is_available()` 為 True、ctranslate2 偵測到 CUDA 裝置。
  - yt-dlp 讀取測試影片資訊時不再出現 JS runtime 警告。
  - ruff、Biome 無錯誤。

### T2 斷句與網址解析（純函式）
- 內容：app/sentences.py（設計 §3.1）、app/youtube.py 的網址解析部分（設計 §5）；單元測試 T-S1、T-S2。
- 驗收：pytest 全部通過；main agent 抽查測試案例涵蓋：首句、末句、間隔 < 0.5s、間隔 0、沒有句尾標點、`?` 斷句；網址各格式與非 YouTube 拒絕。

### T3 處理流程（下載 → 辨識 → 標點 → 斷句）
- 內容：app/youtube.py 下載部分（含進度回呼）、app/pipeline.py；提供命令列入口，可對一個網址跑完整流程並輸出結果（尚不寫 DB）。
- 驗收（T-P1）：用測試影片實跑：
  - 句數、句長中位數/最大值、最後一句結束時間，與技術驗證（378 句、中位數 6.1s、最長 58.2s、結束 3764.1s）相近（差異需說明原因）。
  - 每句 clip 範圍符合 §3.1 規則（以程式檢查全部句子）。
  - 進度回呼有遞增輸出。

### T4 資料庫、背景工作、API、快取管理
- 內容：app/db.py、app/worker.py、app/storage.py、app/main.py 的 API 與音訊路由（設計 §3–§6）。
- 驗收：
  - T-A1（假處理流程）：重複網址回傳既有、失敗後未完成檔案被刪除且可重試、重啟後中斷工作重新排隊、刪除會移除資料與檔案、啟動時刪除孤立目錄、處理中刪除回 409、排隊依序一次一個。
  - T-A2：`curl -H "Range: bytes=0-99"` 回 206 且長度 100。
  - 真實流程：透過 API 送出測試影片 → 輪詢到 ready → `GET /api/videos/{id}` 句數與 T3 一致；服務仍在執行時，nvidia-smi 顯示該程序已釋放模型佔用的 GPU 記憶體（設計 §3）。

### T5 前端（首頁、播放頁）
- 內容：app/static/（設計 §7），Playwright 測試 T-E1；README（安裝、啟動、SSH/VS Code 轉送、yt-dlp 更新、模型快取位置）。
- 驗收：
  - T-E1 全部通過（單句停誤差 ≤ 0.1s、單句重複間隔約 0.5s 且停止後不再播、連續模式高亮換句、上一句/下一句）。
  - 首頁：送出網址看到進度；歷史清單顯示大小、最後開啟時間、總大小；刪除與重試可用。
  - T-U1：使用者透過 SSH / VS Code 轉送實際操作確認。

### R1 迭代 1 審查
- review-agent-neon 審查迭代 1：實作是否與需求一致、正確性問題。main agent 判斷後安排修正。

## 迭代 2：逐句翻譯

### T6 設定與翻譯後端
- 內容：app/settings.py、app/translate.py、settings 與 translate API（設計 §8）。
- 驗收（T-T1，假 HTTP）：提示詞只含前 N 句與目標句、N 上限 10；429 → `quota_exceeded`、401/403 → `invalid_api_key`、逾時 → `llm_error`、未設定 key → `no_api_key`；`GET /api/settings` 不含完整 key；settings.json 權限 0600；譯文寫入 DB，重新翻譯會覆蓋。

### T7 前端翻譯與設定頁
- 內容：設定頁（API key、模型）、每句「翻譯 / 重新翻譯」按鈕、上下文 N 設定、錯誤訊息顯示。
- 驗收：
  - Playwright（攔截翻譯 API 回假資料）：按翻譯顯示譯文、重開頁面譯文仍在、429 顯示「已達額度上限，稍後再試」。
  - T-T2：使用者在設定頁填入自己的 key 後，真實翻譯一句成功；確定預設模型。
  - T-U1：使用者實際操作確認。

### R2 迭代 2 審查
- review-agent-neon 審查迭代 2；修正後結案。

## 需要使用者提供

| 時間點 | 項目 |
|--------|------|
| T5 結束 | 透過 SSH / VS Code 轉送實際操作 |
| T7 | 在設定頁填入 Gemini API key（由使用者自己輸入，不經過對話） |
