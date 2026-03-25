#!/usr/bin/env python3
"""
Smoke test for the MCP server's stdio interface.
Sends newline-delimited JSON-RPC messages to the MCP server process.
"""

import asyncio
import json
import os
import sys

SERVER_SCRIPT = os.path.join(os.path.dirname(__file__), "..", "src", "chrome_mcp_server.py")


async def test_mcp_stdio():
    """Test MCP server via stdio transport (newline-delimited JSON)."""
    env = os.environ.copy()
    env["CHROME_CDP_PORT"] = "9222"
    env["CHROME_FORCE_CDP"] = "1"

    proc = await asyncio.create_subprocess_exec(
        sys.executable, SERVER_SCRIPT,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        limit=10 * 1024 * 1024,  # 10MB buffer for large responses (screenshots)
    )

    results = []

    async def send_rpc(method: str, params: dict | None = None, req_id: int = 1) -> dict:
        msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params:
            msg["params"] = params
        line = json.dumps(msg) + "\n"
        proc.stdin.write(line.encode("utf-8"))
        await proc.stdin.drain()

        # Read response line
        resp_line = await asyncio.wait_for(proc.stdout.readline(), timeout=30)
        if not resp_line:
            raise ConnectionError("Server closed stdout")
        return json.loads(resp_line.decode("utf-8"))

    async def send_notification(method: str, params: dict | None = None):
        msg = {"jsonrpc": "2.0", "method": method}
        if params:
            msg["params"] = params
        line = json.dumps(msg) + "\n"
        proc.stdin.write(line.encode("utf-8"))
        await proc.stdin.drain()

    def record(name: str, passed: bool, detail: str = ""):
        status = "PASS" if passed else "FAIL"
        results.append((name, passed, detail))
        print(f"  [{status}] {name}" + (f" — {detail}" if detail else ""))

    try:
        # Wait for server to connect to Chrome
        await asyncio.sleep(3)

        # Step 1: Initialize
        print("\n=== MCP Initialize ===")
        resp = await send_rpc("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "smoke-test", "version": "1.0"},
        }, req_id=1)
        has_name = resp.get("result", {}).get("serverInfo", {}).get("name") == "chrome-mcp-bridge"
        record("initialize", has_name, json.dumps(resp.get("result", {}).get("serverInfo", {})))

        # Step 2: Send initialized notification
        await send_notification("notifications/initialized")
        await asyncio.sleep(0.5)

        # Step 3: List tools
        print("\n=== MCP List Tools ===")
        resp = await send_rpc("tools/list", {}, req_id=2)
        tools = resp.get("result", {}).get("tools", [])
        tool_names = [t["name"] for t in tools]
        expected = ["navigate", "screenshot", "click", "type_text", "javascript", "tabs_context", "find"]
        found = [t for t in expected if t in tool_names]
        record("list_tools", len(found) >= 5, f"found {len(tool_names)} tools: {tool_names}")

        # Step 4: Call navigate tool
        print("\n=== MCP Call: navigate ===")
        resp = await send_rpc("tools/call", {
            "name": "navigate",
            "arguments": {"url": "https://example.com"},
        }, req_id=3)
        content = resp.get("result", {}).get("content", [])
        text = content[0].get("text", "") if content else ""
        record("call_navigate", "navigated" in text.lower() or "example" in text.lower(), text[:100])

        await asyncio.sleep(1)

        # Step 5: Call screenshot tool
        print("\n=== MCP Call: screenshot ===")
        resp = await send_rpc("tools/call", {
            "name": "screenshot",
            "arguments": {},
        }, req_id=4)
        content = resp.get("result", {}).get("content", [])
        has_image = any(c.get("type") == "image" for c in content)
        record("call_screenshot", has_image, f"content_types={[c.get('type') for c in content]}")

        # Step 6: Call javascript tool
        print("\n=== MCP Call: javascript ===")
        resp = await send_rpc("tools/call", {
            "name": "javascript",
            "arguments": {"code": "document.title"},
        }, req_id=5)
        content = resp.get("result", {}).get("content", [])
        text = content[0].get("text", "") if content else ""
        record("call_javascript", "example" in text.lower(), text[:100])

        # Step 7: Call tabs_context
        print("\n=== MCP Call: tabs_context ===")
        resp = await send_rpc("tools/call", {
            "name": "tabs_context",
            "arguments": {},
        }, req_id=6)
        content = resp.get("result", {}).get("content", [])
        text = content[0].get("text", "") if content else ""
        record("call_tabs_context", "tab" in text.lower() or "example" in text.lower(), text[:150])

        # Step 8: Call find
        print("\n=== MCP Call: find ===")
        resp = await send_rpc("tools/call", {
            "name": "find",
            "arguments": {"query": "More information"},
        }, req_id=7)
        content = resp.get("result", {}).get("content", [])
        text = content[0].get("text", "") if content else ""
        record("call_find", len(text) > 5, text[:150])

        # Step 9: Call read_page
        print("\n=== MCP Call: read_page ===")
        resp = await send_rpc("tools/call", {
            "name": "read_page",
            "arguments": {"filter": "interactive"},
        }, req_id=8)
        content = resp.get("result", {}).get("content", [])
        text = content[0].get("text", "") if content else ""
        record("call_read_page", len(text) > 5, text[:150])

        # Step 10: Call get_page_text
        print("\n=== MCP Call: get_page_text ===")
        resp = await send_rpc("tools/call", {
            "name": "get_page_text",
            "arguments": {},
        }, req_id=9)
        content = resp.get("result", {}).get("content", [])
        text = content[0].get("text", "") if content else ""
        record("call_get_page_text", "example" in text.lower(), text[:150])

    except asyncio.TimeoutError:
        record("timeout", False, "Server did not respond within 30s")
    except Exception as e:
        import traceback
        record("unexpected_error", False, f"{e}\n{traceback.format_exc()}")
    finally:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            proc.kill()

    # Read server stderr
    stderr_data = b""
    try:
        stderr_data = await asyncio.wait_for(proc.stderr.read(), timeout=2)
    except Exception:
        pass
    if stderr_data:
        print(f"\n--- Server stderr ---\n{stderr_data.decode()[:500]}")

    # Summary
    passed = sum(1 for _, p, _ in results if p)
    failed = sum(1 for _, p, _ in results if not p)
    total = len(results)

    print(f"\n{'='*50}")
    print(f"MCP STDIO SMOKE TEST: {passed}/{total} passed, {failed} failed")
    print(f"{'='*50}")

    if failed:
        print("\nFailed:")
        for name, p, detail in results:
            if not p:
                print(f"  - {name}: {detail}")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(test_mcp_stdio()))
