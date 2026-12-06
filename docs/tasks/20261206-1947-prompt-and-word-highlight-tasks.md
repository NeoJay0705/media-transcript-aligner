# Tasks：translation-prompt-editing、word-highlight

狀態：全部完成（A1–A3、B1–B4、R1–R2）
設計：docs/design/20261206-1947-translation-prompt-editing-design.md、docs/design/20261206-1947-word-highlight-design.md

依序執行；每個 task 驗收通過後才開始下一個，並各自 commit（commit 前做資安檢查）。

## 迭代 A：translation-prompt-editing

| Task | 內容 | 驗收 |
|------|------|------|
| A1 | 後端：translate.py 預設提示詞與 build_messages、settings.py translation_prompt、main.py settings API 與前後文；更新 tests/test_translate.py | T-PE1 通過；既有測試全過；ruff 通過 |
| A2 | 前端：設定頁提示詞文字框與恢復預設、播放頁上下文標籤；e2e 測試 | T-PE2 通過；既有 e2e 全過；biome 通過 |
| A3 | 實際翻譯第 5、76、84 句（使用者的 key，透過重新啟動後的服務） | T-PE3：main agent 檢查譯文並回報使用者 |

進度：A1 完成（5a3c87a）；A2 完成（a3532aa，含「載入失敗時儲存會清掉自訂提示詞」的修正）。
A3 未通過：第 76 句出現亂碼「人們簡 著在奪走你的世界」（模型寫到「簡直」中途斷掉）。
- 診斷（spikes/prompt_glitch.py、spikes/p2_eval.py）：第 76 句用目前預設提示詞 5/6 出錯，temperature 0 仍 4/6；舊提示詞 0/6；把口頭禪說明改寫成 `for example "like" used as a filler` 後第 76 句 0/9，但 8 句 × 3 次中第 3 句出現 1 次同類亂碼（1/24）。
- 結論：亂碼與新提示詞的「省略口頭禪 like」指示有關，改寫能大幅降低但無法根除；屬於 gemini-3.5-flash-lite 的生成缺陷。使用者選擇方案 1：採用改寫版（for example "like" used as a filler），偶發亂碼以「重新翻譯」處理。A3 通過：第 5、76、84 句無亂碼。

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

## 進度紀錄（迭代 B 與收尾）

- B1 805f3f6（e2e 輔助程式改用具名欄位 INSERT）；B2 78c80e8；B3 e280b07（GPU 測試通過：擠在一起的字 207 → 61；影片已重新處理，383 句皆有逐字資料，剩 29/8153 字仍很短）。
- R1 review-agent-neon：無 blocker。R2 修正：連續模式點擊時上一句的字不再亮（playOrigin 規則）、設定頁回應格式異常時不改提示詞狀態、spread_collapsed 防時間倒序、測試改為檢查不重疊；粗體不採用（記入設計 §3）；P7 流程與連續模式播完的測試不補（已被其他測試或程式路徑涵蓋）。
- B4 使用者試聽 OPZCQk8jF-I：逐字醒目與聲音對得上，可接受（T-W5 通過）。
