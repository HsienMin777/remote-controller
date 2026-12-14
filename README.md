# Remote Controller — 用手機遙控電腦

![CI](https://github.com/HsienMin777/remote-controller/actions/workflows/ci.yml/badge.svg)

在電腦上啟動伺服器，手機瀏覽器掃描 QR code 即可把手機變成**觸控板、鍵盤、多媒體與簡報遙控器**。不需要安裝 App，可「加入主畫面」以全螢幕方式使用（PWA）。

![配對、觸控板、鍵盤與系統分頁](docs/screenshots.jpg)

## 功能

| 分頁 | 功能 |
| --- | --- |
| 觸控板 | 單指移動、點一下＝左鍵、**雙指點＝右鍵**、**雙指滑動＝捲動**、**長按後移動＝拖曳**；滑鼠加速曲線（慢滑精準、快滑跨螢幕）、靈敏度與自然捲動可調 |
| 鍵盤 | 手機輸入文字送到電腦目前游標位置（**支援中文**，透過剪貼簿貼上並還原原本的剪貼簿內容）；Esc / Tab / 方向鍵 / 複製貼上 / 切換視窗等快捷鍵 |
| 媒體 | 播放 / 暫停、上下一首、音量；簡報上一頁 / 下一頁 / 開始放映 |
| 系統 | 在電腦開啟網址、鎖定螢幕、**60 秒延遲關機（可取消）**、中央社即時新聞（點標題在電腦開啟），可選擇推播到 LINE |

## 安全設計

遠端控制電腦等同於把滑鼠鍵盤交給別人，因此預設就是安全的：

- **配對碼驗證**：每次啟動產生一次性 6 位數配對碼（終端機顯示 QR code，掃描即自動配對）。配對後取得 session token，所有 HTTP API 與 WebSocket 連線都必須帶 token，未驗證的 WebSocket 連線在握手階段就被拒絕
- **防暴力破解**：同一 IP 連續輸錯 5 次鎖定 5 分鐘；配對碼以 `hmac.compare_digest` 比對避免時序攻擊
- **白名單指令**：手機只能送出預先定義的指令與按鍵組合（不能送任意按鍵或系統指令）；所有數值都經過型別與範圍檢查（拒絕 NaN、布林、字串）
- **網址限制**：只允許開啟 `http(s)` 網址，`javascript:`、`file:`、`data:` 等一律拒絕
- **危險操作需要確認**：關機必須帶 `confirm: true` 且延遲 30~3600 秒、可隨時取消
- **斷線保護**：手機斷線時自動放開拖曳中的滑鼠按鍵
- 一鍵登出所有裝置並更換配對碼；回應加上 `X-Frame-Options`、`nosniff`、`no-referrer`（避免配對碼經由 Referer 外洩）等安全標頭

## 安裝與啟動

```bash
pip install -r requirements.txt
python -m remote_controller              # 預設 0.0.0.0:5000
python -m remote_controller --port 8080
python -m remote_controller --dry-run    # 只記錄指令、不實際操作滑鼠鍵盤（展示 / 開發用）
python -m remote_controller --line       # 啟動時把配對連結推播到 LINE（需設定 .env）
```

手機與電腦需在同一個區網。啟動後終端機會顯示網址、配對碼與 QR code。

選用的 LINE 推播：複製 `.env.example` 為 `.env` 並填入 `LINE_CHANNEL_ACCESS_TOKEN`、`LINE_USER_ID`。

## 架構

```
remote_controller/
├── server.py      # Flask + Flask-SocketIO：REST API（配對、狀態、新聞）與 WebSocket 指令通道、CLI
├── auth.py        # 配對碼、session token、失敗次數鎖定
├── commands.py    # 指令驗證與分派、滑鼠加速曲線、按鍵白名單
├── backend.py     # 唯一操作真實滑鼠鍵盤 / 作業系統的地方（PyAutoGUI），測試時換成 RecordingBackend
├── news.py        # 中央社即時新聞解析（含快取）與 LINE 推播
└── static/        # 手機網頁：index.html / app.js / style.css / PWA manifest
tests/
└── test_server.py # 驗證、鎖定、WebSocket 拒絕未授權連線、指令驗證、網址白名單、新聞解析
```

```mermaid
sequenceDiagram
    participant Phone as 手機瀏覽器
    participant Server as Flask / Socket.IO
    participant Auth as PairingAuth
    participant Cmd as CommandHandler
    participant OS as PyAutoGUI
    Phone->>Server: POST /api/pair {code}
    Server->>Auth: 比對配對碼 / 檢查鎖定
    Auth-->>Phone: session token
    Phone->>Server: WebSocket connect (auth: token)
    Phone->>Server: cmd {move, dx, dy}
    Server->>Cmd: 驗證型別 / 範圍 / 白名單
    Cmd->>OS: moveRel(加速後位移)
    Server-->>Phone: ack {ok}
```

效能：觸控事件在前端以 `requestAnimationFrame` 合併成每個畫面一次傳送，並關閉 `pyautogui.PAUSE`，避免事件堆積造成延遲；WebSocket 無法連線時自動改用 HTTP 備援。

## 測試

測試以 `RecordingBackend` 取代真實滑鼠鍵盤，不需要螢幕，GitHub Actions 會在 Ubuntu 與 Windows 上執行。

```bash
pip install -r requirements-dev.txt
pytest -q
```

## 版本紀錄

- **v2.0**：整合原本的 `app.py`（控制台）與 `Socket_mouse.py`（WebSocket 觸控板）為單一套件；加入配對碼驗證與防暴力破解；新增手勢（右鍵、捲動、拖曳）、文字輸入、多媒體 / 簡報鍵、鎖定螢幕與可取消的延遲關機；移除以按鍵模擬操作 ChatGPT 網頁的不穩定功能（改用「手機打字送到電腦」）；加入測試與 CI
- **v1.0**：Flask 觸控滑鼠與 LINE 新聞推播原型
