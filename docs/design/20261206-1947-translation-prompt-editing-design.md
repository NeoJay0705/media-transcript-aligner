# 設計：translation-prompt-editing

狀態：設計已確認（使用者同意 DP1–DP3）
需求：docs/requirements/20261206-1916-translation-prompt-editing.md（P1–P7）
現況：app/translate.py（固定 SYSTEM_PROMPT、build_messages）、app/settings.py（settings.json：api_key、model）、app/main.py（GET/PUT /api/settings、POST translate）、app/static/settings.js、app/static/player.js（上下文句數 N）

## 1. 資料

settings.json 新增欄位 `translation_prompt`：

| 值 | 意義 |
|----|------|
| 不存在或 null | 使用預設提示詞 |
| 非空字串 | 使用者自訂的 system 指令 |

- 儲存時若內容（去掉頭尾空白後）是空字串或等於預設提示詞，就存成 null。這樣使用者沒改過的人，日後預設提示詞更新時會自動套用新版。
- 既有的 api_key、model 讀寫規則不變。

## 2. API

| 方法 | 路徑 | 變更 |
|------|------|------|
| GET | /api/settings | 回傳 `{model, api_key_set, translation_prompt, default_translation_prompt}`；`translation_prompt` 是目前實際使用的文字（未自訂時等於預設） |
| PUT | /api/settings | 新增選填欄位 `translation_prompt`：沒帶（null）→ 不變更；空字串或等於預設 → 恢復預設；其他 → 儲存 |
| POST | /api/videos/{id}/sentences/{idx}/translate `{context_n}` | `context_n` 意義改為「前後各 N 句」；system 訊息改用 settings 的提示詞 |

## 3. 提示詞

送出的訊息（格式固定，P4）：

```
[system]  使用者自訂提示詞，或預設提示詞
[user]
PREVIOUS CONTEXT:
<第 max(0, idx−N) 到 idx−1 句，以換行分隔；沒有時為 (none)>

TARGET:
<第 idx 句>

FOLLOWING CONTEXT:
<第 idx+1 到 min(最後一句, idx+N) 句；沒有時為 (none)>
```

預設提示詞（P6；依 A/B 的 V2 版本修改三處：不列中文反例、「訪談」改為一般口語影片、口頭禪說明改寫——A3 發現原寫法 `filler words (like, ...)` 讓模型寫出「簡 著」之類的斷字亂碼，改寫後大幅降低但未根除，使用者同意以「重新翻譯」處理偶發情況）：

> You are a professional subtitle translator. Translate the TARGET sentence from the transcript of an English spoken video (such as an interview, talk or lecture) into Traditional Chinese as used in Taiwan (繁體中文，台灣用語). The text is an automatic speech-recognition transcript: it contains filler words (for example "like" used as a filler, "you know", "I mean"), false starts and repetitions, and its punctuation and sentence boundaries may be wrong. Translate the meaning into natural, fluent spoken Taiwanese Mandarin, as a skilled subtitle translator would. Omit filler words and false starts, and avoid stiff word-by-word translationese. Use the PREVIOUS CONTEXT and FOLLOWING CONTEXT to work out who or what vague words such as people, they, it or this refer to. Translate metaphors and idioms with a natural Chinese expression that keeps the speaker's meaning. Use the context only to understand the meaning; do not translate it. Output only the translation of the TARGET sentence, with no quotes, notes, or explanations.

## 4. 畫面

設定頁（在「模型」下方新增）：

```
+--------------------------------------------------+
| ← 返回   設定                                     |
| Gemini API key  [••••••••        ] 已設定         |
|                 （留空表示不變更）                |
| 模型            [ gemini-3.5-flash-lite     ]    |
| 翻譯提示詞                                        |
| +----------------------------------------------+ |
| | You are a professional subtitle translator...| |
| |                                              | |
| +----------------------------------------------+ |
|  （只影響之後的翻譯；已翻好的句子按「重新翻譯」）  |
|                          [恢復預設]  [儲存]      |
+--------------------------------------------------+
```

- 「恢復預設」只把文字框換成預設內容，按「儲存」才生效（避免誤按就覆蓋）。
- 播放頁的標籤改為「上下文句數 N（前後各 N 句）：」，數值規則不變（0–10，預設 3）。

## 5. 程式變更

| 檔案 | 變更 |
|------|------|
| app/translate.py | `DEFAULT_PROMPT` 改為 §3 文字；`build_messages(system_prompt, previous, target, following)` |
| app/settings.py | Settings 加 `translation_prompt: str | None`；load/save 依 §1 |
| app/main.py | GET/PUT settings 依 §2；translate 取前後各 N 句並用 settings 的提示詞 |
| app/static/settings.js | 提示詞文字框、恢復預設按鈕 |
| app/static/player.js | 上下文標籤文字 |
| tests/test_translate.py、tests/e2e/test_translate_ui.py | 依 §6 |

## 6. 驗證項目

| ID | 驗證 | 對應需求 | 為什麼不能刪 |
|----|------|----------|--------------|
| T-PE1 | API 測試（假上游）：user 訊息為 §3 格式；前後文在開頭與結尾正確截斷、N=0 時兩邊都是 (none)；未自訂時 system = 預設；PUT 自訂後 system = 自訂內容；PUT 空字串或預設內容後回到預設且 settings.json 存 null；PUT 只帶 api_key/model 時提示詞不變；GET 回傳兩個提示詞欄位 | P1–P4、P6 | 送給模型的內容就是這個需求本身 |
| T-PE2 | Playwright：設定頁顯示目前提示詞；修改並儲存後，翻譯請求的 system 訊息等於新內容；「恢復預設」填回預設文字且未儲存前不生效；重新整理後仍是儲存的內容 | P1、P5 | 驗證畫面與後端串接 |
| T-PE3 | 實際呼叫（使用者的 key）：透過 API 翻譯測試影片第 5、76、84 句，main agent 檢查沒有亂碼、口頭禪與翻譯腔；結果給使用者看 | P6 | 唯一能確認新預設提示詞真的改善譯文 |

刪掉的驗證：提示詞長度上限（非需求，單一使用者自己輸入）；並行儲存設定（既有 settings_lock 已處理，非本需求範圍）。

## 7. 非功能面

單一使用者、設定檔很小、沒有併發或效能問題。前後文從 3 句變成最多 6 句，請求變大一點，對免費層額度影響可忽略（額度以請求數為主）。

## 8. 待使用者確認

| ID | 項目 | 建議 |
|----|------|------|
| DP1 | 清空文字框或內容等於預設時，視為「使用預設」 | 同意 |
| DP2 | 「恢復預設」只填回文字，按儲存才生效 | 同意 |
| DP3 | 預設提示詞改成「一般口語影片」而不是「訪談」 | 同意 |
