# chrome-native-host 訊息協議逆向文件

## 傳輸層

Chrome Native Messaging 標準協議：
- **編碼**: 4-byte little-endian length prefix + UTF-8 JSON payload
- **通道**: stdin (接收) / stdout (發送)
- **連線**: Chrome 擴充套件透過 `chrome.runtime.connectNative()` 建立持久連線

## 架構概覽

```
Claude.app / Claude Code
    ↕ (Unix Domain Socket)
chrome-native-host (Rust binary, tokio runtime)
    ↕ (Chrome Native Messaging, stdio)
Chrome Extension (service-worker.ts)
    ↕ (chrome.scripting / chrome.debugger)
Browser Tabs
```

native host 同時扮演兩個角色：
1. **Chrome 端**：透過 stdio 跟 Chrome 擴充套件通訊
2. **MCP 端**：透過 Unix Domain Socket 接受 MCP client 連線（Claude.app / Claude Code）

## Native Host 名稱

擴充套件依序嘗試連線：
1. `com.anthropic.claude_browser_extension` (Desktop / Claude.app)
2. `com.anthropic.claude_code_browser_extension` (Claude Code)

## 訊息格式

所有訊息都是 JSON object，必有 `type` 欄位。

---

### 1. 握手 (Handshake)

**Extension → Native Host:**
```json
{"type": "ping"}
```

**Native Host → Extension:**
```json
{"type": "pong", "timestamp": 1774475331940}
```

（timestamp 為 epoch milliseconds）

---

### 2. 狀態查詢 (Status)

**Extension → Native Host:**
```json
{"type": "get_status"}
```

**Native Host → Extension:**
```json
{
  "type": "status_response",
  "native_host_version": "0.1.0"
}
```

（注意：實測 v0.1.0 回應不含 timestamp 欄位）

---

### 3. MCP 連線狀態通知

**Native Host → Extension:**
```json
{"type": "mcp_connected"}
```
```json
{"type": "mcp_disconnected"}
```

當 MCP client（Claude.app 或 Claude Code）透過 socket 連上/斷開 native host 時發送。

---

### 4. 工具請求 (Tool Request)（原始碼逆向確認）

MCP client 發 JSON-RPC 請求 → native host 轉換格式 → Chrome 擴充套件執行。

Native host **不是**透明中繼。它將 MCP JSON-RPC 轉換為自有的 `execute_tool` 格式：

**Native Host → Extension:**
```json
{
  "type": "tool_request",
  "method": "execute_tool",
  "params": {
    "tool": "navigate",
    "args": {"url": "https://example.com"},
    "client_id": "client_1",
    "session_scope": {"sessionId": "...", "displayName": "..."}
  }
}
```

- `method`: 固定為 `"execute_tool"`（service-worker 只處理這一種 method）
- `params.tool`: 工具名稱（對應 MCP `tools/call` 的 `params.name`）
- `params.args`: 工具參數（對應 MCP 的 `params.arguments`）
- `params.client_id`: MCP client 識別碼
- `params.args.tabGroupId`: （可選）目標 tab group ID
- `params.args.tabId`: （可選）目標 tab ID
- `params.session_scope`: （可選）session 上下文

**注意**：native host 負責將 MCP JSON-RPC 的 `tools/call` 轉換為此格式；
Extension 側的 service-worker 只認 `method === "execute_tool"`。

---

### 5. 工具回應 (Tool Response)

**Extension → Native Host:**

成功：
```json
{
  "type": "tool_response",
  "result": {
    "content": "<string or array>"
  }
}
```

失敗：
```json
{
  "type": "tool_response",
  "error": {
    "content": "<string or array>"
  }
}
```

`content` 可以是：
- `string` — 純文字結果
- `array` — 多部分結果，遵循 Anthropic content block 格式：
  - `{"type": "text", "text": "..."}`
  - `{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "..."}}`

回應也可能包含 `tabContext`（非 MCP 標準，Extension 內部使用）：
```json
{
  "type": "tool_response",
  "result": {
    "content": "...",
    "tabContext": {
      "currentTabId": 123,
      "executedOnTabId": 123,
      "availableTabs": [{"id": 123, "title": "...", "url": "..."}],
      "tabCount": 1,
      "tabGroupId": 456
    }
  }
}
```

Permission denied 特殊處理：當使用者拒絕操作時，error content 會附加提示文字：
`"IMPORTANT: The user has explicitly declined this action. Do not attempt to use other tools or workarounds."`

---

### 6. MCP 通知 (Notification)

擴充套件可主動發送 JSON-RPC 2.0 格式的通知給 MCP client。

**Extension → Native Host:**
```json
{
  "type": "notification",
  "jsonrpc": "2.0",
  "method": "<notification_method>",
  "params": { ... }
}
```

Native host 將此轉發給所有連線的 MCP client。

---

## 工具清單 (22 Tools, 含 find)

工具註冊順序（來自 `gt` array）：
`read_page, find, form_input, computer, navigate, get_page_text, tabs_context, tabs_create, tabs_context_mcp, tabs_create_mcp, tabs_close_mcp, update_plan, upload_image, file_upload, read_console_messages, read_network_requests, resize_window, gif_creator, javascript_tool, shortcuts_list, shortcuts_execute, turn_answer_start`

### 瀏覽器互動

| Tool | 說明 | 關鍵參數 |
|------|------|----------|
| `computer` | 滑鼠/鍵盤/截圖 | `action` (left_click, right_click, type, screenshot, wait, scroll, key, left_click_drag, double_click, triple_click, zoom, scroll_to, hover), `coordinate` [x,y], `text`, `ref`, `modifiers`, `duration`, `scroll_direction`, `scroll_amount`, `start_coordinate`, `region`, `repeat` |
| `navigate` | URL 導航 | `url`, `force` |
| `javascript_tool` | 執行 JS | `action: "javascript_exec"`, `text` (code) |
| `find` | 自然語言找元素（內部用 Claude Haiku） | `query` (自然語言描述), `tabId` |
| `read_page` | 讀取 accessibility tree | `filter` (all, interactive), `ref_id`, `depth` (default 15), `max_chars` (default 50000), `tabId` |
| `get_page_text` | 提取頁面文字 | `max_chars` (default 50000), `tabId` |
| `read_console_messages` | 讀取 console log | `onlyErrors`, `clear`, `pattern`, `limit`, `tabId` |
| `read_network_requests` | 讀取網路請求 | `pattern`, `clear`, `tabId` |
| `resize_window` | 調整視窗大小 | `width`, `height` |

### 表單/檔案

| Tool | 說明 | 關鍵參數 |
|------|------|----------|
| `form_input` | 設定表單值 | `ref` (元素 ref_id), `value`, `tabId` |
| `file_upload` | 上傳檔案 | `paths` (array), `ref` |
| `upload_image` | 上傳截圖/圖片 | `imageId`, `ref`, `coordinate`, `filename` |

### Tab 管理

| Tool | 說明 | 關鍵參數 |
|------|------|----------|
| `tabs_context` | 取得當前 tab group 資訊 | (無必要參數) |
| `tabs_create` | 在當前 tab group 建 tab | (無必要參數) |
| `tabs_context_mcp` | 取得 MCP tab group | `createIfEmpty` |
| `tabs_create_mcp` | 在 MCP group 建 tab | (無必要參數) |
| `tabs_close_mcp` | 關閉 MCP tab | `tabId` |

### 錄製/自動化

| Tool | 說明 | 關鍵參數 |
|------|------|----------|
| `gif_creator` | 錄製 GIF | `action` (start_recording, stop_recording, export, clear), `coordinate`, `download`, `filename`, `options` |
| `shortcuts_execute` | 執行 shortcut | `shortcutId` 或 `command` |
| `shortcuts_list` | 列出可用 shortcuts | (無必要參數) |

### 控制流

| Tool | 說明 | 關鍵參數 |
|------|------|----------|
| `turn_answer_start` | 標記回應開始 | (每個 turn 必須呼叫) |
| `update_plan` | 請求使用者核准 | `plan` |

### find 工具實現細節

`find` 不是純規則式搜尋，而是：
1. 呼叫 `window.__generateAccessibilityTree("all")` 取得完整 accessibility tree
2. 將 tree + query 發送給 Claude Haiku (`small_fast` model class)
3. Claude 回傳最多 20 個匹配結果
4. 結果格式：`ref_X | role | name | type | description`

### computer 工具 action 細節

| Action | 必要參數 | 說明 |
|--------|----------|------|
| `left_click` | `coordinate` [x,y] 或 `ref` | 可加 `modifiers` (ctrl/shift/alt/cmd) |
| `right_click` | `coordinate` 或 `ref` | |
| `double_click` | `coordinate` 或 `ref` | |
| `triple_click` | `coordinate` 或 `ref` | |
| `type` | `text` | 可加 `ref` 指定目標 |
| `key` | `text` (如 "cmd+a", "ctrl+shift+x") | 可加 `repeat` (1-100) |
| `screenshot` | (無) | 回傳 base64 image |
| `wait` | `duration` (秒，max 10) | |
| `scroll` | `coordinate`, `scroll_direction` (up/down/left/right) | 可加 `scroll_amount` (1-10) |
| `scroll_to` | `ref` | 捲動到元素 |
| `left_click_drag` | `start_coordinate`, `coordinate` | |
| `zoom` | `region` [x0,y0,x1,y1] | |
| `hover` | `coordinate` 或 `ref` | |

---

## Unix Domain Socket（實測確認 2026-03-26）

Native host 建立 socket server 供 MCP client 連線：
- **Socket 路徑**: `/tmp/claude-mcp-browser-bridge-<username>/<pid>.sock`
- 支援多個同時連線的 MCP client
- 訊息格式：同樣是 4-byte LE length-prefixed JSON（與 Chrome Native Messaging 相同）
- native host 負責：
  - 將 MCP client 的 JSON-RPC 請求轉發給 Chrome 擴充套件（包裝為 `tool_request`）
  - 將 Chrome 擴充套件的 `tool_response` 路由回 MCP client
  - 將 `notification` 類型訊息廣播給所有 MCP client

### Socket 通訊格式（實測確認）

**MCP Client → Socket → Native Host 轉發到 Chrome:**
```
MCP Client 發送（length-prefixed JSON-RPC）:
  {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "navigate", "arguments": {"url": "..."}}}

Native Host 轉換後發到 Chrome（stdio）:
  {"type": "tool_request", "method": "execute_tool", "params": {"tool": "navigate", "args": {"url": "..."}, "client_id": "client_1"}}
```
注意：native host 將 MCP JSON-RPC 轉換為自有格式：
- 剝離 `jsonrpc` 和 `id`（自行記錄 id 以便路由回應）
- `method` 改為 `"execute_tool"`
- `params.name` → `params.tool`，`params.arguments` → `params.args`
- 加入 `client_id` 以便多 client 路由

**Chrome → Native Host → Socket → MCP Client:**
```
Chrome 回應（stdio）:
  {"type": "tool_response", "result": {"jsonrpc": "2.0", "id": 1, "result": {"content": [...]}}}

MCP Client 收到（socket）:
  {"result": {"jsonrpc": "2.0", "id": 1, "result": {"content": [...]}}}
```
注意：MCP client 收到的訊息被包在 `result` envelope 中。

**Notification 轉發:**
```
Chrome 發送（stdio）:
  {"type": "notification", "jsonrpc": "2.0", "method": "notifications/resources/updated", "params": {...}}

MCP Client 收到（socket）:
  {"jsonrpc": "2.0", "method": "notifications/resources/updated", "params": {...}}
```
注意：`type` 和 `notification` 欄位被剝離，直接轉發 JSON-RPC 部分。

---

## 完整通訊流程範例

### 1. 啟動連線
```
Chrome Extension → Native Host: {"type": "ping"}
Native Host → Chrome Extension: {"type": "pong"}
Chrome Extension → Native Host: {"type": "get_status"}
Native Host → Chrome Extension: {"type": "status_response", "native_host_version": "0.1.0", ...}
```

### 2. MCP Client 連上
```
MCP Client connects via Unix Socket
Native Host → Chrome Extension: {"type": "mcp_connected"}
```

### 3. 執行工具（例：導航到 URL）
```
MCP Client → Native Host (socket):
  {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "navigate", "arguments": {"url": "https://example.com"}}}

Native Host → Chrome Extension (stdio):
  {"type": "tool_request", "method": "execute_tool", "params": {"tool": "navigate", "args": {"url": "https://example.com"}, "client_id": "client_1"}}

Chrome Extension → Native Host (stdio):
  {"type": "tool_response", "result": {"content": "Navigated to https://example.com"}}

Native Host → MCP Client (socket):
  {"result": {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "Navigated to https://example.com"}]}}}
```

### 4. 截圖
```
tool_request params: {"tool": "computer", "args": {"action": "screenshot"}}
tool_response: {"result": {"content": [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "..."}}]}}
```

### 5. 自然語言找元素 + 點擊
```
tool_request params: {"tool": "find", "args": {"query": "登入按鈕"}}
tool_response: {"result": {"content": "ref_42 | button | 登入 | submit | ..."}}

tool_request params: {"tool": "computer", "args": {"action": "left_click", "coordinate": [x, y]}}
tool_response: {"result": {"content": "Clicked at (x, y)"}}
```
