#!/usr/bin/env python3
"""
Chrome MCP Bridge — stdio MCP server that controls real Chrome browser.

Dual backend:
  1. Primary: chrome-native-host Unix socket (when Claude extension side panel is active)
  2. Fallback: Chrome DevTools Protocol (CDP) via --remote-debugging-port

Usage:
  python3 src/chrome_mcp_server.py                    # auto-detect backend
  CHROME_CDP_PORT=9222 python3 src/chrome_mcp_server.py  # force CDP on port
"""

import asyncio
import getpass
import glob
import json
import os
import struct
import sys
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ImageContent, TextContent

# ---------------------------------------------------------------------------
# Native host socket client (primary backend)
# ---------------------------------------------------------------------------

class NativeHostClient:
    """Connects to chrome-native-host via Unix domain socket."""

    def __init__(self):
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self._request_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._read_task: asyncio.Task | None = None
        self._connected = False

    async def connect(self) -> bool:
        username = getpass.getuser()
        socket_dir = f"/tmp/claude-mcp-browser-bridge-{username}"
        if not os.path.isdir(socket_dir):
            return False
        sock_files = sorted(glob.glob(f"{socket_dir}/*.sock"), key=os.path.getmtime, reverse=True)
        for sock_path in sock_files:
            try:
                self.reader, self.writer = await asyncio.open_unix_connection(sock_path)
                self._connected = True
                self._read_task = asyncio.create_task(self._read_loop())
                # Health check: send a tool call and see if we get a response
                if await self._health_check():
                    return True
                # No response — native host connected but extension not active
                await self.disconnect()
            except (ConnectionRefusedError, FileNotFoundError, OSError):
                continue
        return False

    async def _health_check(self) -> bool:
        """Send a test request and check if native host responds."""
        try:
            await self.call_tool("tabs_context", {}, timeout=5.0)
            return True
        except (TimeoutError, ConnectionError):
            return False

    async def disconnect(self):
        if self._read_task:
            self._read_task.cancel()
            try:
                await self._read_task
            except asyncio.CancelledError:
                pass
        if self.writer:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except Exception:
                pass
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def _send(self, msg: dict) -> None:
        data = json.dumps(msg).encode("utf-8")
        self.writer.write(struct.pack("<I", len(data)) + data)
        await self.writer.drain()

    async def _read_msg(self) -> dict | None:
        header = await self.reader.readexactly(4)
        length = struct.unpack("<I", header)[0]
        if length > 10 * 1024 * 1024:
            return None
        data = await self.reader.readexactly(length)
        return json.loads(data.decode("utf-8"))

    async def _read_loop(self):
        try:
            while self._connected:
                msg = await self._read_msg()
                if msg is None:
                    break
                result = msg.get("result", msg)
                msg_id = result.get("id")
                if msg_id is not None and msg_id in self._pending:
                    self._pending[msg_id].set_result(msg)
        except (asyncio.IncompleteReadError, ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            self._connected = False
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("Native host disconnected"))
            self._pending.clear()

    async def call_tool(self, tool_name: str, args: dict, timeout: float = 30.0) -> dict:
        if not self._connected:
            raise ConnectionError("Not connected to native host")
        self._request_id += 1
        req_id = self._request_id
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[req_id] = future
        try:
            await self._send({
                "jsonrpc": "2.0", "id": req_id,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": args},
            })
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            raise TimeoutError(f"Tool '{tool_name}' timed out after {timeout}s")
        finally:
            self._pending.pop(req_id, None)


# ---------------------------------------------------------------------------
# CDP client (fallback backend)
# ---------------------------------------------------------------------------

class CDPClient:
    """Minimal Chrome DevTools Protocol client."""

    def __init__(self, port: int = 9222):
        self.port = port
        self._ws = None
        self._msg_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._events: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._read_task: asyncio.Task | None = None
        self._target_id: str | None = None

    async def connect(self, target_url: str | None = None) -> bool:
        try:
            import websockets
            import urllib.request
            data = urllib.request.urlopen(
                f"http://localhost:{self.port}/json", timeout=3
            ).read()
            targets = json.loads(data)

            ws_url = None
            for t in targets:
                if t.get("type") != "page":
                    continue
                url = t.get("url", "")
                if url.startswith(("chrome://", "chrome-extension://", "devtools://")):
                    continue
                if target_url and target_url not in url:
                    continue
                ws_url = t.get("webSocketDebuggerUrl")
                self._target_id = t.get("id")
                if ws_url:
                    break

            if not ws_url:
                # No page targets — connect to browser endpoint and create a tab
                ver = json.loads(
                    urllib.request.urlopen(
                        f"http://localhost:{self.port}/json/version", timeout=3
                    ).read()
                )
                browser_ws = ver.get("webSocketDebuggerUrl")
                if not browser_ws:
                    return False

                # Connect to browser, create a new page, then reconnect to it
                self._ws = await websockets.connect(browser_ws, max_size=50 * 1024 * 1024)
                self._read_task = asyncio.create_task(self._read_loop())
                result = await self._send_cmd("Target.createTarget", {"url": "about:blank"})
                target_id = result.get("targetId")
                await self.disconnect()

                if not target_id:
                    return False

                # Now connect to the new page target
                await asyncio.sleep(0.5)
                data = urllib.request.urlopen(
                    f"http://localhost:{self.port}/json", timeout=3
                ).read()
                targets = json.loads(data)
                for t in targets:
                    if t.get("id") == target_id:
                        ws_url = t.get("webSocketDebuggerUrl")
                        self._target_id = target_id
                        break

            if not ws_url:
                return False

            self._ws = await websockets.connect(ws_url, max_size=50 * 1024 * 1024)
            self._read_task = asyncio.create_task(self._read_loop())

            # Enable needed domains
            await self._send_cmd("Page.enable")
            await self._send_cmd("Runtime.enable")
            return True
        except Exception as e:
            print(f"CDP connect failed: {e}", file=sys.stderr)
            return False

    async def disconnect(self):
        if self._read_task:
            self._read_task.cancel()
            try:
                await self._read_task
            except asyncio.CancelledError:
                pass
        if self._ws:
            await self._ws.close()

    @property
    def is_connected(self) -> bool:
        return self._ws is not None and self._ws.open

    async def _read_loop(self):
        import websockets
        try:
            async for raw in self._ws:
                msg = json.loads(raw)
                msg_id = msg.get("id")
                if msg_id is not None and msg_id in self._pending:
                    self._pending[msg_id].set_result(msg)
                elif "method" in msg:
                    try:
                        self._events.put_nowait(msg)
                    except asyncio.QueueFull:
                        pass
        except (websockets.ConnectionClosed, asyncio.CancelledError):
            pass
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("CDP disconnected"))
            self._pending.clear()

    async def _send_cmd(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        self._msg_id += 1
        mid = self._msg_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        try:
            await self._ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            result = await asyncio.wait_for(fut, timeout=timeout)
            if "error" in result:
                raise RuntimeError(f"CDP: {result['error'].get('message', result['error'])}")
            return result.get("result", {})
        finally:
            self._pending.pop(mid, None)

    async def evaluate(self, expr: str, timeout: float = 30.0) -> Any:
        result = await self._send_cmd("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True,
        }, timeout=timeout)
        val = result.get("result", {})
        if val.get("subtype") == "error":
            return f"Error: {val.get('description', 'unknown')}"
        v = val.get("value")
        if isinstance(v, (dict, list)):
            return json.dumps(v, ensure_ascii=False, indent=2)
        if isinstance(v, bool):
            return "true" if v else "false"
        return str(v) if v is not None else val.get("description", "undefined")

    # -- High-level methods matching MCP tool interface --

    async def do_navigate(self, url: str) -> str:
        await self._send_cmd("Page.navigate", {"url": url})
        await asyncio.sleep(1)  # basic wait for navigation
        # Wait for load event
        deadline = asyncio.get_running_loop().time() + 15
        while asyncio.get_running_loop().time() < deadline:
            try:
                ev = await asyncio.wait_for(self._events.get(), timeout=1.0)
                if ev.get("method") in ("Page.loadEventFired", "Page.frameStoppedLoading"):
                    break
            except asyncio.TimeoutError:
                break
        return f"Navigated to {url}"

    async def do_screenshot(self) -> dict:
        result = await self._send_cmd("Page.captureScreenshot", {
            "format": "jpeg", "quality": 80,
        })
        return {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": result["data"],
            },
        }

    async def do_click(self, x: int, y: int, button: str = "left", count: int = 1) -> str:
        btn = button if button in ("left", "right", "middle") else "left"
        for _ in range(count):
            await self._send_cmd("Input.dispatchMouseEvent", {
                "type": "mousePressed", "x": x, "y": y, "button": btn, "clickCount": 1,
            })
            await self._send_cmd("Input.dispatchMouseEvent", {
                "type": "mouseReleased", "x": x, "y": y, "button": btn, "clickCount": 1,
            })
        return f"Clicked at ({x}, {y})"

    async def do_type(self, text: str) -> str:
        for char in text:
            await self._send_cmd("Input.dispatchKeyEvent", {
                "type": "keyDown", "text": char, "unmodifiedText": char,
            })
            await self._send_cmd("Input.dispatchKeyEvent", {"type": "keyUp"})
        return f"Typed {len(text)} characters"

    async def do_key(self, key_combo: str) -> str:
        parts = key_combo.split("+")
        key_name = parts[-1].strip()
        modifiers = 0
        for mod in parts[:-1]:
            m = mod.strip().lower()
            if m in ("ctrl", "control"): modifiers |= 2
            elif m in ("alt", "option"): modifiers |= 1
            elif m == "shift": modifiers |= 8
            elif m in ("cmd", "meta", "command"): modifiers |= 4

        key_map = {
            "enter": ("Enter", "\r", 13), "return": ("Enter", "\r", 13),
            "tab": ("Tab", "\t", 9), "escape": ("Escape", "", 27),
            "backspace": ("Backspace", "", 8), "delete": ("Delete", "", 46),
            "space": (" ", " ", 32),
            "up": ("ArrowUp", "", 38), "down": ("ArrowDown", "", 40),
            "left": ("ArrowLeft", "", 37), "right": ("ArrowRight", "", 39),
        }
        kn = key_name.lower()
        if kn in key_map:
            kid, txt, code = key_map[kn]
        elif len(key_name) == 1:
            kid, txt, code = key_name, key_name, ord(key_name)
        else:
            kid, txt, code = key_name, "", 0

        await self._send_cmd("Input.dispatchKeyEvent", {
            "type": "keyDown", "key": kid, "text": txt,
            "modifiers": modifiers, "windowsVirtualKeyCode": code,
        })
        await self._send_cmd("Input.dispatchKeyEvent", {
            "type": "keyUp", "key": kid, "modifiers": modifiers,
            "windowsVirtualKeyCode": code,
        })
        return f"Pressed {key_combo}"

    async def do_scroll(self, x: int, y: int, direction: str, amount: int) -> str:
        dx, dy = 0, 0
        px = amount * 100
        if direction == "down": dy = px
        elif direction == "up": dy = -px
        elif direction == "right": dx = px
        elif direction == "left": dx = -px
        await self._send_cmd("Input.dispatchMouseEvent", {
            "type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy,
        })
        return f"Scrolled {direction} at ({x}, {y})"

    async def do_hover(self, x: int, y: int) -> str:
        await self._send_cmd("Input.dispatchMouseEvent", {
            "type": "mouseMoved", "x": x, "y": y,
        })
        return f"Hovered at ({x}, {y})"

    async def do_drag(self, sx: int, sy: int, ex: int, ey: int) -> str:
        await self._send_cmd("Input.dispatchMouseEvent", {
            "type": "mousePressed", "x": sx, "y": sy, "button": "left",
        })
        steps = 10
        for i in range(1, steps + 1):
            await self._send_cmd("Input.dispatchMouseEvent", {
                "type": "mouseMoved",
                "x": sx + (ex - sx) * i // steps,
                "y": sy + (ey - sy) * i // steps,
                "button": "left",
            })
        await self._send_cmd("Input.dispatchMouseEvent", {
            "type": "mouseReleased", "x": ex, "y": ey, "button": "left",
        })
        return f"Dragged ({sx},{sy})→({ex},{ey})"

    async def do_get_tabs(self) -> list[dict]:
        import urllib.request
        data = urllib.request.urlopen(f"http://localhost:{self.port}/json", timeout=3).read()
        return [
            {"id": t["id"], "title": t.get("title", ""), "url": t.get("url", "")}
            for t in json.loads(data) if t.get("type") == "page"
        ]

    async def do_switch_tab(self, target_id: str) -> bool:
        import urllib.request
        import websockets
        try:
            urllib.request.urlopen(f"http://localhost:{self.port}/json/activate/{target_id}", timeout=3)
            data = urllib.request.urlopen(f"http://localhost:{self.port}/json", timeout=3).read()
            for t in json.loads(data):
                if t.get("id") == target_id:
                    ws_url = t.get("webSocketDebuggerUrl")
                    if ws_url:
                        await self.disconnect()
                        self._ws = await websockets.connect(ws_url, max_size=50 * 1024 * 1024)
                        self._read_task = asyncio.create_task(self._read_loop())
                        self._target_id = target_id
                        await self._send_cmd("Page.enable")
                        await self._send_cmd("Runtime.enable")
                        return True
        except Exception:
            pass
        return False

    async def do_new_tab(self, url: str = "about:blank") -> str:
        result = await self._send_cmd("Target.createTarget", {"url": url})
        target_id = result.get("targetId", "")
        return f"Created tab {target_id}"

    async def do_close_tab(self, target_id: str) -> str:
        await self._send_cmd("Target.closeTarget", {"targetId": target_id})
        return f"Closed tab {target_id}"

    async def do_get_accessibility_tree(self, filter_type: str = "all") -> str:
        """Get accessibility tree via JS injection (CDP Accessibility domain is limited)."""
        js = """
        (() => {
            function walk(el, depth, maxDepth) {
                if (depth > maxDepth) return [];
                const results = [];
                const role = el.getAttribute && el.getAttribute('role') || el.tagName?.toLowerCase() || '';
                const name = el.getAttribute && (el.getAttribute('aria-label') || el.getAttribute('alt') || el.getAttribute('title') || el.textContent?.substring(0, 80)?.trim()) || '';
                const isInteractive = ['A','BUTTON','INPUT','SELECT','TEXTAREA'].includes(el.tagName) ||
                    el.getAttribute('role') === 'button' || el.getAttribute('role') === 'link' ||
                    el.getAttribute('tabindex') != null || el.onclick != null;
                const FILTER = '__FILTER__';
                if (name && (FILTER === 'all' || isInteractive)) {
                    const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
                    const x = rect ? Math.round(rect.x + rect.width/2) : 0;
                    const y = rect ? Math.round(rect.y + rect.height/2) : 0;
                    results.push({
                        ref: 'ref_' + results.length,
                        role: role,
                        name: name.substring(0, 100),
                        tag: el.tagName?.toLowerCase() || '',
                        type: el.type || '',
                        x: x, y: y,
                        interactive: isInteractive,
                    });
                }
                for (const child of (el.children || [])) {
                    results.push(...walk(child, depth + 1, maxDepth));
                }
                return results;
            }
            const items = walk(document.body, 0, 15);
            // Re-index refs
            items.forEach((item, i) => item.ref = 'ref_' + i);
            return items;
        })()
        """.replace("'__FILTER__'", f"'{filter_type}'")
        result = await self._send_cmd("Runtime.evaluate", {
            "expression": js, "returnByValue": True, "awaitPromise": False,
        })
        items = result.get("result", {}).get("value", [])
        if not items:
            return "No elements found"
        lines = []
        for item in items[:500]:
            line = f"{item['ref']} | {item.get('role','')} | {item.get('name','')}"
            if item.get('type'):
                line += f" | type={item['type']}"
            if item.get('interactive'):
                line += f" | ({item.get('x',0)},{item.get('y',0)})"
            lines.append(line)
        return "\n".join(lines)

    async def do_find_element(self, query: str) -> str:
        """Find elements matching a query by scanning the page."""
        js = f"""
        (() => {{
            const query = {json.dumps(query)}.toLowerCase();
            const results = [];
            const all = document.querySelectorAll('a, button, input, select, textarea, [role="button"], [role="link"], [onclick], [tabindex]');
            for (const el of all) {{
                const text = (el.textContent || '').trim().substring(0, 200);
                const label = el.getAttribute('aria-label') || el.getAttribute('alt') || el.getAttribute('title') || el.getAttribute('placeholder') || '';
                const combined = (text + ' ' + label).toLowerCase();
                if (combined.includes(query) || query.split(' ').every(w => combined.includes(w))) {{
                    const rect = el.getBoundingClientRect();
                    results.push({{
                        tag: el.tagName.toLowerCase(),
                        text: text.substring(0, 100),
                        label: label.substring(0, 100),
                        x: Math.round(rect.x + rect.width/2),
                        y: Math.round(rect.y + rect.height/2),
                        visible: rect.width > 0 && rect.height > 0,
                    }});
                }}
                if (results.length >= 20) break;
            }}
            return results;
        }})()
        """
        result = await self._send_cmd("Runtime.evaluate", {
            "expression": js, "returnByValue": True, "awaitPromise": False,
        })
        items = result.get("result", {}).get("value", [])
        if not items:
            return f"No elements found matching: {query}"
        lines = []
        for i, item in enumerate(items):
            vis = "visible" if item.get("visible") else "hidden"
            lines.append(
                f"ref_{i} | {item['tag']} | {item.get('text','') or item.get('label','')} "
                f"| ({item['x']},{item['y']}) | {vis}"
            )
        return "\n".join(lines)

    async def do_form_input(self, selector_or_coords: str, value: str) -> str:
        """Fill form input. selector_or_coords can be CSS selector or 'x,y' coordinates."""
        # Try as coordinates first
        if "," in selector_or_coords and all(p.strip().isdigit() for p in selector_or_coords.split(",")):
            x, y = [int(p.strip()) for p in selector_or_coords.split(",")]
            # Click to focus
            await self.do_click(x, y)
            await asyncio.sleep(0.1)
            # Select all and type
            await self.do_key("cmd+a")
            await self.do_type(value)
            return f"Filled value at ({x},{y})"
        else:
            return await self.evaluate(f"""
                (() => {{
                    const el = document.querySelector({json.dumps(selector_or_coords)});
                    if (!el) return 'Element not found';
                    el.focus();
                    el.value = {json.dumps(value)};
                    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                    return 'Filled value';
                }})()
            """)

    async def do_get_console(self, only_errors: bool = False) -> str:
        messages = []
        while not self._events.empty():
            try:
                ev = self._events.get_nowait()
                if ev.get("method") == "Runtime.consoleAPICalled":
                    level = ev.get("params", {}).get("type", "log")
                    if only_errors and level not in ("error", "warning"):
                        continue
                    args = ev.get("params", {}).get("args", [])
                    text = " ".join(
                        str(a.get("value", a.get("description", ""))) for a in args
                    )
                    messages.append(f"[{level}] {text}")
                elif ev.get("method") == "Runtime.exceptionThrown":
                    exc = ev.get("params", {}).get("exceptionDetails", {})
                    messages.append(f"[error] {exc.get('text', '')}")
            except Exception:
                break
        return "\n".join(messages) if messages else "No console messages"


# ---------------------------------------------------------------------------
# Unified backend
# ---------------------------------------------------------------------------

class ChromeBackend:
    """Manages native host and CDP backends with automatic fallback."""

    def __init__(self):
        self.native = NativeHostClient()
        self.cdp = CDPClient(port=int(os.environ.get("CHROME_CDP_PORT", "9222")))
        self.mode: str = "none"  # "native", "cdp", or "none"

    async def connect(self) -> str:
        # Try native host first (unless CDP is forced)
        if not os.environ.get("CHROME_FORCE_CDP"):
            if await self.native.connect():
                self.mode = "native"
                return "native"

        # Fallback to CDP
        if await self.cdp.connect():
            self.mode = "cdp"
            return "cdp"

        self.mode = "none"
        return "none"

    async def disconnect(self):
        await self.native.disconnect()
        await self.cdp.disconnect()

    @property
    def is_connected(self) -> bool:
        return self.mode != "none"


_backend = ChromeBackend()


def _check():
    if not _backend.is_connected:
        raise ConnectionError(
            "Not connected to Chrome.\n"
            "Option 1: Open Chrome with Claude extension side panel active.\n"
            "Option 2: Launch Chrome with: /Applications/Google\\ Chrome.app/Contents/MacOS/Google\\ Chrome --remote-debugging-port=9222"
        )


# ---------------------------------------------------------------------------
# Response helpers for native host
# ---------------------------------------------------------------------------

def _native_text(resp: dict) -> str:
    envelope = resp.get("result", resp)
    if "error" in envelope:
        err = envelope["error"]
        if isinstance(err, dict):
            return f"Error: {err.get('content', err.get('message', str(err)))}"
        return f"Error: {err}"
    result = envelope.get("result", envelope)
    content = result.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            item.get("text", json.dumps(item)) if isinstance(item, dict) else str(item)
            for item in content if not (isinstance(item, dict) and item.get("type") == "image")
        )
    return str(content)


def _native_content(resp: dict) -> list[dict]:
    envelope = resp.get("result", resp)
    result = envelope.get("result", envelope)
    content = result.get("content", "")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        blocks = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") in ("text", "image"):
                    blocks.append(item)
                else:
                    blocks.append({"type": "text", "text": json.dumps(item)})
            else:
                blocks.append({"type": "text", "text": str(item)})
        return blocks
    return [{"type": "text", "text": str(content)}]


# ---------------------------------------------------------------------------
# MCP Server + Tools
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(server: FastMCP):
    mode = await _backend.connect()
    if mode == "none":
        print(
            "WARNING: Could not connect to Chrome.\n"
            "  Native host: no active socket found\n"
            "  CDP: Chrome not reachable on port "
            f"{os.environ.get('CHROME_CDP_PORT', '9222')}\n"
            "Start Chrome with --remote-debugging-port=9222 or open Claude extension side panel.",
            file=sys.stderr,
        )
    else:
        print(f"Connected to Chrome via {mode}", file=sys.stderr)
    try:
        yield {}
    finally:
        await _backend.disconnect()


mcp = FastMCP(
    name="chrome-mcp-bridge",
    instructions=(
        "Control a real Chrome browser with cookies and login state intact. "
        "Tools: navigate, screenshot, click, type, find elements, read page, "
        "execute JavaScript, manage tabs, and more."
    ),
    lifespan=lifespan,
)


# ---- Navigation ----

@mcp.tool()
async def navigate(url: str) -> str:
    """Navigate the active tab to a URL."""
    _check()
    if _backend.mode == "native":
        return _native_text(await _backend.native.call_tool("navigate", {"url": url}))
    return await _backend.cdp.do_navigate(url)


# ---- Screenshot ----

@mcp.tool()
async def screenshot() -> list[TextContent | ImageContent]:
    """Take a screenshot of the active tab. Returns a JPEG image."""
    _check()
    if _backend.mode == "native":
        resp = await _backend.native.call_tool("computer", {"action": "screenshot"}, timeout=15)
        blocks = _native_content(resp)
        result = []
        for b in blocks:
            if b.get("type") == "image":
                src = b.get("source", {})
                result.append(ImageContent(
                    type="image",
                    data=src.get("data", ""),
                    mimeType=src.get("media_type", "image/jpeg"),
                ))
            else:
                result.append(TextContent(type="text", text=b.get("text", "")))
        return result
    img = await _backend.cdp.do_screenshot()
    return [ImageContent(
        type="image",
        data=img["source"]["data"],
        mimeType="image/jpeg",
    )]


# ---- Click ----

@mcp.tool()
async def click(
    coordinate: list[int] | None = None,
    ref: str | None = None,
    button: str = "left",
) -> str:
    """Click at coordinate [x,y] or on element ref. button: left/right/double."""
    _check()
    if _backend.mode == "native":
        action_map = {"left": "left_click", "right": "right_click", "double": "double_click"}
        args: dict[str, Any] = {"action": action_map.get(button, "left_click")}
        if coordinate:
            args["coordinate"] = coordinate
        if ref:
            args["ref"] = ref
        return _native_text(await _backend.native.call_tool("computer", args))
    if coordinate:
        count = 2 if button == "double" else 1
        return await _backend.cdp.do_click(coordinate[0], coordinate[1], button, count)
    return "Error: coordinate required in CDP mode"


# ---- Type ----

@mcp.tool()
async def type_text(text: str) -> str:
    """Type text using the keyboard."""
    _check()
    if _backend.mode == "native":
        return _native_text(
            await _backend.native.call_tool("computer", {"action": "type", "text": text})
        )
    return await _backend.cdp.do_type(text)


# ---- Key press ----

@mcp.tool()
async def key(keys: str) -> str:
    """Press key combination (e.g. 'Enter', 'cmd+a', 'ctrl+c')."""
    _check()
    if _backend.mode == "native":
        return _native_text(
            await _backend.native.call_tool("computer", {"action": "key", "text": keys})
        )
    return await _backend.cdp.do_key(keys)


# ---- Scroll ----

@mcp.tool()
async def scroll(coordinate: list[int], direction: str = "down", amount: int = 3) -> str:
    """Scroll at position. direction: up/down/left/right. amount: 1-10."""
    _check()
    if _backend.mode == "native":
        return _native_text(await _backend.native.call_tool("computer", {
            "action": "scroll", "coordinate": coordinate,
            "scroll_direction": direction, "scroll_amount": min(amount, 10),
        }))
    return await _backend.cdp.do_scroll(coordinate[0], coordinate[1], direction, amount)


# ---- Hover ----

@mcp.tool()
async def hover(coordinate: list[int]) -> str:
    """Hover mouse at [x,y] coordinates."""
    _check()
    if _backend.mode == "native":
        return _native_text(await _backend.native.call_tool("computer", {
            "action": "hover", "coordinate": coordinate,
        }))
    return await _backend.cdp.do_hover(coordinate[0], coordinate[1])


# ---- Drag ----

@mcp.tool()
async def drag(start: list[int], end: list[int]) -> str:
    """Drag from [x1,y1] to [x2,y2]."""
    _check()
    if _backend.mode == "native":
        return _native_text(await _backend.native.call_tool("computer", {
            "action": "left_click_drag", "start_coordinate": start, "coordinate": end,
        }))
    return await _backend.cdp.do_drag(start[0], start[1], end[0], end[1])


# ---- Wait ----

@mcp.tool()
async def wait(duration: float = 2.0) -> str:
    """Wait for duration seconds (max 10). Useful after navigation or clicks."""
    _check()
    dur = min(duration, 10)
    if _backend.mode == "native":
        return _native_text(await _backend.native.call_tool("computer", {
            "action": "wait", "duration": dur,
        }))
    await asyncio.sleep(dur)
    return f"Waited {dur}s"


# ---- Read page (accessibility tree) ----

@mcp.tool()
async def read_page(filter: str = "all") -> str:
    """Read accessibility tree. filter: 'all' or 'interactive' (only interactive elements)."""
    _check()
    if _backend.mode == "native":
        return _native_text(
            await _backend.native.call_tool("read_page", {"filter": filter}, timeout=30)
        )
    return await _backend.cdp.do_get_accessibility_tree(filter)


# ---- Get page text ----

@mcp.tool()
async def get_page_text() -> str:
    """Extract all text content from the current page."""
    _check()
    if _backend.mode == "native":
        return _native_text(
            await _backend.native.call_tool("get_page_text", {}, timeout=30)
        )
    return await _backend.cdp.evaluate("document.body.innerText")


# ---- Find elements ----

@mcp.tool()
async def find(query: str) -> str:
    """Find interactive elements by natural language description (e.g. 'login button')."""
    _check()
    if _backend.mode == "native":
        return _native_text(
            await _backend.native.call_tool("find", {"query": query}, timeout=30)
        )
    return await _backend.cdp.do_find_element(query)


# ---- Form input ----

@mcp.tool()
async def form_input(ref: str, value: str) -> str:
    """Set form field value. ref: element ref_id or CSS selector."""
    _check()
    if _backend.mode == "native":
        return _native_text(
            await _backend.native.call_tool("form_input", {"ref": ref, "value": value})
        )
    return await _backend.cdp.do_form_input(ref, value)


# ---- Tabs ----

@mcp.tool()
async def tabs_context() -> str:
    """List open browser tabs."""
    _check()
    if _backend.mode == "native":
        return _native_text(await _backend.native.call_tool("tabs_context", {}))
    tabs = await _backend.cdp.do_get_tabs()
    lines = [f"Open tabs ({len(tabs)}):"]
    for t in tabs:
        marker = " ←" if t["id"] == _backend.cdp._target_id else ""
        lines.append(f"  [{t['id'][:8]}] {t['title']} — {t['url']}{marker}")
    return "\n".join(lines)


@mcp.tool()
async def tabs_create(url: str = "about:blank") -> str:
    """Create a new browser tab."""
    _check()
    if _backend.mode == "native":
        return _native_text(await _backend.native.call_tool("tabs_create_mcp", {}))
    return await _backend.cdp.do_new_tab(url)


@mcp.tool()
async def tabs_close(tab_id: str = "") -> str:
    """Close a tab by its ID."""
    _check()
    if _backend.mode == "native":
        return _native_text(
            await _backend.native.call_tool("tabs_close_mcp", {"tabId": int(tab_id)})
        )
    return await _backend.cdp.do_close_tab(tab_id)


@mcp.tool()
async def tabs_switch(tab_id: str) -> str:
    """Switch to a different tab by ID (from tabs_context)."""
    _check()
    if _backend.mode == "native":
        return "Tab switching via native host not directly supported. Use tabs_context to see tabs."
    ok = await _backend.cdp.do_switch_tab(tab_id)
    return f"Switched to tab {tab_id}" if ok else f"Failed to switch to tab {tab_id}"


# ---- JavaScript ----

@mcp.tool()
async def javascript(code: str) -> str:
    """Execute JavaScript in the active tab and return the result."""
    _check()
    if _backend.mode == "native":
        return _native_text(await _backend.native.call_tool("javascript_tool", {
            "action": "javascript_exec", "text": code,
        }, timeout=30))
    return await _backend.cdp.evaluate(code)


# ---- Console messages ----

@mcp.tool()
async def read_console(only_errors: bool = False) -> str:
    """Read browser console messages. Set only_errors=true for errors only."""
    _check()
    if _backend.mode == "native":
        args: dict[str, Any] = {}
        if only_errors:
            args["onlyErrors"] = True
        return _native_text(
            await _backend.native.call_tool("read_console_messages", args)
        )
    return await _backend.cdp.do_get_console(only_errors)


# ---- File upload ----

@mcp.tool()
async def file_upload(paths: list[str], selector: str = "input[type=file]") -> str:
    """Upload local files to a file input element.

    Args:
        paths: List of absolute file paths
        selector: CSS selector of the file input (CDP mode)
    """
    _check()
    if _backend.mode == "native":
        return _native_text(
            await _backend.native.call_tool("file_upload", {"paths": paths}, timeout=60)
        )
    # CDP file upload via DOM.setFileInputFiles
    # First find the node
    doc = await _backend.cdp._send_cmd("DOM.getDocument")
    root_id = doc["root"]["nodeId"]
    result = await _backend.cdp._send_cmd("DOM.querySelector", {
        "nodeId": root_id, "selector": selector,
    })
    node_id = result.get("nodeId", 0)
    if not node_id:
        return f"File input not found: {selector}"
    await _backend.cdp._send_cmd("DOM.setFileInputFiles", {
        "nodeId": node_id, "files": paths,
    })
    return f"Uploaded {len(paths)} file(s)"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run(transport="stdio")
