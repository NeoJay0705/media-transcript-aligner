# Tasks：mobile-home-screen

設計：docs/design/20261218-1635-mobile-home-screen-design.md

| ID | 內容 | 驗收 | commit |
|----|------|------|--------|
| T1 | 圖示 PNG、manifest、index.html head、safe-area 與手機 CSS、e2e 測試（V1、V2） | V1、V2、V3 通過；桌面版截圖與改前一致；main agent 看 390px 截圖 | feat: home-screen web app support and phone layout |
| T2 | README Tailscale 與加入主畫面說明 | 內容符合設計 §1；不含主機名、IP、使用者名稱 | docs: iPhone access via Tailscale |
| T3 | review（review-agent-gemini 輪替） | 實作與需求一致 | 依結果修正 |
| T4 | 使用者 `sudo tailscale serve --bg http://127.0.0.1:8000`，iPhone 實機 V4 | V4 全部通過 | docs: 標記 V4 通過 |

## 結果

- T1、T2、T3 完成（T3 review 4 項修正：R1）。
- T4：V4 使用者實機通過；`tailscale serve` 尚未設定（使用者自行決定何時執行）。
