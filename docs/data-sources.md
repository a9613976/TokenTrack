# 額度資料來源

## Claude

- 憑證：讀取 Claude Code 的 `~/.claude/.credentials.json`（可用 `CLAUDE_CONFIG_DIR` 改變位置）。
- 查詢：`GET https://api.anthropic.com/api/oauth/usage`，不消耗額度。
- 主要欄位：`limits[]` 的 `kind`（`session` 為 5 小時、`weekly_all` 為每週）、`percent`、`resets_at`。
- 風險：端點沒有公開文件，可能無預警改變。使用者已知悉並接受。
- 登入過期時不自行換發，每 15 秒檢查憑證檔，Claude Code 更新後自動恢復。

## GPT / Codex

- 查詢：啟動 `codex app-server`，以 stdio 逐行 JSON 溝通（不含 `jsonrpc` 欄位）。
  順序為 `initialize`、`initialized`、`account/rateLimits/read`。
- 主要欄位：`rateLimits.primary` 與 `secondary` 的 `usedPercent`、`windowDurationMins`、`resetsAt`。
- 登入：右鍵選單「登入 GPT」會執行 `codex login`，由 Codex CLI 開啟瀏覽器並保存憑證。
- 一般 ChatGPT 聊天的剩餘訊息數不在 Codex 額度內，無法取得。

## 已知狀況

- winget 安裝的 Codex 可能沒有 `codex` 指令，只有 `codex-x86_64-pc-windows-msvc`，程式兩者都會找。
- `codex mcp-server` 已被官方移除，不要使用。
- `resetsAt` 依 Unix 秒處理，官方型別檔沒有註明單位。
- 真實帳號（Plus）已能顯示 5 小時與每週額度。
