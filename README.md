# Chrome MCP Bridge

stdio MCP server that controls a **real Chrome browser** — with cookies, login state, and extensions intact.

Works with `claude --print`, Claude Code projects, or any MCP-compatible client.

## Requirements

- **Python 3.10+**
- **Google Chrome** (macOS)
- pip packages: `mcp`, `websockets`

## Install (2 minutes)

```bash
git clone <this-repo> && cd chrome-mcp-bridge

# One-command setup (installs deps, generates mcp-config.json)
bash setup.sh
```

## Usage

### Step 1: Launch Chrome with debugging

```bash
./scripts/start-chrome-debug.sh
```

This starts Chrome on port 9222 with your existing profile (cookies/logins preserved via symlinks).

### Step 2: Use with Claude Code

The `setup.sh` script generates a `mcp-config.json` with the correct absolute path. Use it directly:

```bash
claude --print --mcp-config mcp-config.json "Navigate to google.com and take a screenshot"
```

Or copy the generated config into any project's `.mcp.json`.

### Step 3: Run the demo

```bash
# Chrome must be running with debugging (Step 1)
CHROME_CDP_PORT=9222 python3 scripts/demo.py
```

## Available MCP Tools

| Tool | Description |
|------|-------------|
| `navigate(url)` | Navigate to a URL |
| `screenshot()` | Capture JPEG screenshot |
| `click(coordinate)` | Click at `[x, y]` |
| `type_text(text)` | Type keyboard text |
| `key(keys)` | Press key combo (e.g. `cmd+a`, `Enter`) |
| `scroll(coordinate, direction, amount)` | Scroll at position |
| `hover(coordinate)` | Hover mouse |
| `drag(start, end)` | Drag from `[x1,y1]` to `[x2,y2]` |
| `find(query)` | Find elements by description |
| `form_input(ref, value)` | Fill form field (CSS selector or `x,y`) |
| `read_page(filter)` | Read accessibility tree |
| `get_page_text()` | Extract page text |
| `javascript(code)` | Execute JS in active tab |
| `read_console()` | Read browser console |
| `tabs_context()` | List open tabs |
| `tabs_create(url)` | Open new tab |
| `tabs_close(tab_id)` | Close tab |
| `tabs_switch(tab_id)` | Switch to tab |
| `file_upload(paths)` | Upload files to file input |
| `wait(duration)` | Wait N seconds |

## Architecture

```
claude --print / Claude Code
        │ stdio (MCP JSON-RPC)
        ▼
  chrome_mcp_server.py
        │
        ├── Primary: chrome-native-host socket (when Claude extension active)
        └── Fallback: Chrome DevTools Protocol (CDP) via websocket
                │
                ▼
          Google Chrome (--remote-debugging-port=9222)
```

The server auto-detects which backend is available. CDP mode works without the Claude extension.

## Troubleshooting

**"Could not connect to Chrome"**
- Ensure Chrome is running with `--remote-debugging-port=9222`
- Run `curl http://localhost:9222/json/version` to verify CDP is reachable

**Chrome won't start (port in use)**
- Another Chrome instance may have the debug port. Close it or use a different port:
  ```bash
  ./scripts/start-chrome-debug.sh 9333
  ```

**Profile/cookies not loading**
- The debug profile symlinks to your default Chrome profile. If Chrome is already running normally, it may lock the profile. Close the normal Chrome first, then launch via the script.
