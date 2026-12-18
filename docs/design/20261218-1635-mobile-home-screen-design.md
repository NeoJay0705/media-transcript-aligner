# 設計：mobile-home-screen

狀態：已完成（V1–V4 通過）
需求：docs/requirements/20261218-1635-mobile-home-screen.md

## 1. 連線（M1、M5）

```
iPhone (Tailscale) ──HTTPS──> tailscale serve (<host>.<tailnet>.ts.net:443) ──HTTP──> 127.0.0.1:8000
```

- 用 `tailscale serve --bg http://127.0.0.1:8000`：Tailscale 自動發 HTTPS 憑證並續期，設定在主機重開機後保留；只有 tailnet 內裝置能連。
- 需要 sudo（或先 `sudo tailscale set --operator=$USER`），由使用者執行一次。
- 程式碼不變（仍綁 127.0.0.1）。README「Remote use」新增 Tailscale 小節。
- 主機上現有的手動 socat 轉送（不在 repo）在使用者改用 tailscale serve 並確認可用後可停掉；不在此設計內處理。

## 2. 加入主畫面（M2、M4）

- 新檔 `app/static/manifest.webmanifest`：`name`、`short_name`（"MTA"）、`start_url: "/"`、`scope: "/"`、`display: "standalone"`、`background_color`、`theme_color`、icons 192 / 512。
- 新檔 `app/static/icons/icon-180.png`、`icon-192.png`、`icon-512.png`：純色底（#2457c5）加白字 "MTA"，不透明（iOS 會把透明部分變黑）。
- `app/static/index.html` 的 `<head>` 新增：
  - `viewport` 加 `viewport-fit=cover`
  - `<link rel="manifest" href="/static/manifest.webmanifest">`
  - `<link rel="apple-touch-icon" href="/static/icons/icon-180.png">`
  - `<meta name="apple-mobile-web-app-capable" content="yes">`、`<meta name="mobile-web-app-capable" content="yes">`
  - `<meta name="apple-mobile-web-app-title" content="MTA">`
  - `<meta name="apple-mobile-web-app-status-bar-style" content="default">`
  - `<meta name="theme-color" content="#ffffff">`
- `style.css`：`.topbar`、`.player-bar`、`.page`、`.sentences` 的左右／上／下 padding 用 `max(原值, env(safe-area-inset-*))`，讓瀏海與底部橫條不遮內容；`viewport-fit=cover` 下沒有安全區的裝置 env() 為 0，外觀不變。
- 不做 service worker（不需離線；iOS 加入主畫面不需要它）。

## 3. 手機版面（M3）

只加一段 `@media (max-width: 600px)`，桌面外觀不變：

```
首頁 (390px)                     播放頁 (390px)
+---------------------------+    +---------------------------+
| media-transcript-al… 設定 |    | ← 返回  Title...          |
| [ URL ............ ][送出]|    | [▶播放][上一句][下一句]    |
| 歷史清單   總佔用：1.2 GB |    |               00:12/10:00 |
| 標題      長度 狀態  [..] |    | 模式：○單句停 ○重複 ○連續 |
| Title...  10:00 完成 [刪] |    | 上下文句數 N：[3]         |
+---------------------------+    +---------------------------+
                                 | 00:01 sentence ...        |
```

- 首頁歷史表格隱藏「大小」「最後開啟」兩欄（總佔用仍顯示）；其餘欄位文字可換行。
- 按鈕 `min-height: 40px`；播放列 `.controls` 可換行。
- 設定頁表單改成單欄（label 在上、輸入在下）。
- 頁面左右 padding 縮為 12px。
- 播放列高度變高時，目前句子捲動位置已依 `bar.offsetHeight` 計算（player.js setCurrent），不需改。
- 輸入框字級維持 16px（iOS 小於 16px 會在聚焦時自動放大）。

## 4. 驗證

| ID | 驗證 | 為什麼保留 |
|----|------|------------|
| V1 | e2e：iPhone 尺寸視窗（390×844）開首頁、播放頁、設定頁，頁面寬度不超過視窗（無左右捲動），播放按鈕高度 ≥ 40px | M3 的直接判準；沒有它無法知道版面是否可用 |
| V2 | e2e：`/static/manifest.webmanifest` 回 200 且 `display` 為 `standalone`；三個圖示回 200 且 PNG 尺寸正確；首頁 HTML 含 manifest 與 apple-touch-icon 連結 | M2 的必要條件，可自動檢查 |
| V3 | 既有 e2e 與單元測試全過（GPU 測試除外） | 桌面外觀與播放行為不可被改壞 |
| V4 | 使用者在 iPhone 實機：加入主畫面 → 名稱與圖示正確 → 開啟無 Safari 介面 → 內容不被瀏海遮住 → 播一句會停 | 只有實機能證明 standalone 與安全區；模擬器無法 |

## 5. 問答紀錄

- 第 1 輪：使用者同意。
- 驗收：V1–V3 自動測試通過；review 無 blocker（4 項修正已併入）；V4 使用者 iPhone 實機通過。V4 時連線仍為主機上既有的手動 HTTPS 轉送（:8000），`tailscale serve` 尚未設定，改用時需在 iPhone 重新加入主畫面。
