# Tasks：media-transcript-aligner

狀態：第 2 版，使用者已確認（含 §7.3 畫面）；實作中
設計：docs/design/20261206-1437-media-transcript-aligner-design.md
需求：docs/requirements/20261206-0133-media-transcript-aligner.md

## 執行規則

- 全部依序執行（後一個 task 依賴前一個的產出）；每個 task 由 main agent 驗收通過才進下一個。
- 執行者：system-execution-agent；審查：review-agent-neon。
- 每個 task 驗收通過 = 一個 commit 點（commit 前做提交前資安檢查）。
- 專案規則（不屬於需求驗證）：每個 task 結束時 ruff／Biome 無錯誤。
- 所有自動測試使用暫存的 DATA_DIR，不得動到真實的 `data/`。
- 驗證 ID（T-xx）定義見設計 §10。
- 測試影片：https://www.youtube.com/watch?v=OPZCQk8jF-I（3772s）。

## 迭代 1：貼網址 → 處理 → 逐句播放、快取管理

### T1 專案骨架與執行環境
- 內容：pyproject.toml + uv.lock（設計 §2 的依賴與版本鎖定；dev：pytest、ruff、playwright 鎖定版本）、biome.json、scripts/run.sh、app/config.py（DATA_DIR 可覆寫、host 固定 127.0.0.1）、最小 FastAPI app 提供空白首頁；deno 安裝到使用者目錄；Playwright Chromium。
- 驗收：
  - `uv sync` 成功；run.sh 啟動後 `curl 127.0.0.1:8000/` 回 200，`ss -ltn` 顯示只監聽 127.0.0.1。
  - 在 run.sh 的環境下實際做一次 GPU 推論：Whisper large-v3 float16 辨識測試音訊前 10 秒＋標點模型預測一次，皆在 GPU 上成功。
  - yt-dlp 讀取測試影片資訊：沒有 JS runtime／EJS 警告，且解析得到 m4a 音訊格式。
  - headless Chromium 能播放 AAC m4a（載入測試音訊片段、播放後 currentTime 前進）。
  - T-C1。

### T2 斷句與網址解析（純函式）
- 內容：app/sentences.py（設計 §3.2）、app/youtube.py 的網址解析與 id 驗證（設計 §5）。
- 驗收：T-S1、T-S2 全部通過；main agent 抽查測試案例涵蓋設計 §10 列出的情境。

### T3 處理流程（下載 → 辨識 → 標點 → 斷句）
- 內容：app/youtube.py 下載（含進度回呼）、app/punctuation.py（設計 §3.1）、app/pipeline.py；以 pytest（GPU marker）對測試影片實跑，不另做命令列入口。
- 驗收：T-P1。

### T4 資料庫、背景工作、API、快取管理
- 內容：app/db.py、app/worker.py、app/storage.py、app/main.py 的 API、音訊路由與啟動流程（鎖、恢復、孤立掃描）（設計 §1、§3–§6）。
- 驗收：T-A1、T-A2、T-A3；另驗證第二個服務程序在鎖被佔用時直接結束，且未改動 DB。

### T5 前端（首頁、播放頁）與 README
- 內容：app/static/（設計 §7）；README（安裝、啟動、SSH/VS Code 轉送、yt-dlp 更新、模型快取位置）。
- 驗收：T-E1 全部通過；首頁歷史清單顯示大小、最後開啟時間、總大小，刪除與重試可用（Playwright，使用假處理流程）。

### RV1 迭代 1 審查與修正
- review-agent-neon 審查迭代 1：實作是否與需求一致、正確性問題。main agent 判斷後安排修正並重新驗收受影響的驗證項目。

### U1 使用者實際操作
- T-U1：使用者透過 SSH / VS Code 轉送實際操作迭代 1。
- 結果（第 8 輪）：通過；回饋新增 R22，排入 T7。

## 迭代 2：逐句翻譯

### T6 設定與翻譯後端
- 內容：app/settings.py、app/translate.py、settings 與 translate API（設計 §8）。
- 注意：`/api/videos/{id}/...` 子路由要註冊在 `{video_id:path}` 路由之前（RV1 F11）。
- 驗收：T-T1。

### T7 前端翻譯與設定頁
- 內容：設定頁（API key、模型）、每句「翻譯 / 重新翻譯」按鈕、上下文 N 設定、錯誤訊息顯示；並一併處理 R22（播放/暫停合併為切換按鈕，設計 §7.2）。
- 驗收：T-T2；T-E1 更新後全部通過（含 R22 按鈕狀態）；之後由使用者執行 T-T3（同時確定預設模型）。
- T-T3 結果（第 9 輪）：`gemini-3.5-flash-lite` 翻譯正常（約 0.6 秒），定為預設；`gemini-3.8-flash` 免費層約 165 秒、超過 30 秒逾時而失敗。補上逾時專用錯誤 504 `llm_timeout`。

### RV2 迭代 2 審查與修正
- review-agent-neon 審查迭代 2；修正後重新驗收受影響項目，結案。

## 需要使用者提供

| 時間點 | 項目 |
|--------|------|
| U1 | 透過 SSH / VS Code 轉送實際操作迭代 1 |
| T7 之後 | 在設定頁填入 Gemini API key（由使用者自己輸入，不經過對話），執行 T-T3 |

## 審查處理（review-agent-fable，設計/tasks 第 1 版）

查證：F5（測試資料有 251 個零長度字、2 句長度 0、第 362 句為幻覺亂碼）、F9（uvicorn 先跑 lifespan 才綁 port）、F12（yt-dlp 需要 yt_dlp_ejs）已由 main agent 實際查證屬實。

| Finding | 處理 |
|---------|------|
| F1 已處理網址跳到播放頁 | 採納（設計 §7.1、T-E1） |
| F2 host 可被改成 0.0.0.0 | 採納：host 固定，只開放 port |
| F3 T-P1 不能證明 3 小時 | 採納：以 V3 推估記錄於設計 §10 |
| F4 Whisper 參數未寫明 | 採納（設計 §2） |
| F5 零長度句、幻覺文字 | 採納：短句合併規則與不變式（設計 §3.2）；幻覺文字列為殘留問題，待使用者接受 |
| F6 標點還原演算法未指定 | 採納（設計 §3.1） |
| F7 id 路徑穿越 | 採納（設計 §5） |
| F8 外鍵未開啟 | 採納（設計 §2、§4） |
| F9 誤啟動第二個服務 | 採納：flock（設計 §1） |
| F10 原生播放控制未定義 | 採納：隱藏原生控制列，改用自訂控制（設計 §7.2） |
| F11 Gemini 無效 key 回 400 | 採納（設計 §8、T-T3 假 key 實測） |
| F12 需要 yt_dlp_ejs | 採納：`yt-dlp[default]`（設計 §2） |
| F13 連續模式目前句定義 | 採納（設計 §7.2） |
| F14 重複計時取消、端點、背景分頁 | 採納；D3 補充待使用者確認 |
| F15 最後一句與音訊長度 | 採納：用 faster-whisper 的 info.duration、ended 事件 |
| F16 原子取工作、排隊順序、重試端點重複 | 採納：移除 /retry 端點 |
| F17 重啟自動重跑可能循環 | 採納：中斷改為 failed |
| F18 交易、零字 | 採納 |
| F19 idx < N、空內容、0600 建立 | 採納 |
| F20 GPU 閒置釋放無需求 | 採納：移除宣稱與驗證 |
| F21 /live/ 網址 | 採納 |
| F22 依賴說明 | 採納（設計 §2、§9） |
| F23 測試會刪真實資料 | 採納：DATA_DIR |
| F24 E2E 測試資料與 AAC | 採納：合成音訊、T1 AAC 探測 |
| F25 T7 驗收自相矛盾 | 採納：假上游 + 真後端 |
| F26 CUDA 偵測不足以證明 | 採納：T1 實際 GPU 推論 |
| F27 命令列入口、容許範圍 | 採納 |
| F28 首頁驗證方式 | 採納（併入 T-E1） |
| F29 使用者測試順序 | 採納：審查修正後才 U1；T7 的使用者操作併入 T-T3 |
| F30 ID 衝突 | 採納：RV1/RV2 |
| F31 lint 不是需求驗證 | 部分採納：lint 保留為專案規則（使用者規範要求使用 lint），不列為需求驗證 |
| 非必要：words.json | 採納：移除 |
| 非必要：Ollama 理由 | 採納：移除 |
| 非必要：translations 多餘欄位 | 採納：只留 text |
| 非必要：api_key_hint | 採納：移除 |
| 非必要：N 上限 10 | 不採納：保留為輸入限制，但不寫測試 |
