# Chrome MCP Bridge — 任務清單

## ✅ #1 逆向分析 chrome-native-host 訊息格式
- 完成：docs/native-messaging-protocol.md

## ✅ #2 握手實驗
- ping → pong（含 timestamp epoch ms）✅
- get_status → status_response（native_host_version: 0.1.0）✅
- Unix Socket 路徑確認：/tmp/claude-mcp-browser-bridge-<username>/<pid>.sock ✅
- Socket 連線觸發 mcp_connected 通知到 Chrome ✅
- MCP JSON-RPC 透過 socket 發送，native host 透明中繼為 tool_request 到 Chrome ✅
- Chrome tool_response 回傳到 MCP client（包在 result envelope）✅
- Chrome notification 轉發到 MCP client（剝離 type 欄位）✅
- Socket 斷線觸發 mcp_disconnected 通知到 Chrome ✅
- 完整 round-trip 驗證通過 ✅

## ✅ #3 建立 stdio MCP server（Python）
- 雙後端架構：Native Host socket + CDP fallback ✅
- 20 個 MCP tools（navigate, screenshot, click, type, find, read_page, javascript, tabs 等）✅
- CDP 模式完整測試通過：navigate, screenshot, page text, find, click, JS eval, tabs ✅
- Native Host socket：連線正常但回應需要 side panel active（留待 #4）
- MCP stdio protocol 測試通過（initialize, tools/list, tools/call）✅
- 檔案：src/chrome_mcp_server.py, launch_chrome.sh, mcp-config.json, setup.sh

## 🔄 #4 連接真實 Chrome 擴充套件測試
- Native Host socket 需要 side panel active 才回應（已記錄在 questions_for_human.md）
- CDP 模式可完整操控真實 Chrome（含 cookies/login state，需用 --user-data-dir 指向真實 profile）
- 需要人工測試：互動模式下 `claude` + MCP tools

## 🔄 #5 端對端驗證：claude --print 操控 Chrome
- `claude -p` 空輸出問題待查（model 回應 115 tokens 但文字為空）
- MCP server 本身已驗證可用
- 需要人工用互動式 `claude` 測試
