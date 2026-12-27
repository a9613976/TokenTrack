# TokenTrack

Windows 桌面懸浮小工具，顯示 LLM 訂閱方案的額度消耗狀況（Claude、GPT / Codex）。
技術：Python 3.11+、PySide6。使用者以繁體中文溝通，介面文字也用繁體中文。

## 範圍

- 只做一件事：用懸浮視窗顯示目前用量百分比與重置倒數。
- 看的是「訂閱方案額度」，不是 API token 花費。
- 從 Claude 呼叫 GPT（MCP 或 OpenAI 官方外掛）是另一件事，不屬於這個工具。
- 歷史紀錄、趨勢圖、通知、打包 EXE 都還沒做，也尚未決定要做。

## 工作方式

- 新功能或方向性的改動，先討論並取得同意再動手。

## 結構

```
src/main.pyw                 進入點
src/tokentrack/providers.py  資料來源：查詢與解析額度，不依賴 Qt
src/tokentrack/app.py        介面：視窗、系統匣、更新排程、登入流程
tests/                       單元測試，不連網、不需登入
```

新增服務：在 `providers.py` 繼承 `Provider`、實作 `fetch()`，再加入 `PROVIDERS`。介面會自動多一張卡片。

## 指令

在專案根目錄執行：

```powershell
.\.venv\Scripts\pythonw.exe src\main.pyw     # 啟動
.\.venv\Scripts\python.exe -m unittest       # 測試
```

程式只允許一個執行個體，改完程式要先結束舊的再啟動。

## 資料來源

- **Claude**：讀取 Claude Code 的 `~/.claude/.credentials.json`，再查 `api.anthropic.com/api/oauth/usage`。這個端點沒有公開文件，使用者已知悉並接受可能失效的風險。
- **GPT**：啟動 `codex app-server`，以 stdio JSON-RPC 呼叫 `account/rateLimits/read`。登入交給 `codex login`。`codex mcp-server` 已被官方移除，不要使用。

## 必須遵守

- 憑證唯讀：不寫入、不記錄、不顯示 token，也不自行換發 Claude token（可能使 Claude Code 被登出）。
- Claude token 只能送往 `api.anthropic.com`，不跟隨重新導向。
- 不把帳號或 token 放進設定檔。
- 查詢間隔維持 5 分鐘，失敗時逐次拉長，避免被限流。
- 查詢在背景執行緒進行，只能透過 Qt signal 更新介面。
- 不要在 `closeEvent` 呼叫 `ignore()`，Qt6 的 `quit()` 會因此失效。

## 已知狀況

- winget 安裝的 Codex 可能沒有 `codex` 指令，只有 `codex-x86_64-pc-windows-msvc`，程式兩者都會找。
- GPT 登入與真實帳號的額度回傳格式尚未實測，目前只用模擬資料測過。
