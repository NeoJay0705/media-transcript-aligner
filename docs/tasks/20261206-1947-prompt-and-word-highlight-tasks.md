# Tasks：translation-prompt-editing、word-highlight

狀態：進行中
設計：docs/design/20261206-1947-translation-prompt-editing-design.md、docs/design/20261206-1947-word-highlight-design.md

依序執行；每個 task 驗收通過後才開始下一個，並各自 commit（commit 前做資安檢查）。

## 迭代 A：translation-prompt-editing

| Task | 內容 | 驗收 |
|------|------|------|
| A1 | 後端：translate.py 預設提示詞與 build_messages、settings.py translation_prompt、main.py settings API 與前後文；更新 tests/test_translate.py | T-PE1 通過；既有測試全過；ruff 通過 |
| A2 | 前端：設定頁提示詞文字框與恢復預設、播放頁上下文標籤；e2e 測試 | T-PE2 通過；既有 e2e 全過；biome 通過 |
| A3 | 實際翻譯第 5、76、84 句（使用者的 key，透過重新啟動後的服務） | T-PE3：main agent 檢查譯文並回報使用者 |

## 迭代 B：word-highlight

| Task | 內容 | 驗收 |
|------|------|------|
| B1 | 後端：sentences.py W5 與 words、db.py 欄位與升級、worker.py、main.py；單元與 API 測試 | T-W1、T-W2 通過；既有測試全過；ruff 通過 |
| B2 | 前端：player.js 逐字醒目、style.css；e2e 測試 | T-W3 通過；既有 e2e 全過；biome 通過 |
| B3 | GPU 測試擴充並實跑；重新啟動服務，刪除並重新處理 OPZCQk8jF-I | T-W4 通過；影片回到 ready 且每句有 words |
| B4 | 使用者試聽 | T-W5 |

## 收尾

| Task | 內容 |
|------|------|
| R1 | review-agent-neon 審查兩個迭代（實作與需求一致） |
| R2 | 依審查結果修正、重跑相關驗證 |
