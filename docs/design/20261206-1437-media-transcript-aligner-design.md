# 設計：media-transcript-aligner

狀態：待使用者審查（第 1 版）
需求來源：docs/requirements/20261206-0133-media-transcript-aligner.md

## 0. 需求變更（第 6 輪）

| ID | 需求 | 來源 |
|----|------|------|
| R21 | 快取（處理過的影片資料）要可管理，避免長期沒用的資料變成孤立資源 | 使用者 |

設計對應見 §6。

## 1. 架構總覽

```
遠端瀏覽器 ──SSH / VS Code 轉送──> 127.0.0.1:8000
                                    │
                         ┌──────────┴───────────┐
                         │ FastAPI（單一程序）    │
                         │  ├ 靜態網頁 (HTML/JS)  │
                         │  ├ REST API           │
                         │  ├ 音訊檔（支援 Range）│
                         │  └ 背景 worker 執行緒  │──> yt-dlp ─> YouTube
                         │       (一次一個工作)    │──> faster-whisper (GPU)
                         │                        │──> 標點還原模型 (GPU)
                         │  翻譯 API handler ─────│──> Gemini API
                         └──────────┬───────────┘
                                    │
                     data/（git ignore）：app.db、settings.json、videos/<id>/
```

- 單一使用者、低併發 → 不需要擴展性設計；不需要 gateway / batch。
- 一個 Python 程序同時提供網頁、API、背景處理；處理用一條背景執行緒依序執行（A1）。
- 服務只綁 127.0.0.1（R19），不做登入。

## 2. 技術選擇

| 項目 | 選擇 | 理由 |
|------|------|------|
| 後端語言 | Python 3.12 | 語音辨識與標點模型都是 Python 生態；技術驗證已在此環境通過 |
| 套件管理 | uv + pyproject.toml | 已安裝；可在 pyproject 指定 PyTorch cu128 index（Blackwell 需要） |
| Web 框架 | FastAPI + uvicorn | 成熟；Starlette 1.10 的 FileResponse 已支援 Range（已確認） |
| 下載 | yt-dlp（Python API）+ deno | yt-dlp 已警告沒有 JS runtime 的 YouTube 解析將淘汰；deno 裝在使用者目錄，不需 sudo |
| 語音辨識 | faster-whisper large-v3, float16, `word_timestamps=True`, `vad_filter=True` | 技術驗證通過（V2/V3） |
| 標點 | deepmultilingualpunctuation（oliverguhr/fullstop-punctuation-multilang-large） | 技術驗證通過（V5） |
| 資料庫 | SQLite（WAL） | 單一使用者；標準庫內建；工作狀態可跨重啟保存 |
| 前端 | 原生 HTML + JavaScript（ES modules），不需打包 | 頁面少；不引入建置流程 |
| LLM | Gemini API 的 OpenAI 相容端點（httpx 呼叫） | 免費層；之後要換本機 Ollama 只改設定 |
| Lint | Python：ruff；JavaScript：Biome | 各語言主流工具，免設定即可使用 |
| 瀏覽器測試 | Playwright（Python，headless Chromium） | 驗證實際執行的播放行為 |

## 3. 處理流程（迭代 1）

狀態機：`queued → downloading → transcribing → segmenting → ready`；任何階段出錯 → `failed`。

| 階段 | 做法 | 進度 |
|------|------|------|
| downloading | yt-dlp 只下載音訊，格式 `bestaudio[ext=m4a]/bestaudio`、`noplaylist`，存成 `videos/<id>/audio.m4a`；取得標題與長度 | 已下載位元組 / 總位元組 |
| transcribing | faster-whisper；結果的字與時間存 `videos/<id>/words.json` | 最後一個 segment 結束時間 / 音訊長度 |
| segmenting | 去掉 Whisper 標點並轉小寫送進標點模型，把預測的標點接回原字（保留原字與時間）；切句；算播放範圍；寫入 DB | 完成即 100% |

- 模型在每個工作開始時載入、結束後釋放 → 閒置時不佔 GPU 記憶體（載入約 3 秒，相對處理時間可忽略）。
- yt-dlp 下載的 m4a 的 `moov` 在檔頭（已確認），瀏覽器可以邊下載邊播放和跳轉，不需要轉檔。
- 失敗時：記錄錯誤訊息，刪除該影片目錄裡的未完成檔案（R21），狀態設為 `failed`，可以重試（A4）。
- 服務重啟時：沒完成的工作（queued 以外的進行中狀態）清掉未完成檔案、改回 `queued`，重新處理。
- 關掉瀏覽器不影響處理（A2）：處理在伺服器端執行，前端只是輪詢狀態。

### 3.1 斷句與播放範圍（純函式，單元測試覆蓋）

- 依序走訪每個字，字尾是 `.` 或 `?` 就結束一句（標點模型不會輸出 `!`）。最後剩下的字自成一句。
- 句子文字 = 該句各字串接後去除頭尾空白。
- 句子 `start` = 第一個字開始；`end` = 最後一個字結束。
- 播放範圍（R14）：
  - `clip_start = max(start − 0.5, 上一句 end)`；第一句為 `max(start − 0.5, 0)`
  - `clip_end = min(end + 0.2, 下一句 start)`；最後一句為 `min(end + 0.2, 音訊長度)`
- 長句不切（R18）。

## 4. 資料儲存

```
data/                      （git ignore）
├── app.db                 SQLite
├── settings.json          Gemini API key 與模型（檔案權限 0600）
└── videos/<youtube_id>/
    ├── audio.m4a
    └── words.json         Whisper 原始字級結果（留給之後的手動修正斷句）
```

SQLite 資料表：

| 表 | 欄位 |
|----|------|
| videos | id（YouTube ID，主鍵）、url、title、duration、status、progress（0–100）、error、created_at、last_opened_at |
| sentences | video_id、idx、start、end、clip_start、clip_end、text；主鍵 (video_id, idx) |
| translations | video_id、idx、text、model、context_n、created_at；主鍵 (video_id, idx)（重新翻譯即覆蓋） |

- 刪除影片時，sentences 與 translations 一併刪除（外鍵 `ON DELETE CASCADE`）。
- 每條執行緒各自開 SQLite 連線；WAL 模式讓背景寫入時仍可讀取。

## 5. API

| 方法 | 路徑 | 說明 |
|------|------|------|
| POST | /api/videos `{url}` | 解析 YouTube ID。不是 YouTube 網址 → 400。已存在且 ready → 回傳既有（A3）；已存在且 failed → 重新排隊；已在處理/排隊 → 回傳目前狀態；否則新增並排隊 |
| GET | /api/videos | 清單：id、title、duration、status、progress、error、size_bytes、last_opened_at，加上總大小 |
| GET | /api/videos/{id} | 單一影片；ready 時附 sentences（含已存的譯文），並更新 last_opened_at |
| DELETE | /api/videos/{id} | 刪除資料與檔案；正在處理中 → 409 |
| POST | /api/videos/{id}/retry | failed → queued |
| GET | /media/{id}/audio.m4a | 音訊檔，支援 Range（遠端跳轉播放需要） |
| GET / PUT | /api/settings | 讀：`{model, api_key_set, api_key_hint}`（只顯示末 4 碼，不回傳完整 key）；寫：`{api_key?, model?}`（迭代 2） |
| POST | /api/videos/{id}/sentences/{idx}/translate `{context_n}` | 翻譯一句（迭代 2）；錯誤碼見 §8 |

YouTube 網址支援：`youtube.com/watch?v=`、`youtu.be/`、`youtube.com/shorts/`、`m.youtube.com`；帶 `list=` 時只取 `v`。

## 6. 快取管理（R21）

- 歷史清單每部影片顯示：標題、長度、狀態、佔用空間、最後開啟時間；最上方顯示總佔用空間。
- 每部影片有「刪除」按鈕（需確認）：刪 DB 資料（含譯文）與 `videos/<id>/` 目錄。
- 自動清理，不需要手動處理：
  - 工作失敗 → 立即刪除該影片的未完成檔案。
  - 服務啟動時掃描：`videos/` 底下沒有對應 DB 資料的目錄（孤立資源）→ 刪除；中斷的工作 → 清檔並重新排隊。
- **不做自動過期刪除**：資料包含使用者觸發過的譯文；清單依最後開啟時間排序、顯示大小，讓使用者判斷要刪什麼。
- 模型檔（Whisper 約 3GB、標點模型約 2GB，在 `~/.cache/huggingface`）是所有影片共用的，不屬於單一影片的快取，不在清單管理；README 說明位置與移除方式。
- 空間參考：音訊約 60MB/小時。

## 7. 前端

單頁應用，hash 路由：`#/`（首頁）、`#/v/<id>`（播放頁）、`#/settings`（迭代 2）。

### 7.1 首頁
- 網址輸入框 + 「處理」。
- 歷史清單（§6），包含排隊/處理中的項目、進度與階段；有工作在處理時每 1 秒輪詢 `GET /api/videos`，沒有就停止輪詢。
- 失敗項目顯示錯誤訊息 +「重試」。

### 7.2 播放頁
- `<audio>` 播放 `/media/<id>/audio.m4a`；句子清單（時間、原文，迭代 2 加譯文與按鈕）。
- 播放控制邏輯：

| 操作/模式 | 行為 |
|-----------|------|
| 點擊句子 i | 跳到 `clip_start[i]` 播放，目前句 = i |
| 單句停 | 播到 `clip_end[i]` 時暫停 |
| 單句重複 | 播到 `clip_end[i]` 時暫停 → 等 0.5 秒 → 跳回 `clip_start[i]` 再播；直到按停止（R15） |
| 連續 | 不中途停；依目前播放時間更新目前句並高亮、自動捲動 |
| 上一句 / 下一句 | 目前句 ±1，依目前模式播放 |
| 停止 | 暫停並取消重複 |

- 停止點偵測：頁面可見時用 `requestAnimationFrame`（約 16ms 檢查一次），另外以 `timeupdate` 事件作為備援。
  - 已知限制：瀏覽器分頁在背景時，計時器會被瀏覽器降頻，停止點可能延遲（最多約 0.25 秒）。驗收以分頁在前景為準。
- 3 小時約 1500 句，直接渲染即可，不需要虛擬捲動。

## 8. 翻譯（迭代 2）

- 端點：`POST https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`，Bearer = API key。
- 模型：設定頁的文字欄位。預設值在實作時用使用者的 key 實測，選一個免費層可用的 Flash 系列模型。
- 提示詞（A5，固定）：
  - system：專業譯者；把「目標句」翻成繁體中文（台灣用語）；上下文只用來理解；只輸出譯文。
  - user：`Context:` 前 N 句原文（N 為畫面設定，預設 3，最多 10）；`Target:` 目標句。
- 逾時 30 秒。結果寫入 translations 後回傳。
- 錯誤對應：

| 情況 | 回應 | 畫面 |
|------|------|------|
| 未設定 API key | 400 `no_api_key` | 「請先到設定頁填入 API key」 |
| Gemini 回 429 | 429 `quota_exceeded` | 「已達額度上限，稍後再試」（Q20） |
| key 無效（401/403） | 400 `invalid_api_key` | 「API key 無效」 |
| 其他錯誤 / 逾時 | 502 `llm_error` | 「翻譯失敗，請重試」 |

- API key 只存在 `data/settings.json`（權限 0600），API 回應與 log 都不包含完整 key（R20）。

## 9. 程式結構

```
pyproject.toml           依賴、ruff 設定、PyTorch cu128 index
biome.json               JavaScript lint 設定
scripts/run.sh           設定 CUDA 函式庫路徑、啟動 uvicorn（127.0.0.1:8000，可用環境變數改）
app/
  main.py                FastAPI app、路由、靜態檔、啟動時的掃描
  config.py              路徑、host/port
  db.py                  SQLite schema 與查詢
  youtube.py             網址解析、下載
  sentences.py           斷句、播放範圍（純函式）
  pipeline.py            辨識、標點、組合處理流程
  worker.py              背景執行緒、狀態轉換、進度
  storage.py             空間計算、刪除、孤立資源掃描
  settings.py            設定檔讀寫（迭代 2）
  translate.py           提示詞、呼叫 Gemini、錯誤對應（迭代 2）
  static/                index.html、app.js、style.css
tests/                   pytest 單元/整合測試；tests/e2e/ 為 Playwright
README.md                安裝、啟動、SSH 轉送、模型快取位置
```

`spikes/` 保留作為技術驗證紀錄，不被 app 引用。

## 10. 驗證項目（只保留影響需求正確性的）

| ID | 驗證 | 對應需求 | 為什麼不能刪 |
|----|------|----------|--------------|
| T-S1 | 斷句與播放範圍單元測試（含首句、末句、間隔 < 0.5s、間隔為 0、沒有句尾標點） | R6、R14、R18 | 核心規則，錯了每句都播錯 |
| T-S2 | YouTube 網址解析單元測試（各種格式、非 YouTube 拒絕） | R3 | 輸入邊界；錯了無法處理或誤收 |
| T-P1 | 用測試影片實跑完整處理（真 GPU、真模型） | R4、R6、R11 | 唯一能證明實際執行元件可用；統計需與技術驗證一致 |
| T-A1 | API 測試（用假的處理流程，跑得快）：重複網址、失敗與重試、重啟恢復、刪除、孤立資源掃描、處理中不能刪除 | A1–A4、R21 | 狀態轉換錯誤會造成重跑、資料遺失或孤立檔案 |
| T-A2 | 音訊 Range 請求回 206 | R19 | 遠端瀏覽器跳轉播放依賴它 |
| T-E1 | Playwright：單句停（停在 clip_end 後 0.1 秒內）、單句重複（約 0.5 秒後回到 clip_start、按停止後不再播）、連續（高亮跟著換句）、上一句/下一句 | R7、R8、R14、R15 | 驗證真正執行的播放邏輯 |
| T-T1 | 翻譯單元測試（假 HTTP）：提示詞只含前 N 句與目標句；429/401/逾時 對應正確；API 回應不含完整 key | R16、R20、Q20 | 錯誤對應是需求明定的行為 |
| T-T2 | 用使用者的 key 真實翻譯一句 | R12、R16 | 驗證預設模型在免費層可用 |
| T-U1 | 使用者透過 SSH / VS Code 轉送實際操作一次 | R19 | 最終使用環境 |

刪掉的驗證：效能/壓力測試（單一使用者）、併發測試（只有一條背景執行緒寫入）、跨瀏覽器測試（未要求）。

## 11. 非功能面判斷

| 項目 | 判斷 |
|------|------|
| 擴展性 / 高併發 | 不需要（單一使用者） |
| 併發存取 | 只有背景執行緒與 API 同時讀寫 SQLite；用 WAL 與一次一個工作解決 |
| 效能 | 3 小時影片約 15 分鐘處理；前端 1500 句直接渲染 |
| 安全 | 只綁 127.0.0.1；API key 檔案權限 0600，不回傳、不記錄 |
| 外部服務失敗 | YouTube 下載失敗 → 顯示錯誤並可重試；Gemini 失敗 → §8 的對應表 |
| 外部依賴風險 | YouTube 常改版造成 yt-dlp 失效 → README 說明 `uv pip install -U yt-dlp` 更新方式 |

## 12. 需要使用者決定 / 確認

| ID | 項目 | 建議 |
|----|------|------|
| D1 | 快取管理（R21）採「手動刪除 + 自動清除失敗與孤立檔案」，不做自動過期刪除 | 建議如此（避免誤刪已翻譯的內容） |
| D2 | 額外安裝：deno（約 100MB，裝在使用者目錄）、Playwright Chromium（約 150MB，只用於測試） | 建議安裝 |
| D3 | 背景分頁時停止點可能延遲最多約 0.25 秒 | 建議接受 |
