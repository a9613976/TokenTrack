# 架構

```
src/main.pyw                 進入點
src/tokentrack/providers.py  查詢與解析額度
src/tokentrack/app.py        視窗、系統匣、更新排程、登入流程
src/tokentrack/assets/       圖示（桌面捷徑使用；系統匣圖示由程式依用量變色繪製）
```

## 資料流

1. `Widget` 為 `PROVIDERS` 中的每個服務建立一張 `Card`。
2. 計時器每 15 秒更新倒數，並檢查各卡片是否該查詢；實際查詢間隔為 5 分鐘。
3. `Card` 在背景執行緒呼叫 `Provider.fetch()`，得到 `Usage`（方案名稱與多個 `Limit`）。
4. 結果以 signal 傳回主執行緒並更新畫面。查詢失敗時保留上次的數字，並標示資料時間。

## 新增服務

1. 在 `providers.py` 繼承 `Provider`，設定 `name` 並實作 `fetch()`。
2. 需要登入時，設定 `login_label` 並實作 `login_command()`，右鍵選單會自動出現該選項。
3. 加入 `PROVIDERS`，介面會自動多一張卡片。
4. 在 `tests/test_providers.py` 補上解析測試。

## 尚未決定要做

歷史紀錄、趨勢圖、用量通知、打包 EXE。
