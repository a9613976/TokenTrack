# TokenTrack

Windows 桌面懸浮小工具，顯示 LLM 訂閱方案的額度消耗狀況（Claude、GPT / Codex）。

- 技術：Python 3.11+、PySide6
- 語言：溝通與介面文字都用繁體中文

## 範圍

- 只做一件事：用懸浮視窗顯示目前用量百分比與重置倒數。
- 看的是「訂閱方案額度」，不是 API token 花費。
- 從 Claude 呼叫 GPT（MCP 或外掛）不屬於這個工具。
- 只查詢、不消耗額度：不得為了取得資料或刷新登入而呼叫模型。
- 以 Python 直接執行，用桌面捷徑或「開機自動啟動」開啟；目前不打包 EXE。

## 工作方式

- **修改程式前必須經使用者確認**：先說明要改哪些檔案、改什麼、為什麼，等使用者明確回覆「確認」後才能動手。修 bug 和小改動也一樣，沒有例外。
- 確認只適用於當次說明的內容；範圍有變動時，要重新說明並再次確認。
- 新功能或方向性的改動，先討論再提出修改內容。
- 改完程式要跑測試，並重新啟動小工具（只允許一個執行個體）。
- 版本號寫在 `src/tokentrack/__init__.py`，發版時同步加上 Git 標籤（格式 `vX.Y.Z`）並一起 push。修 bug 加最後一碼，新增功能加中間一碼。

## 結構

```
src/            程式碼（進入點 src/main.pyw）
tests/          單元測試
docs/           技術文件
.claude/rules/  開發規則（自動載入）
```

## 指令

在專案根目錄執行：

```powershell
.\.venv\Scripts\pythonw.exe src\main.pyw     # 啟動
.\.venv\Scripts\python.exe -m unittest       # 測試
```

## 文件

- 改架構或新增服務前，先讀 `docs/architecture.md`
- 改額度查詢或登入前，先讀 `docs/data-sources.md`
- 處理登入過期或環境問題前，先讀 `docs/known-issues.md`；問題解決後同步更新
