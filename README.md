# Remote Controller — 手機遠端遙控電腦

用手機瀏覽器遠端遙控電腦的 Flask 工具：把手機變成電腦的觸控板，並提供一鍵關閉視窗、開啟網頁、LINE Bot 推播新聞等自動化功能。

![Remote Controller](docs/cover.jpg)

## 專案簡介

這個 repo 有兩個獨立的實作，功能範圍不同：

- **`Socket_mouse.py`**：專注於觸控滑鼠，透過 WebSocket（Flask-SocketIO）即時傳送滑鼠移動與點擊，延遲低，是主要使用的版本。
- **`app.py`**：功能更完整的遠端控制台，除了滑鼠（HTTP 輪詢版）之外，還有遠端關閉視窗、開啟 Google、透過 LINE Bot 推播新聞、詢問 ChatGPT 等功能。

## 技術重點

- **跨端效能調優**：`pyautogui` 預設每次呼叫後會 `sleep(PAUSE=0.1)`，而手機 `touchmove` 的觸發頻率遠高於此，會造成事件堆積、越滑越卡。解法是兩端同時優化：後端將 `pyautogui.PAUSE` 設為 `0`，前端以 `requestAnimationFrame` 合併同一畫面內的多次 `touchmove` 再送出，大幅改善延遲。
- **系統自動化**：以 PyAutoGUI、PyGetWindow 實作 OS 層級的按鍵與視窗控制，例如批次關閉視窗（Alt+F4）。
- **LINE Bot 串接**：伺服器啟動時自動把控制台網址推播到手機；也能一鍵爬取中央社即時新聞並透過 LINE 傳送。
- **機密管理**：LINE Channel Access Token 與 User ID 透過環境變數（`.env`）讀取，不寫在程式碼中。

## 專案結構

```
.
├── Socket_mouse.py    # 手機觸控板 → WebSocket → 電腦滑鼠（主要版本）
├── app.py             # 完整版遠端控制台：關閉視窗 / 開網頁 / LINE 推播新聞 / 滑鼠 / 詢問 ChatGPT
├── .env.example       # LINE 機密資訊範本，複製為 .env 並填入實際值
├── docs/              # README 圖片
└── .gitignore         # 排除 __pycache__ 與 .env
```

## 環境需求

```bash
# Socket_mouse.py 所需
pip install flask flask-socketio pyautogui eventlet

# app.py 額外需要
pip install line-bot-sdk beautifulsoup4 requests pygetwindow python-dotenv
```

### 設定 LINE 機密資訊（僅 app.py 需要）

```bash
cp .env.example .env
# 編輯 .env，填入實際的 LINE_CHANNEL_ACCESS_TOKEN、LINE_USER_ID
```

`.env` 已加進 `.gitignore`，不會被提交進版控。

## 使用方式

### 1. 手機遠端滑鼠（Socket_mouse.py）

```bash
python Socket_mouse.py
```

伺服器啟動於 `0.0.0.0:5000`。手機與電腦需在同一區網下，用手機瀏覽器開啟電腦的區網 IP，即可在觸控板區域滑動控制滑鼠、點擊。

### 2. 完整版遠端控制台（app.py）

```bash
python app.py
```

伺服器啟動後會將控制台網址透過 LINE Bot 推播給你（手機與電腦需在同一區網下）。網頁上的按鈕功能：

- **Turn off**：逐一關閉視窗（Alt+F4），保留標題含 `Server_IP` 的視窗。
- **Open Google**：用系統預設瀏覽器開啟 Google。
- **NEWS**：爬取中央社即時新聞，透過 LINE Bot 推播。
- **Mouse**：另一套滑鼠控制頁面，使用 HTTP 輪詢（`fetch`）而非 WebSocket，延遲比 `Socket_mouse.py` 高。
- **Ask ChatGPT**：以 `pyautogui` 模擬鍵盤操作——複製目前選取的文字、開啟 `chat.openai.com`、等待 5 秒後貼上送出。使用前需先在電腦上選取好問題文字。

## 已知限制與未來規劃

- **Ask ChatGPT** 依賴固定的 5 秒等待，網路慢或頁面未取得焦點時可能失敗；未來可改用瀏覽器自動化（如 Selenium / Playwright）操作網頁元素。
- WebSocket 版（`Socket_mouse.py`）與 HTTP 輪詢版（`app.py`）的滑鼠控制是兩套獨立實作，未來可整合為一套。
- 尚未加入自動化測試與 CI。

## License

[MIT](LICENSE)
