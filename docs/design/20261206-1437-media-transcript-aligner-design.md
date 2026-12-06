# 設計：media-transcript-aligner

狀態：第 2 版，使用者已確認（含 §7.3 畫面）；實作中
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

- 單一使用者、低併發 → 不需要擴展性設計。
- 一個 Python 程序：uvicorn 單一 worker、不開 `--reload`；背景工作是一條 daemon 執行緒，一次處理一部影片（A1）。
- 服務固定綁 127.0.0.1（R19），只有 port 可用環境變數改；不做登入。
- 啟動時先對 `data/.lock` 取得獨佔 `flock`，取不到就結束程序（避免誤啟動第二個服務時，啟動流程動到正在處理的工作；uvicorn 會先跑啟動流程才綁 port）。

## 2. 技術選擇

| 項目 | 選擇 | 理由 |
|------|------|------|
| 後端語言 | Python 3.12 | 語音辨識與標點模型都是 Python 生態；技術驗證已在此環境通過 |
| 套件管理 | uv + pyproject.toml + uv.lock | 已安裝；可在 pyproject 指定 PyTorch cu128 index（Blackwell 需要） |
| Web 框架 | FastAPI + uvicorn | Starlette 1.10 的 FileResponse 已支援 Range（已確認） |
| 下載 | `yt-dlp[default]`（含 yt_dlp_ejs）+ deno（裝在使用者目錄，run.sh 加入 PATH） | yt-dlp 解析 YouTube 需要 JS runtime 與 EJS 套件 |
| 語音辨識 | faster-whisper large-v3, float16, `language="en"`, `word_timestamps=True`, `vad_filter=True`, `condition_on_previous_text` 用預設值 | 與技術驗證（V2/V3/V5）相同設定 |
| 標點 | deepmultilingualpunctuation（oliverguhr/fullstop-punctuation-multilang-large） | 技術驗證通過（V5） |
| 資料庫 | SQLite（WAL、每個連線 `PRAGMA foreign_keys=ON`） | 單一使用者；標準庫內建；工作狀態可跨重啟保存 |
| 前端 | 原生 HTML + JavaScript（ES modules），不需打包 | 頁面少；不引入建置流程 |
| LLM | Gemini API 的 OpenAI 相容端點（httpx 呼叫） | 免費層 |
| Lint（專案規則，非需求驗證） | Python：ruff；JavaScript：Biome（以 npx 執行，不加 package.json） | 各語言主流工具 |
| 瀏覽器測試 | Playwright（Python，headless Chromium，鎖定版本） | 驗證實際執行的播放行為 |

版本鎖定與前置需求：

| 項目 | 原因 |
|------|------|
| PyTorch cu128 wheels | RTX 5060 Ti 為 Blackwell（sm_120），需要 CUDA 12.8 以上 |
| transformers<5 | transformers 5 與 deepmultilingualpunctuation 不相容（技術驗證時出錯） |
| av<17 | av 19 與 faster-whisper 1.2.1 的音訊讀取不相容（技術驗證時出錯） |
| 系統 ffmpeg | yt-dlp 修正 m4a 容器時使用（已安裝 6.1） |

## 3. 處理流程（迭代 1）

狀態機：`queued → downloading → transcribing → segmenting → ready`；任何階段出錯 → `failed`。

| 階段 | 做法 | 進度 |
|------|------|------|
| downloading | yt-dlp 只下載音訊，格式只用 `bestaudio[ext=m4a]`（無 m4a 即下載失敗；維持單一檔名與已驗證的 AAC 播放）、`noplaylist`，存成 `videos/<id>/audio.m4a`；取得標題 | 已下載位元組 / 總位元組 |
| transcribing | faster-whisper（§2 設定）；音訊長度取 faster-whisper 解碼得到的 `info.duration` | 最後一個 segment 結束時間 / 音訊長度 |
| segmenting | 標點還原（§3.1）→ 斷句與播放範圍（§3.2）→ 在同一個交易內寫入句子並把狀態設為 ready | 完成即 100% |

- 每個工作開始時載入模型，結束後釋放參考。
- yt-dlp 下載的 m4a 的 `moov` 在檔頭（已確認），瀏覽器可以邊下載邊播放和跳轉，不需要轉檔。
- 辨識結果沒有任何字 → `failed`（「沒有辨識到語音」）。
- 失敗時：記錄錯誤訊息，刪除該影片目錄（R21），狀態設為 `failed`，使用者可重試（A4）。
- 服務啟動時：
  - 進行中狀態（downloading / transcribing / segmenting）的工作 → 刪除該影片目錄、設為 `failed`（「服務中斷」），由使用者重試（避免造成當機的工作每次啟動都重跑）。
  - `ready` 但音訊檔不見 → 設為 `failed`（「檔案遺失」）。
  - `queued` 保持不變，照順序處理。
- 關掉瀏覽器不影響處理（A2）：處理在伺服器端執行，前端只是輪詢狀態。

### 3.1 標點還原（沿用技術驗證通過的做法，spikes/repunctuate.py）

1. 依序取出所有字；每個字去掉頭尾空白與尾端的 `. , ? ! : ;` 並轉小寫，作為模型輸入；去完變成空字串的字（純標點，例如 `%`）以佔位字 `x` 代替，維持一字對一字。
2. 以字串列表呼叫模型的 `predict()`（不是 `restore_punctuation()`），每個字得到一個標籤。
3. 輸出字 = 原字去掉尾端 `. , ? ! : ;` 後，若標籤是 `.` `,` `?` `:` 就接上該標點；其他標籤不接。
4. 不變式：輸出字數 = 輸入字數，每個字的 start/end 不變；違反即視為處理失敗。
5. 斷句依據是每個字的「標籤」是否為 `.` 或 `?`（不是看字串結尾）。

### 3.2 斷句與播放範圍（純函式，單元測試覆蓋）

1. 依序走訪每個字，標籤為 `.` 或 `?` 就結束一句；最後剩下的字自成一句。
2. 長度過短的句子合併：句子 `end − start < 0.1s` 時併入下一句（若是最後一句則併入上一句）。（處理 Whisper 產生的零長度字；測試影片在 3609.66s 有兩句長度為 0）
3. 句子文字 = 該句各字串接後去除頭尾空白；`start` = 第一個字開始；`end` = 最後一個字結束。
4. 播放範圍（R14）：
   - `clip_start = max(start − 0.5, 上一句 end)`；第一句為 `max(start − 0.5, 0)`
   - `clip_end = min(end + 0.2, 下一句 start)`；最後一句為 `min(end + 0.2, 音訊長度)`
   - 防禦性夾限：`clip_start ≤ start`、`clip_end ≥ end`（只在字的時間互相重疊時才有作用；測試影片沒有重疊）
5. 不變式：`0 ≤ clip_start < clip_end ≤ 音訊長度`，且各句 `start` 遞增。
6. 長句不切（R18）。

## 4. 資料儲存

```
data/                      （git ignore；測試時以 DATA_DIR 環境變數指到暫存目錄）
├── .lock                  單一服務鎖
├── app.db                 SQLite
├── settings.json          Gemini API key 與模型（以權限 0600 建立）
└── videos/<youtube_id>/
    └── audio.m4a
```

SQLite 資料表：

| 表 | 欄位 |
|----|------|
| videos | id（YouTube ID，主鍵）、url、title、duration、status、progress（0–100）、error、queued_at、last_opened_at |
| sentences | video_id、idx、start、end、clip_start、clip_end、text；主鍵 (video_id, idx) |
| translations | video_id、idx、text；主鍵 (video_id, idx)（重新翻譯即覆蓋） |

- 刪除影片時，sentences 與 translations 一併刪除（外鍵 `ON DELETE CASCADE`，每個連線都開 `foreign_keys`）。
- 每條執行緒各自開 SQLite 連線；WAL 模式讓背景寫入時仍可讀取。
- 取工作用原子操作：`UPDATE videos SET status='downloading' WHERE id=? AND status='queued'`，影響列數為 1 才開始處理；刪除也只對非處理中狀態執行，避免同時發生時互相干擾。
- 排隊順序依 `queued_at`；重試時更新 `queued_at`，排到最後。

## 5. API

所有 `{id}` 必須符合 `^[A-Za-z0-9_-]{11}$`，否則 400（防止路徑穿越，因為 id 會當作目錄名稱）。

| 方法 | 路徑 | 說明 |
|------|------|------|
| POST | /api/videos `{url}` | 解析 YouTube ID。不是 YouTube 網址 → 400。已存在且 ready → 回傳既有（A3）；已存在且 failed → 重新排隊（這就是「重試」）；已在處理/排隊 → 回傳目前狀態；否則新增並排隊 |
| GET | /api/videos | 清單：id、title、duration、status、progress、error、size_bytes、last_opened_at，加上總大小 |
| GET | /api/videos/{id} | 單一影片；ready 時附 sentences（含已存的譯文），並更新 last_opened_at |
| DELETE | /api/videos/{id} | 刪除資料與檔案；queued / ready / failed 可刪；處理中 → 409 |
| GET | /media/{id}/audio.m4a | 音訊檔，支援 Range（遠端跳轉播放需要） |
| GET / PUT | /api/settings | 讀：`{model, api_key_set}`（不回傳 key）；寫：`{api_key?, model?}`（迭代 2） |
| POST | /api/videos/{id}/sentences/{idx}/translate `{context_n}` | 翻譯一句（迭代 2）；錯誤碼見 §8 |

YouTube 網址支援：`youtube.com/watch?v=`、`youtu.be/`、`youtube.com/shorts/`、`youtube.com/live/`、`m.youtube.com`；帶 `list=` 時只取 `v`。

## 6. 快取管理（R21）

- 歷史清單每部影片顯示：標題、長度、狀態、佔用空間、最後開啟時間；最上方顯示總佔用空間。
- 每部影片有「刪除」按鈕（需確認）：刪 DB 資料（含譯文）與 `videos/<id>/` 目錄。
- 自動清理：
  - 工作失敗 → 立即刪除該影片目錄。
  - 服務啟動時：`videos/` 底下沒有對應 DB 資料的目錄（孤立資源）→ 刪除；中斷的工作與檔案遺失的處理見 §3。
- 不做自動過期刪除（D1）：清單依最後開啟時間排序、顯示大小，讓使用者判斷要刪什麼。
- 模型檔（約 5GB，在 `~/.cache/huggingface`）是所有影片共用的，不在清單管理；README 說明位置與移除方式。
- 空間參考：音訊約 60MB/小時。

## 7. 前端

單頁應用，hash 路由：`#/`（首頁）、`#/v/<id>`（播放頁）、`#/settings`（迭代 2）。

### 7.1 首頁
- 網址輸入框 + 「處理」。送出後若回應為 ready（處理過的網址），直接跳到 `#/v/<id>`（A3）。
- 歷史清單（§6），包含排隊/處理中的項目、進度與階段；有工作在處理時每 1 秒輪詢 `GET /api/videos`，沒有就停止輪詢。重新整理頁面後照樣看得到進度（A2）。
- 失敗項目顯示錯誤訊息 +「重試」（重新送出該網址）。

### 7.2 播放頁
- 用 `<audio>` 元素播放 `/media/<id>/audio.m4a`，**不顯示瀏覽器原生控制列**，改用自訂控制，讓播放狀態只由以下規則決定：
  `[▶ 播放 / ❚❚ 暫停] [上一句] [下一句]  目前時間/總長度  模式：單句停 / 單句重複 / 連續`
  （R22：播放與暫停為同一個切換按鈕；播放中或單句重複等待中顯示「❚❚ 暫停」，其餘顯示「▶ 播放」）
- 句子清單：時間、原文（迭代 2 加譯文與按鈕）。
- 「目前句」定義：連續模式中，目前句 = 滿足 `start[i] ≤ 目前播放時間` 的最後一個 i。例外：點擊（或上一句/下一句）跳到 `clip_start[i]` 後，在播到 `start[i]` 之前的句首前置區間內，目前句維持 i（避免高亮短暫跳回上一句；T5 實作時發現）。
- 播放控制邏輯：

| 操作/模式 | 行為 |
|-----------|------|
| 點擊句子 i | 目前句 = i，跳到 `clip_start[i]` 播放 |
| ▶ 播放（按鈕顯示播放時） | 單句停/單句重複：從 `clip_start[目前句]` 播放；連續：從目前位置繼續播放 |
| 單句停 | 播到 `clip_end[i]` 時暫停 |
| 單句重複 | 播到 `clip_end[i]` 時暫停 → 等 0.5 秒 → 跳回 `clip_start[i]` 再播；直到按暫停（R15） |
| 連續 | 不中途停；依「目前句」定義更新高亮，並捲動到可見範圍 |
| 上一句 / 下一句 | 目前句 ±1（在第一句/最後一句時維持不動），依目前模式播放 |
| ❚❚ 暫停（按鈕顯示暫停時） | 暫停並取消重複（即原「停止」） |
| 切換模式 | 立即套用新模式；取消等待中的重複 |

- 點擊其他句子、上一句/下一句、暫停、切換模式、離開頁面，都會取消等待中的 0.5 秒重複計時。
- 停止點偵測：頁面可見時用 `requestAnimationFrame`（約 16ms 檢查一次），另以 `timeupdate` 事件備援；播到音訊結尾（`ended` 事件）視同到達 `clip_end`。
- 已知限制（D3）：分頁在背景時，瀏覽器會降低計時頻率，停止點可能延遲約 0.25 秒，單句重複之間的 0.5 秒停頓也可能拉長到約 1 秒。驗收以分頁在前景為準。
- 3 小時約 1500 句，直接渲染即可。
- 控制列固定在頁面頂端，捲動句子清單時仍可操作。

### 7.3 畫面線框圖（取代需求文件 §7 的舊草圖）

首頁（迭代 1）：

```
+--------------------------------------------------------------------------------+
| media-transcript-aligner                                     [設定]（迭代 2）   |
+--------------------------------------------------------------------------------+
| YouTube 網址 [ https://www.youtube.com/watch?v=...                   ] [處理]  |
+--------------------------------------------------------------------------------+
| 歷史清單                                                總佔用空間：145 MB     |
| 標題                           長度     狀態                大小   最後開啟     |
| ------------------------------------------------------------------------------ |
| Anthropic Researcher: "Pre...  1:02:52  處理中：辨識 45%     58 MB  -            |
| Some Lecture                   -        排隊中               -      -    [刪除] |
| Podcast X                      -        失敗：下載失敗(...)  -      -    [重試][刪除] |
| Talk ABC                       1:30:00  完成                 87 MB  12/05 14:20 [刪除] |
+--------------------------------------------------------------------------------+
```

- 點擊「完成」的項目標題 → 進入播放頁。處理中的項目沒有刪除按鈕。
- 排序：排隊/處理中在最上面，其餘依最後開啟時間新到舊。

播放頁（迭代 1 沒有譯文列與上下文設定）：

```
+--------------------------------------------------------------------------------+
| ← 返回   Anthropic Researcher: "Pretty Much All Humans Will Become ..."        |
+--------------------------------------------------------------------------------+  <- 固定在頂端
| [❚❚ 暫停] [上一句] [下一句]                              00:15.8 / 1:02:52      |
| 模式：(•) 單句停   ( ) 單句重複   ( ) 連續          上下文句數 N：[3]（迭代 2）  |
+--------------------------------------------------------------------------------+
|   00:12.3  So today we're going to talk about AI safety.                       |
|            今天我們要來談 AI 安全。                          [重新翻譯]         |
| ▌ 00:15.8  It's a really common mistake.                     <- 目前句（高亮）  |
|            [翻譯]                                                              |
|   00:18.1  Let me show you why.                                                |
|            已達額度上限，稍後再試                            [翻譯]             |
|   ...                                                                          |
+--------------------------------------------------------------------------------+
```

- 點擊句子的時間或原文 → 從該句播放；超過 1 小時的時間顯示為 `1:02:52.3`。

設定頁（迭代 2）：

```
+--------------------------------------------------+
| ← 返回   設定                                    |
+--------------------------------------------------+
| Gemini API key  [                    ] 已設定     |
|                 （留空表示不變更）                |
| 模型            [ gemini-...-flash          ]    |
|                                        [儲存]    |
+--------------------------------------------------+
```

## 8. 翻譯（迭代 2）

- 端點：`POST https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`，Bearer = API key。測試時可用環境變數把 base URL 換成假的上游服務。
- 模型：設定頁的文字欄位。預設 `gemini-3.5-flash-lite`（T-T3 實測：約 0.6 秒回應，官方定位適合翻譯，有免費層）。`gemini-3.8-flash` 免費層實測需約 165 秒（降低思考強度也一樣），超過逾時。不提供思考強度設定，用模型預設值。
- 提示詞（A5，固定）：
  - system：專業譯者；把「目標句」翻成繁體中文（台灣用語）；上下文只用來理解；只輸出譯文。
  - user：`Context:` 第 `max(0, idx − N)` 到 `idx − 1` 句的原文（N 為畫面設定，預設 3，輸入限制 0–10）；`Target:` 第 idx 句。
- 逾時 30 秒。只有成功且內容非空才寫入 translations 並回傳。
- 錯誤對應：

| 情況 | 回應 | 畫面 |
|------|------|------|
| 未設定 API key | 400 `no_api_key` | 「請先到設定頁填入 API key」 |
| Gemini 回 429 | 429 `quota_exceeded` | 「已達額度上限，稍後再試」（Q20） |
| key 無效（Gemini 回 400 且內容含 `API_KEY_INVALID` 或 `API key not valid`，或 401/403；或 key 含非 ASCII 可見字元而無法送出） | 400 `invalid_api_key` | 「API key 無效」 |
| 逾時（30 秒） | 504 `llm_timeout` | 「翻譯逾時，請重試或改用較快的模型」 |
| 其他錯誤 / 空內容 | 502 `llm_error` | 「翻譯失敗，請重試」 |

- API key 只存在 `data/settings.json`（用 `os.open(..., 0o600)` 建立），API 回應與 log 都不包含 key（R20）。

## 9. 程式結構

```
pyproject.toml / uv.lock  依賴、ruff 設定、PyTorch cu128 index
biome.json                JavaScript lint 設定
scripts/run.sh            設定 PATH（deno）與 CUDA 函式庫路徑、啟動 uvicorn（127.0.0.1，port 可改）
app/
  main.py                 FastAPI app、路由、靜態檔、啟動流程（鎖、恢復、孤立掃描）
  config.py               路徑（DATA_DIR 可覆寫）、port
  db.py                   SQLite schema 與查詢
  youtube.py              網址解析、下載
  punctuation.py          標點還原（§3.1）
  sentences.py            斷句、播放範圍（§3.2，純函式）
  pipeline.py             組合處理流程
  worker.py               背景執行緒、狀態轉換、進度
  storage.py              空間計算、刪除、孤立資源掃描
  settings.py             設定檔讀寫（迭代 2）
  translate.py            提示詞、呼叫 Gemini、錯誤對應（迭代 2）
  static/                 index.html、app.js、style.css
tests/                    pytest；tests/e2e/ 為 Playwright；需要 GPU 的實跑測試以 marker 區分
README.md                 安裝、啟動、SSH/VS Code 轉送、yt-dlp 更新（uv lock --upgrade-package yt-dlp && uv sync）、模型快取位置
```

`spikes/` 保留作為技術驗證紀錄，不被 app 引用。

## 10. 驗證項目（只保留影響需求正確性的）

測試一律使用暫存的 DATA_DIR，不碰真實的 `data/`。

| ID | 驗證 | 對應需求 | 為什麼不能刪 |
|----|------|----------|--------------|
| T-S1 | 斷句與播放範圍單元測試：首句、末句、間隔 < 0.5s、間隔 0、沒有句尾標點、零長度句合併、空字列表、不變式 `clip_start < clip_end` | R6、R14、R18 | 核心規則，錯了每句都播錯 |
| T-S2 | 網址解析單元測試：各格式（含 `/live/`）、非 YouTube 拒絕、不合法 id 拒絕 | R3、R21 | 輸入邊界；不合法 id 會造成路徑穿越刪錯檔 |
| T-P1 | 用測試影片實跑處理流程（真 GPU、真模型）：標點還原前後字數與時間戳不變；句數 ±10%（實測 375–396 句，Whisper 每次結果略有差異）、句長中位數 ±0.5s、最後一句結束 ±1s（對照技術驗證 378 句 / 6.1s / 3764.1s）；全部句子滿足 §3.2 不變式；進度遞增 | R4、R6、R17 | 唯一能證明實際執行元件可用 |
| T-A1 | API 測試（假處理流程）：重複網址回傳既有；失敗後目錄被刪且可重試；重啟時中斷工作變 failed、ready 不受影響；刪除後子表為空且目錄已刪；可刪排隊中項目；處理中刪除回 409；啟動刪除孤立目錄；排隊依序一次一個 | A1、A3、A4、R21 | 狀態轉換錯誤會造成重跑、資料遺失或孤立檔案 |
| T-A2 | 音訊 Range 請求回 206 | R19 | 遠端瀏覽器在大檔中跳轉播放依賴它 |
| T-A3 | 透過 API 實跑測試影片到 ready，句數符合 T-P1 的容許範圍 | R4、R10 | 唯一能證明背景執行緒在服務內正確使用 GPU 流程 |
| T-E1 | Playwright（合成短音訊與固定句子，含間隔 0、< 0.5s、≥ 0.7s 與最後一句）：點擊句子從 clip_start 開始；單句停停在 clip_end 後 0.1s 內；單句重複間隔 0.5±0.15s、按暫停後不再播、播放/暫停按鈕狀態正確（R22）、等待中點其他句子會取消；連續模式跨句不停、高亮換句且在可見範圍；上一句/下一句；首頁送出已處理網址會跳到播放頁；重新整理後仍看得到處理進度 | R7、R8、R14、R15、R22、A2、A3 | 驗證真正執行的前端邏輯 |
| T-T1 | 翻譯測試（假的 Gemini 上游）：提示詞只含前 N 句與目標句（含 idx < N）；429 → quota_exceeded；400 API_KEY_INVALID → invalid_api_key；其他失敗回錯誤且不儲存；未設定 key → no_api_key；GET settings 不含 key；成功會儲存、重新翻譯會覆蓋 | R9、R16、R20、Q20 | 錯誤對應與儲存是需求明定的行為 |
| T-T2 | 前端翻譯（Playwright + 真後端 + 假上游）：按翻譯顯示譯文、重開頁面仍在、送出的 context_n 等於畫面設定、429 顯示「已達額度上限，稍後再試」 | R9、R16、Q20 | 驗證畫面與後端串接 |
| T-T3 | 使用者在設定頁填入自己的 key，透過遠端瀏覽器真實翻譯一句；另用一個假 key 真實呼叫，確認顯示「API key 無效」 | R12、R16、R19 | 驗證預設模型在免費層可用與真實錯誤格式 |
| T-C1 | `git check-ignore data/settings.json data/app.db data/videos` 皆被忽略 | R10、R20 | 需求明定存在被 ignore 的位置 |
| T-U1 | 使用者透過 SSH / VS Code 轉送實際操作迭代 1（在審查修正之後） | R5、R19 | 最終使用環境（真實 AAC、遠端播放） |

刪掉的驗證：GPU 閒置記憶體釋放（無需求）、settings.json 權限檢查（需求只要求被 ignore）、N 上限測試（非需求）、逾時單獨測試（併入「其他失敗」）、效能/壓力/併發/跨瀏覽器測試（單一使用者、未要求）。
3 小時影片：不另外實跑，依 V3（1 小時 260 秒、處理時間與長度成正比）推估約 13 分鐘。

## 11. 非功能面判斷

| 項目 | 判斷 |
|------|------|
| 擴展性 / 高併發 | 不需要（單一使用者） |
| 併發存取 | 背景執行緒與 API 同時讀寫 SQLite；WAL + 原子取工作 + 一次一個工作 |
| 效能 | 3 小時影片約 13–15 分鐘處理；前端 1500 句直接渲染 |
| 安全 | 只綁 127.0.0.1；id 格式驗證防路徑穿越；API key 不回傳、不記錄 |
| 外部服務失敗 | YouTube 下載失敗 → 顯示錯誤並可重試；Gemini 失敗 → §8 的對應表 |
| 外部依賴風險 | YouTube 常改版造成 yt-dlp 失效 → README 說明更新方式 |

## 12. 使用者決定

第 7 輪：D1–D3 使用者全部同意。
第 8 輪：使用者同意第 2 版修訂（自訂播放控制、重啟時中斷工作標為失敗、D3 補充、接受幻覺文字殘留、不保存 Whisper 原始逐字資料）；畫面線框圖（§7.3）待確認。

| ID | 項目 | 決定 |
|----|------|------|
| D1 | 快取管理採「手動刪除 + 自動清除失敗與孤立檔案」，不做自動過期刪除 | 同意 |
| D2 | 額外安裝：deno（約 100MB，裝在使用者目錄）、Playwright Chromium（約 150MB，只用於測試） | 同意 |
| D3 | 背景分頁時停止點可能延遲約 0.25 秒；單句重複的 0.5 秒停頓也可能拉長到約 1 秒 | 同意 |

## 13. 審查紀錄

- 第 1 版 → 第 2 版：依 review-agent-fable 審查修訂，採納清單見 docs/tasks/20261206-1437-media-transcript-aligner-tasks.md 的「審查處理」一節。
