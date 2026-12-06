# 設計：word-highlight

狀態：設計已確認（使用者同意 DW1–DW4）
需求：docs/requirements/20261206-1916-word-highlight.md（W1–W6）
現況：app/pipeline.py（Whisper 逐字時間 → 標點 → build_sentences，逐字時間在此之後丟掉）、app/sentences.py、app/db.py（sentences 表）、app/worker.py（寫入 sentences）、app/main.py（GET /api/videos/{id}）、app/static/player.js（requestAnimationFrame 迴圈、目前句 `.current`）

## 1. 資料

- sentences 表新增欄位 `words TEXT`（JSON），內容為該句每個字 `[文字, 開始, 結束]` 的陣列，時間單位秒、四捨五入到 0.001。
  - 文字保留 Whisper 的前導空白；所有字的文字串接後去頭尾空白 = 句子的 `text`（build_sentences 本來就這樣組句子）。
- 舊資料庫啟動時用 `ALTER TABLE sentences ADD COLUMN words TEXT` 補欄位（欄位不存在時才做）；舊影片的 words 為 NULL → 只有整句醒目（W3）。
- 大小：1 小時約 8400 字，JSON 約 0.3 MB；3 小時約 1 MB，隨 GET 影片一次傳給瀏覽器，透過本機轉送可接受。

## 2. 時間處理

| 處理 | 位置 | 規則 |
|------|------|------|
| 擠在同一點的字（W5） | 後端，建句子時（app/sentences.py 純函式） | 句內連續長度 < 0.02 秒的字為一組 R；P = 前一個有長度的字、N = 後一個有長度的字（同一句內）；區間 [P.end, N.start]（沒有 P/N 時用 R 自己的時間）；區間 < 0.08 秒 × 字數時，先把 P 併入（從 P.start 開始），仍不夠再把 N 併入（到 N.end 結束）；依每個字的英數字元數（至少 1）按比例切分，連續不重疊。與試聽頁 spikes/word_highlight.py 的做法相同 |
| 醒目延後 0.4 秒（W6） | 前端常數 | 醒目判斷用 `t = audio.currentTime − 0.4`；資料庫存 Whisper 原始時間（只做 W5 調整），之後若要調整數值不必重新處理影片 |

W5 只改 words 的時間，不改句子的 start/end/clip 範圍（播放規則 R14 不變）。

## 3. 前端醒目規則

- 有 words 的句子，`.text` 內每個字是一個 `<span class="w">`，字前的空白放在 span 外；整段仍在 `.text` 裡，所以點字一樣從該句開始播放。
- 每個畫面更新（既有的 requestAnimationFrame 迴圈與 timeupdate）計算 `t = currentTime − 0.4`，找出 `start ≤ t < end` 的字，加上 `.word-now`，其他字移除（W1：同時最多一個字，空檔不亮）。
- 搜尋範圍：
  - 單句停／單句重複：只找目前這句。（播放從 clip_start 開始，延後 0.4 秒後的時間可能落在上一句的最後一個字，但那段聲音其實沒有播，所以不能亮。）
  - 連續：找目前這句與上一句。（換句時上一句最後一個字的聲音還在 0.4 秒內，應該繼續亮完。）
- 只亮「這次播放中有播到開頭」的字：每次開始播放或跳轉時記下起點 playOrigin，字的開始時間需 ≥ playOrigin − 0.05 秒（審查 R2 補充：連續模式點擊某句時，上一句最後一個字的聲音沒有播，不能亮；暫停後在字中間繼續時，該字不亮，從下一個字開始）。
- 暫停、播完、離開頁面時清除醒目。
- 樣式：`.word-now` 用明顯的背景色與圓角，不用粗體（粗體會改變字寬，造成整句跳動）；目前句整列的醒目不變。

## 4. 畫面

```
| 13:14  People are trying to like [steal] your universe away from you |  ← 目前句（整列醒目）
|        感覺有人要把你的世界給偷走一樣。                    [重新翻譯] |
```

`[steal]` = 正在唸的字。

## 5. 程式變更

| 檔案 | 變更 |
|------|------|
| app/sentences.py | Sentence 加 `words`；新增 W5 純函式；build_sentences 套用 |
| app/db.py | SCHEMA 加 words 欄位；init_schema 對舊表補欄位 |
| app/worker.py | 寫入 words JSON |
| app/main.py | GET 影片的每句加 `words`（陣列或 null） |
| app/static/player.js、style.css | §3 |
| tests/test_sentences.py、tests/test_api.py、tests/e2e（播放頁）、tests/test_pipeline_gpu.py | 依 §6 |

## 6. 驗證項目

| ID | 驗證 | 對應需求 | 為什麼不能刪 |
|----|------|----------|--------------|
| T-W1 | 單元測試：W5 函式（單一組、P/N 併入、沒有 P 或 N、按字元數比例、結果連續且不遞減、沒擠在一起的字不變）；build_sentences 的 words 串接後等於 text | W5、W3 | 錯了會亮錯字或亮不出來 |
| T-W2 | API 測試：處理完的影片每句有 words；沒有 words 欄位的舊資料庫啟動後補上欄位，舊句子回傳 null | W3 | 舊資料庫升級失敗會讓服務起不來 |
| T-W3 | Playwright（合成音訊 + 固定逐字時間）：播放中同時最多一個字醒目，且是 `currentTime − 0.4` 所在的字；空檔不亮；暫停後不亮；三種模式都會亮；單句模式不亮上一句的字；點字會從該句開始播放；沒有 words 的句子照舊顯示 | W1、W2、W6、W3 | 驗證真正執行的前端邏輯 |
| T-W4 | GPU 實跑（擴充既有 T-P1）：每句 words 串接 = text、時間不遞減，W5 之後長度 < 0.02 秒的字比原始少 | W3、W5 | 唯一能證明真實流程產生逐字資料 |
| T-W5 | 使用者試聽：刪除並重新處理 OPZCQk8jF-I，在 app 裡播放確認醒目可接受 | W4 | 最終使用環境 |

刪掉的驗證：醒目精度的數值檢查（W4 已由使用者試聽接受，不再設數值標準）；大影片前端效能（每幀只搜尋 1–2 句，最長句 138 字）。

## 7. 非功能面

單一使用者。每幀只在目前句（連續模式加上一句）線性搜尋，負擔可忽略。資料庫變更只新增可為 NULL 的欄位，不影響既有資料。

## 8. 待使用者確認

| ID | 項目 | 建議 |
|----|------|------|
| DW1 | 0.4 秒延後放在前端常數，資料庫存原始時間 | 同意 |
| DW2 | 連續模式換句時，上一句最後一個字可以亮完（此時上一句不是目前句） | 同意 |
| DW3 | T-W5 由 main agent 刪除並重新處理 OPZCQk8jF-I（會刪掉這部影片已存的 2 句譯文，約 5 分鐘 GPU） | 同意 |
| DW4 | 實作後 main agent 重新啟動使用者在 8000 埠執行的服務 | 同意 |
