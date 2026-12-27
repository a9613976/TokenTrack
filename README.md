# TokenTrack

置頂的桌面小工具，顯示 LLM 訂閱方案的額度用量與重置時間。

| 服務 | 資料來源 | 需要準備 |
| --- | --- | --- |
| Claude（訂閱） | Claude Code 使用的額度端點 | 已登入 Claude Code |
| GPT / Codex（ChatGPT 方案） | `codex app-server` 的 `account/rateLimits/read` | 安裝 Codex CLI，再從右鍵選單「登入 GPT」 |

## 安裝與啟動

需要 Python 3.11 以上。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pythonw.exe src\main.pyw
```

## 操作

- 左鍵拖曳移動，位置會自動記住。
- 在小工具或系統匣圖示按右鍵：更新、登入 GPT、置頂、開機自動啟動、結束。
- 左鍵點系統匣圖示：顯示或隱藏。
- 每 5 分鐘更新一次。用量達 75% 變黃，達 90% 變紅。

## 限制

- Claude 額度端點沒有公開文件，格式可能無預警改變。
- 程式只讀取 Claude Code 的登入資料，不會更新它。登入過期時，使用一次 Claude Code 即可。
- 一般 ChatGPT 聊天的剩餘訊息數不在 Codex 額度內，無法顯示。

## 測試

```powershell
.\.venv\Scripts\python.exe -m unittest
```

新增服務：在 `src/tokentrack/providers.py` 繼承 `Provider`、實作 `fetch()`，再加入 `PROVIDERS`。
