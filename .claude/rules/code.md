# 程式規範

- `providers.py` 不依賴 Qt；介面相關的程式都放在 `app.py`。
- 查詢在背景執行緒進行，只能透過 Qt signal 更新介面。
- 查詢間隔維持 5 分鐘，失敗時逐次拉長，避免被限流。
- 例外：`CredentialsExpired` 只讀本機檔案就能判斷，每 15 秒重試，憑證更新後立即恢復。
- 給使用者看的錯誤用 `ProviderError`；尚未安裝或登入前的正常狀態用 `NotConfigured`。
- 不要在 `closeEvent` 呼叫 `ignore()`，Qt6 的 `quit()` 會因此失效。
- 測試不連網、不需登入，也不使用真實帳號資料。
