#!/usr/bin/env python3
"""
Chrome MCP Bridge — Demo Script

Demonstrates browser automation:
  1. Navigate to httpbin.org/forms/post
  2. Screenshot the form
  3. Find form fields
  4. Fill in the form using CSS selectors
  5. Submit the form
  6. Screenshot the result

Prerequisites:
  - Chrome running with: ./scripts/start-chrome-debug.sh
  - CHROME_CDP_PORT=9222 (default)

Usage:
  CHROME_CDP_PORT=9222 python3 scripts/demo.py
"""

import asyncio
import base64
import json
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.chrome_mcp_server import CDPClient


async def save_screenshot(cdp: CDPClient, filename: str) -> str:
    """Take a screenshot and save to file. Returns the path."""
    result = await cdp.do_screenshot()
    data = result["source"]["data"]
    out_dir = os.path.join(os.path.dirname(__file__), "..", "demo_output")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, filename)
    with open(path, "wb") as f:
        f.write(base64.b64decode(data))
    return os.path.abspath(path)


async def main():
    port = int(os.environ.get("CHROME_CDP_PORT", "9222"))
    cdp = CDPClient(port=port)

    print(f"Connecting to Chrome on port {port}...")
    if not await cdp.connect():
        print("ERROR: Cannot connect to Chrome CDP.")
        print("  Run: ./scripts/start-chrome-debug.sh")
        sys.exit(1)
    print("Connected!\n")

    try:
        # Step 1: Navigate
        print("Step 1: Navigate to httpbin.org/forms/post")
        await cdp.do_navigate("https://httpbin.org/forms/post")
        await asyncio.sleep(2)  # wait for page load
        print("  Done.\n")

        # Step 2: Screenshot the form
        print("Step 2: Screenshot the form")
        path = await save_screenshot(cdp, "01_form.jpg")
        print(f"  Saved: {path}\n")

        # Step 3: Find form fields
        print("Step 3: Find interactive elements")
        tree = await cdp.do_get_accessibility_tree("interactive")
        print(f"  Found elements:\n{tree}\n")

        # Step 4: Fill in the form using CSS selectors
        print("Step 4: Fill form fields")

        await cdp.do_form_input('input[name="custname"]', "Chrome MCP Bridge Demo")
        print("  Filled: Customer Name = 'Chrome MCP Bridge Demo'")

        await cdp.do_form_input('input[name="custtel"]', "0900123456")
        print("  Filled: Telephone = '0900123456'")

        await cdp.do_form_input('input[name="custemail"]', "demo@example.com")
        print("  Filled: Email = 'demo@example.com'")

        # Select pizza size via JS (radio button)
        await cdp.evaluate("""
            document.querySelector('input[name="size"][value="medium"]').checked = true;
        """)
        print("  Selected: Size = medium")

        # Check a topping
        await cdp.evaluate("""
            document.querySelector('input[name="topping"][value="cheese"]').checked = true;
        """)
        print("  Checked: Topping = cheese")

        await cdp.do_form_input('input[name="delivery"]', "13:00")
        print("  Filled: Delivery Time = '13:00'")

        await cdp.do_form_input('textarea[name="comments"]', "Automated by Chrome MCP Bridge!")
        print("  Filled: Comments\n")

        # Screenshot after filling
        print("Step 5: Screenshot filled form")
        path = await save_screenshot(cdp, "02_filled.jpg")
        print(f"  Saved: {path}\n")

        # Step 6: Submit the form by clicking the submit button
        print("Step 6: Submit the form")
        # Use JS to find and click submit
        await cdp.evaluate("document.querySelector('button[type=\"submit\"], input[type=\"submit\"]').click()")
        await asyncio.sleep(2)
        print("  Form submitted.\n")

        # Step 7: Screenshot result
        print("Step 7: Screenshot the result")
        path = await save_screenshot(cdp, "03_result.jpg")
        print(f"  Saved: {path}\n")

        # Step 8: Read result page text
        print("Step 8: Read result page")
        text = await cdp.evaluate("document.body.innerText")
        print(f"  Page content:\n{text}\n")

        print("=" * 50)
        print("Demo complete! Screenshots saved in demo_output/")
        print("=" * 50)

    finally:
        await cdp.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
