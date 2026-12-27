# 憑證安全

- 憑證唯讀：不寫入、不記錄、不顯示 token。
- 不自行換發 Claude token，可能使 Claude Code 被登出。
- Claude token 只能送往 `api.anthropic.com`，不跟隨重新導向。
- GPT 的登入與憑證全部交給 Codex CLI，程式不讀取。
- 不把帳號或 token 放進設定檔、測試資料或 Git。
