# Chrome MCP Bridge — Dev Context

## 技術背景

Chrome Native Messaging 協議：
- 訊息格式：4-byte little-endian length prefix + JSON payload
- 單向 stdio：stdin 收、stdout 發
- chrome-native-host 是 Rust binary（tokio async runtime + serde_json）

從 binary strings 提取的訊息結構線索：
- `tool_request` / `method` / `params` — 類似 JSON-RPC / MCP
- `mcp_connected` — 初始化握手
- `status_response` / `native_host_version: 0.1.0` — 狀態回應
- `Handling Chrome message type:` — 有 message type 路由

Chrome 擴充套件（v1.0.63）的 content scripts：
- `accessibility-tree.js` — 注入所有頁面，建立 accessibility tree（Claude in Chrome 的 `find` 功能基礎）
- `agent-visual-indicator.js` — agent 操作時的視覺指示器

## 工具與限制

- 可以用 `strings` / `nm` / `otool` 分析 binary
- 可以用 Python 模擬 Native Messaging 通訊
- 擴充套件的 JS 可以直接讀取分析
- 不要修改 Claude.app 或 Chrome 擴充套件的任何檔案
- Chrome 需要開著才能測試

## Fallback 路徑

如果 chrome-native-host 逆向太複雜，直接用 Chrome DevTools Protocol：
- Chrome 啟動時加 `--remote-debugging-port=9222`
- 用 `pychrome` 或 `websockets` 連線
- 可以達到 90% 相同功能（截圖、導航、點擊、JS 執行）
- 缺少：自然語言 find（但可以自己用 accessibility tree 實現）
