#!/usr/bin/env python3
"""
Smoke test for Chrome MCP Bridge.

Starts Chrome with --remote-debugging-port=9222, then tests each MCP tool
via CDP backend to ensure they work end-to-end.

Usage:
  python3 tests/smoke_test.py
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CDP_PORT = 9222
TEST_URL = "https://example.com"


def wait_for_cdp(port: int, timeout: float = 15.0) -> bool:
    """Wait until Chrome CDP endpoint is reachable."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            data = urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=2).read()
            info = json.loads(data)
            print(f"  Chrome version: {info.get('Browser', 'unknown')}")
            return True
        except Exception:
            time.sleep(0.5)
    return False


def start_chrome(port: int) -> subprocess.Popen | None:
    """Start Chrome with remote debugging enabled."""
    # Check if CDP is already available
    try:
        urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=2)
        print(f"[OK] Chrome CDP already running on port {port}")
        return None  # Already running
    except Exception:
        pass

    if not os.path.exists(CHROME_PATH):
        print(f"[FAIL] Chrome not found at {CHROME_PATH}")
        return None

    print(f"Starting Chrome with --remote-debugging-port={port}...")
    proc = subprocess.Popen(
        [
            CHROME_PATH,
            f"--remote-debugging-port={port}",
            "--no-first-run",
            "--no-default-browser-check",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    if wait_for_cdp(port):
        print("[OK] Chrome started with CDP")
        return proc
    else:
        print("[FAIL] Chrome started but CDP not reachable")
        proc.terminate()
        return None


async def run_tests():
    """Run smoke tests against the MCP server's CDP backend."""
    os.environ["CHROME_CDP_PORT"] = str(CDP_PORT)
    os.environ["CHROME_FORCE_CDP"] = "1"

    from chrome_mcp_server import CDPClient

    cdp = CDPClient(port=CDP_PORT)

    results = []

    def record(name: str, passed: bool, detail: str = ""):
        status = "PASS" if passed else "FAIL"
        results.append((name, passed, detail))
        print(f"  [{status}] {name}" + (f" — {detail}" if detail else ""))

    # --- Test 1: Connect ---
    print("\n=== Test: CDP Connect ===")
    try:
        ok = await cdp.connect()
        record("cdp_connect", ok, f"connected={ok}")
    except Exception as e:
        record("cdp_connect", False, str(e))
        print("\nCannot proceed without CDP connection.")
        return results

    # --- Test 2: Navigate ---
    print("\n=== Test: Navigate ===")
    try:
        res = await cdp.do_navigate(TEST_URL)
        record("navigate", "example.com" in res.lower() or "navigated" in res.lower(), res)
    except Exception as e:
        record("navigate", False, str(e))

    await asyncio.sleep(1)

    # --- Test 3: Screenshot ---
    print("\n=== Test: Screenshot ===")
    try:
        img = await cdp.do_screenshot()
        has_data = len(img.get("source", {}).get("data", "")) > 100
        record("screenshot", has_data, f"data_len={len(img.get('source', {}).get('data', ''))}")
    except Exception as e:
        record("screenshot", False, str(e))

    # --- Test 4: Get page text ---
    print("\n=== Test: Get Page Text ===")
    try:
        text = await cdp.evaluate("document.body.innerText")
        has_text = len(text) > 10
        record("get_page_text", has_text, f"len={len(text)}, preview={text[:80]!r}")
    except Exception as e:
        record("get_page_text", False, str(e))

    # --- Test 5: JavaScript execution ---
    print("\n=== Test: JavaScript ===")
    try:
        res = await cdp.evaluate("1 + 1")
        record("javascript", res == "2", f"result={res!r}")
    except Exception as e:
        record("javascript", False, str(e))

    # --- Test 6: Get tabs ---
    print("\n=== Test: Tabs Context ===")
    try:
        tabs = await cdp.do_get_tabs()
        has_tabs = len(tabs) > 0
        record("tabs_context", has_tabs, f"count={len(tabs)}")
    except Exception as e:
        record("tabs_context", False, str(e))

    # --- Test 7: Accessibility tree ---
    print("\n=== Test: Accessibility Tree ===")
    try:
        tree = await cdp.do_get_accessibility_tree("all")
        has_nodes = len(tree) > 10
        record("accessibility_tree", has_nodes, f"len={len(tree)}, preview={tree[:100]!r}")
    except Exception as e:
        record("accessibility_tree", False, str(e))

    # --- Test 8: Find element ---
    print("\n=== Test: Find Element ===")
    try:
        found = await cdp.do_find_element("More information")
        has_result = "ref_" in found or "No elements" in found
        record("find_element", has_result, f"preview={found[:100]!r}")
    except Exception as e:
        record("find_element", False, str(e))

    # --- Test 9: Click ---
    print("\n=== Test: Click ===")
    try:
        res = await cdp.do_click(100, 100)
        record("click", "clicked" in res.lower(), res)
    except Exception as e:
        record("click", False, str(e))

    # --- Test 10: Type ---
    print("\n=== Test: Type ===")
    try:
        res = await cdp.do_type("hello")
        record("type", "typed" in res.lower(), res)
    except Exception as e:
        record("type", False, str(e))

    # --- Test 11: Key press ---
    print("\n=== Test: Key Press ===")
    try:
        res = await cdp.do_key("Enter")
        record("key_press", "pressed" in res.lower(), res)
    except Exception as e:
        record("key_press", False, str(e))

    # --- Test 12: Scroll ---
    print("\n=== Test: Scroll ===")
    try:
        res = await cdp.do_scroll(100, 300, "down", 3)
        record("scroll", "scrolled" in res.lower(), res)
    except Exception as e:
        record("scroll", False, str(e))

    # --- Test 13: Hover ---
    print("\n=== Test: Hover ===")
    try:
        res = await cdp.do_hover(200, 200)
        record("hover", "hovered" in res.lower(), res)
    except Exception as e:
        record("hover", False, str(e))

    # --- Test 14: New tab ---
    print("\n=== Test: New Tab ===")
    try:
        res = await cdp.do_new_tab("about:blank")
        record("new_tab", "created" in res.lower(), res)
    except Exception as e:
        record("new_tab", False, str(e))

    # --- Test 15: Form input via CSS selector ---
    print("\n=== Test: Form Input ===")
    # Navigate to a page with a form first
    try:
        await cdp.do_navigate("data:text/html,<input id='test' type='text'>")
        await asyncio.sleep(0.5)
        res = await cdp.do_form_input("#test", "smoke test value")
        # Verify value was set
        val = await cdp.evaluate("document.getElementById('test').value")
        record("form_input", val == "smoke test value", f"result={res}, value={val!r}")
    except Exception as e:
        record("form_input", False, str(e))

    # --- Test 16: MCP server startup (import and lifespan) ---
    print("\n=== Test: MCP Server Import ===")
    try:
        from chrome_mcp_server import mcp as mcp_server
        record("mcp_import", mcp_server is not None, f"name={mcp_server.name}")
    except Exception as e:
        record("mcp_import", False, str(e))

    # Cleanup
    await cdp.disconnect()

    return results


def main():
    chrome_proc = start_chrome(CDP_PORT)

    try:
        results = asyncio.run(run_tests())
    finally:
        if chrome_proc:
            print("\nStopping Chrome...")
            chrome_proc.terminate()
            try:
                chrome_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                chrome_proc.kill()

    # Summary
    passed = sum(1 for _, p, _ in results if p)
    failed = sum(1 for _, p, _ in results if not p)
    total = len(results)

    print(f"\n{'='*50}")
    print(f"SMOKE TEST RESULTS: {passed}/{total} passed, {failed} failed")
    print(f"{'='*50}")

    if failed > 0:
        print("\nFailed tests:")
        for name, p, detail in results:
            if not p:
                print(f"  - {name}: {detail}")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
