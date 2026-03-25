# Questions for Human

## 2026-03-26: Reviewer 指示 vs 專案類型不符
Reviewer 說用 Playwright 檢查按鈕/表單/JS error，但本專案是 CLI MCP server，沒有 web UI 頁面。
猜測 Reviewer 可能混淆了專案類型。我直接繼續做 Task #3-#5（建 MCP server → 連 Chrome → E2E 驗證）。

## 2026-03-26: claude --print 空輸出問題
`claude -p "..." --mcp-config mcp-config.json` 執行成功（exit 0, 115 output tokens），但 stdout 無文字輸出。
可能原因：model 在 --print 模式下的 tool use 回應沒有被捕捉為文字。
需要人工用互動模式 `claude` 測試 MCP 工具。

## 2026-03-26: Native Host Socket 不回應
chrome-native-host socket 能連上但不回任何訊息。猜測原因是 Chrome 擴充套件的 side panel 需要先打開才能處理 tool request。
目前用 CDP fallback 方案（功能完整），native host 路徑留著未來可繼續研究。
