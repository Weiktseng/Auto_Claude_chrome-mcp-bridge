#!/usr/bin/env python3
"""
E2E test using Playwright + our CDPClient.

Tests all MCP tool capabilities: buttons, forms, scroll, a11y tree,
tab management, JS execution, error detection.

Usage:
  # Chrome must be running with --remote-debugging-port=9222
  python3 tests/test_e2e_playwright.py
"""

import asyncio
import json
import os
import sys
import traceback
import urllib.parse

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from chrome_mcp_server import CDPClient

CDP_PORT = int(os.environ.get("CHROME_CDP_PORT", "9222"))


def make_data_url(html: str) -> str:
    """Create a properly encoded data: URL from HTML."""
    return "data:text/html;charset=utf-8," + urllib.parse.quote(html, safe="")


# ---- Test HTML pages ----

BUTTONS_HTML = """<!DOCTYPE html><html><head><title>Button Test</title></head><body>
<h1>Button Tests</h1>
<button id="btn1" onclick="document.getElementById('result').textContent='btn1 clicked'">Click Me</button>
<button id="btn2" onclick="document.getElementById('result').textContent='btn2 clicked'">Submit Action</button>
<button id="btn3" disabled>Disabled Button</button>
<a id="link1" href="javascript:void(0)" onclick="document.getElementById('result').textContent='link clicked'">Test Link</a>
<div id="result" style="margin-top:20px;font-weight:bold;"></div>
</body></html>"""

FORM_HTML = """<!DOCTYPE html><html><head><title>Form Test</title></head><body>
<h1>Form Submission Test</h1>
<form id="testform" onsubmit="event.preventDefault();document.getElementById('formresult').textContent=JSON.stringify({name:this.fname.value,email:this.femail.value,msg:this.fmessage.value,cat:this.fcategory.value})">
<input type="text" name="fname" id="fname" placeholder="Full Name"><br>
<input type="email" name="femail" id="femail" placeholder="Email"><br>
<select name="fcategory" id="fcategory">
<option value="">Select...</option><option value="bug">Bug Report</option><option value="feature">Feature Request</option>
</select><br>
<textarea name="fmessage" id="fmessage" placeholder="Your message"></textarea><br>
<input type="checkbox" name="agree" id="fagree"> I agree<br>
<input type="radio" name="priority" value="low" id="plow"> Low
<input type="radio" name="priority" value="high" id="phigh"> High<br>
<button type="submit" id="fsubmit">Submit Form</button>
</form>
<div id="formresult" style="margin-top:20px;font-weight:bold;"></div>
</body></html>"""

JS_ERRORS_HTML = """<!DOCTYPE html><html><head><title>JS Error Test</title>
<script>
console.log("page loaded");
console.warn("test warning");
console.error("intentional test error");
setTimeout(function(){undefinedFunction();},100);
</script></head><body>
<h1>JS Error Test Page</h1>
<p>This page has intentional console errors for testing.</p>
</body></html>"""

SCROLL_HTML = """<!DOCTYPE html><html><head><title>Scroll Test</title>
<style>.item{height:200px;border:1px solid #ccc;margin:10px;display:flex;align-items:center;justify-content:center;font-size:24px;}</style>
</head><body><h1>Scroll Test</h1>""" + "".join(
    f'<div class="item" id="item{i}">Item {i}</div>' for i in range(20)
) + """<script>window.addEventListener('scroll',function(){document.title='scrollY='+Math.round(window.scrollY);});</script>
</body></html>"""

INTERACTIVE_HTML = """<!DOCTYPE html><html><head><title>Interactive Elements</title></head><body>
<h1>Interactive Elements Test</h1>
<nav><a href="javascript:void(0)">Home</a> | <a href="javascript:void(0)">About</a> | <a href="javascript:void(0)">Contact</a></nav>
<button id="action-btn" aria-label="Perform action">Action</button>
<input type="text" id="search" placeholder="Search..." aria-label="Search input">
<select id="options"><option>Option A</option><option>Option B</option></select>
<div role="button" tabindex="0" id="custom-btn" onclick="this.textContent='custom clicked'">Custom Role Button</div>
</body></html>"""


class TestResults:
    def __init__(self):
        self.results = []
        self.current_page = ""

    def record(self, name: str, passed: bool, detail: str = ""):
        self.results.append((self.current_page, name, passed, detail))
        icon = "\u2705" if passed else "\u274c"
        print(f"  [{icon}] {name}" + (f" \u2014 {detail[:120]}" if detail else ""))

    def section(self, title: str):
        self.current_page = title
        print(f"\n{'='*60}\n  {title}\n{'='*60}")

    def summary(self):
        passed = sum(1 for _, _, p, _ in self.results if p)
        failed = sum(1 for _, _, p, _ in self.results if not p)
        total = len(self.results)
        print(f"\n{'='*60}")
        print(f"  E2E RESULTS: {passed}/{total} passed, {failed} failed")
        print(f"{'='*60}")
        if failed:
            print("\n  FAILURES:")
            for page, name, p, detail in self.results:
                if not p:
                    print(f"    [{page}] {name}: {detail}")
        return failed


def test_with_playwright(R: TestResults):
    """Test using Playwright connected to Chrome via CDP."""
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://localhost:{CDP_PORT}")
        context = browser.contexts[0] if browser.contexts else browser.new_context()

        # ---- Button Tests ----
        R.section("Playwright: Buttons")
        page = context.new_page()
        js_errors = []
        page.on("pageerror", lambda err: js_errors.append(str(err)))
        page.goto(make_data_url(BUTTONS_HTML))
        page.wait_for_load_state("domcontentloaded")

        page.click("#btn1")
        result = page.text_content("#result")
        R.record("click_button_1", result == "btn1 clicked", f"result={result!r}")

        page.click("#btn2")
        result = page.text_content("#result")
        R.record("click_button_2", result == "btn2 clicked", f"result={result!r}")

        page.click("#link1")
        result = page.text_content("#result")
        R.record("click_link", result == "link clicked", f"result={result!r}")

        try:
            page.click("#btn3", timeout=1000)
            R.record("disabled_btn_blocked", False, "click succeeded on disabled button")
        except Exception:
            R.record("disabled_btn_blocked", True, "correctly blocked")

        R.record("no_js_errors", len(js_errors) == 0, f"errors={js_errors}")
        page.close()

        # ---- Form Tests ----
        R.section("Playwright: Forms")
        page = context.new_page()
        js_errors = []
        page.on("pageerror", lambda err: js_errors.append(str(err)))
        page.goto(make_data_url(FORM_HTML))
        page.wait_for_load_state("domcontentloaded")

        page.fill("#fname", "Test User")
        R.record("fill_name", page.input_value("#fname") == "Test User")

        page.fill("#femail", "test@example.com")
        R.record("fill_email", page.input_value("#femail") == "test@example.com")

        page.select_option("#fcategory", "feature")
        R.record("select_dropdown", page.input_value("#fcategory") == "feature")

        page.fill("#fmessage", "Test message for demo.")
        R.record("fill_textarea", page.input_value("#fmessage") == "Test message for demo.")

        page.check("#fagree")
        R.record("check_checkbox", page.is_checked("#fagree"))

        page.check("#phigh")
        R.record("select_radio", page.is_checked("#phigh"))

        page.click("#fsubmit")
        result = page.text_content("#formresult")
        R.record("form_submit", "Test User" in (result or "") and "test@example.com" in (result or ""),
                 f"result={result!r}")

        R.record("no_js_errors", len(js_errors) == 0, f"errors={js_errors}")
        page.close()

        # ---- JS Error Detection ----
        R.section("Playwright: JS Errors")
        page = context.new_page()
        js_errors = []
        console_msgs = []
        page.on("pageerror", lambda err: js_errors.append(str(err)))
        page.on("console", lambda msg: console_msgs.append((msg.type, msg.text)))
        page.goto(make_data_url(JS_ERRORS_HTML))
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(500)

        R.record("detect_log", any(t == "log" for t, _ in console_msgs),
                 f"found={[m for t,m in console_msgs if t=='log']}")
        R.record("detect_warn", any(t == "warning" for t, _ in console_msgs),
                 f"found={[m for t,m in console_msgs if t=='warning']}")
        R.record("detect_error", any(t == "error" for t, _ in console_msgs),
                 f"found={[m for t,m in console_msgs if t=='error']}")
        R.record("detect_exception", len(js_errors) > 0,
                 f"exceptions={js_errors[:2]}")
        page.close()

        # ---- Scroll Test ----
        R.section("Playwright: Scroll")
        page = context.new_page()
        js_errors = []
        page.on("pageerror", lambda err: js_errors.append(str(err)))
        page.goto(make_data_url(SCROLL_HTML))
        page.wait_for_load_state("domcontentloaded")

        page.mouse.wheel(0, 500)
        page.wait_for_timeout(300)
        scroll_y = page.evaluate("window.scrollY")
        R.record("scroll_down", scroll_y > 0, f"scrollY={scroll_y}")

        page.evaluate("document.getElementById('item15').scrollIntoView()")
        page.wait_for_timeout(300)
        R.record("scroll_to_element", page.is_visible("#item15"))

        R.record("no_js_errors", len(js_errors) == 0, f"errors={js_errors}")
        page.close()

        # ---- Interactive Elements / Accessibility ----
        R.section("Playwright: Interactive/A11y")
        page = context.new_page()
        js_errors = []
        page.on("pageerror", lambda err: js_errors.append(str(err)))
        page.goto(make_data_url(INTERACTIVE_HTML))
        page.wait_for_load_state("domcontentloaded")

        btns = page.get_by_role("button").all()
        R.record("find_buttons_by_role", len(btns) >= 2, f"count={len(btns)}")

        links = page.get_by_role("link").all()
        R.record("find_links_by_role", len(links) >= 3, f"count={len(links)}")

        page.click("#custom-btn")
        R.record("click_custom_role_btn", page.text_content("#custom-btn") == "custom clicked")

        page.fill("#search", "test query")
        R.record("fill_search_input", page.input_value("#search") == "test query")

        R.record("no_js_errors", len(js_errors) == 0, f"errors={js_errors}")
        page.close()

        browser.close()


async def test_with_cdp_client(R: TestResults):
    """Test our CDPClient against the same pages."""
    cdp = CDPClient(port=CDP_PORT)

    R.section("CDPClient: Connect & Navigate")
    ok = await cdp.connect()
    R.record("cdp_connect", ok)
    if not ok:
        return

    # Navigate to button test page
    btn_url = make_data_url(BUTTONS_HTML)
    await cdp.do_navigate(btn_url)
    await asyncio.sleep(1)

    # Screenshot
    R.section("CDPClient: Screenshot")
    img = await cdp.do_screenshot()
    data_len = len(img.get("source", {}).get("data", ""))
    R.record("screenshot", data_len > 100, f"data_len={data_len}")

    title = await cdp.evaluate("document.title")
    R.record("page_loaded", title == "Button Test", f"title={title!r}")

    # Button click via coordinates
    R.section("CDPClient: Buttons")
    found = await cdp.do_find_element("Click Me")
    R.record("find_button", "ref_" in found, found[:100])

    try:
        lines = found.strip().split("\n")
        coord_part = [p.strip() for p in lines[0].split("|") if "(" in p and ")" in p][0]
        coords = coord_part.strip("()").split(",")
        bx, by = int(coords[0]), int(coords[1])
        await cdp.do_click(bx, by)
        await asyncio.sleep(0.3)
        result = await cdp.evaluate("document.getElementById('result').textContent")
        R.record("click_btn_coords", result == "btn1 clicked", f"result={result!r}")
    except Exception as e:
        R.record("click_btn_coords", False, str(e))

    # Form tests
    R.section("CDPClient: Forms")
    form_url = make_data_url(FORM_HTML)
    await cdp.do_navigate(form_url)
    await asyncio.sleep(1)

    title = await cdp.evaluate("document.title")
    R.record("form_page_loaded", title == "Form Test", f"title={title!r}")

    await cdp.do_form_input("#fname", "CDP Test User")
    val = await cdp.evaluate("document.getElementById('fname').value")
    R.record("form_input_name", val == "CDP Test User", f"value={val!r}")

    await cdp.do_form_input("#femail", "cdp@test.com")
    val = await cdp.evaluate("document.getElementById('femail').value")
    R.record("form_input_email", val == "cdp@test.com", f"value={val!r}")

    await cdp.do_form_input("#fmessage", "Automated test")
    val = await cdp.evaluate("document.getElementById('fmessage').value")
    R.record("form_input_textarea", val == "Automated test", f"value={val!r}")

    await cdp.evaluate(
        "document.getElementById('fcategory').value='bug';"
        "document.getElementById('fcategory').dispatchEvent(new Event('change',{bubbles:true}))"
    )
    val = await cdp.evaluate("document.getElementById('fcategory').value")
    R.record("select_dropdown", val == "bug", f"value={val!r}")

    await cdp.evaluate(
        "document.getElementById('fagree').checked=true;"
        "document.getElementById('fagree').dispatchEvent(new Event('change',{bubbles:true}))"
    )
    val = await cdp.evaluate("document.getElementById('fagree').checked")
    R.record("checkbox", val == "true", f"checked={val!r}")

    found = await cdp.do_find_element("Submit Form")
    try:
        lines = found.strip().split("\n")
        coord_part = [p.strip() for p in lines[0].split("|") if "(" in p and ")" in p][0]
        coords = coord_part.strip("()").split(",")
        sx, sy = int(coords[0]), int(coords[1])
        await cdp.do_click(sx, sy)
        await asyncio.sleep(0.5)
        result = await cdp.evaluate("document.getElementById('formresult').textContent")
        R.record("form_submit", "CDP Test User" in result, f"result={result!r}")
    except Exception as e:
        R.record("form_submit", False, str(e))

    # Accessibility tree
    R.section("CDPClient: Accessibility Tree")
    interactive_url = make_data_url(INTERACTIVE_HTML)
    await cdp.do_navigate(interactive_url)
    await asyncio.sleep(1)

    tree_all = await cdp.do_get_accessibility_tree("all")
    R.record("a11y_all", len(tree_all) > 50 and "ref_" in tree_all,
             f"len={len(tree_all)}, lines={tree_all.count(chr(10))+1}")

    tree_int = await cdp.do_get_accessibility_tree("interactive")
    R.record("a11y_interactive", "ref_" in tree_int and len(tree_int) > 20,
             f"len={len(tree_int)}, lines={tree_int.count(chr(10))+1}")

    found = await cdp.do_find_element("action")
    R.record("find_action_btn", "ref_" in found, found[:100])

    found = await cdp.do_find_element("Search")
    R.record("find_search", "ref_" in found, found[:100])

    # Page text
    R.section("CDPClient: Page Text & JS")
    text = await cdp.evaluate("document.body.innerText")
    R.record("page_text", "Interactive Elements" in text, f"len={len(text)}")

    R.record("js_arithmetic", await cdp.evaluate("2+2") == "4")
    R.record("js_json", '"ok"' in await cdp.evaluate("JSON.stringify({ok:true})"))
    R.record("js_bool_true", await cdp.evaluate("true") == "true")
    R.record("js_bool_false", await cdp.evaluate("false") == "false")

    # Keyboard & Mouse
    R.section("CDPClient: Keyboard & Mouse")
    R.record("key_tab", "pressed" in (await cdp.do_key("Tab")).lower())
    R.record("key_combo", "pressed" in (await cdp.do_key("cmd+a")).lower())
    R.record("type_text", "typed" in (await cdp.do_type("hello")).lower())
    R.record("hover", "hovered" in (await cdp.do_hover(100, 100)).lower())

    # Scroll
    R.section("CDPClient: Scroll")
    scroll_url = make_data_url(SCROLL_HTML)
    await cdp.do_navigate(scroll_url)
    await asyncio.sleep(1)

    await cdp.do_scroll(400, 300, "down", 5)
    await asyncio.sleep(0.5)
    scroll_y = await cdp.evaluate("window.scrollY")
    R.record("scroll_down", float(scroll_y) > 0, f"scrollY={scroll_y}")

    await cdp.do_scroll(400, 300, "up", 5)
    await asyncio.sleep(0.5)
    scroll_y2 = await cdp.evaluate("window.scrollY")
    R.record("scroll_up", float(scroll_y2) < float(scroll_y),
             f"before={scroll_y}, after={scroll_y2}")

    # Tab management
    R.section("CDPClient: Tabs")
    tabs_before = await cdp.do_get_tabs()
    R.record("get_tabs", len(tabs_before) >= 1, f"count={len(tabs_before)}")

    res = await cdp.do_new_tab("about:blank")
    R.record("new_tab", "created" in res.lower(), res)

    tabs_after = await cdp.do_get_tabs()
    R.record("tab_created", len(tabs_after) > len(tabs_before),
             f"{len(tabs_before)} -> {len(tabs_after)}")

    if len(tabs_after) > len(tabs_before):
        new_ids = [t["id"] for t in tabs_after if t["id"] not in [t2["id"] for t2 in tabs_before]]
        if new_ids:
            res = await cdp.do_close_tab(new_ids[0])
            R.record("close_tab", "closed" in res.lower(), res)

    # Console / JS errors
    R.section("CDPClient: Console")
    error_url = make_data_url(JS_ERRORS_HTML)
    await cdp.do_navigate(error_url)
    await asyncio.sleep(1)

    console = await cdp.do_get_console(only_errors=False)
    R.record("console_all", console != "No console messages", f"output={console[:150]!r}")

    # Drag
    R.section("CDPClient: Drag")
    R.record("drag", "dragged" in (await cdp.do_drag(100, 100, 300, 300)).lower())

    await cdp.disconnect()


def main():
    R = TestResults()

    print("\n" + "=" * 60)
    print("  PHASE 1: Playwright Tests")
    print("=" * 60)
    try:
        test_with_playwright(R)
    except Exception as e:
        print(f"\n  PLAYWRIGHT ERROR: {e}")
        traceback.print_exc()

    print("\n" + "=" * 60)
    print("  PHASE 2: CDPClient Tests")
    print("=" * 60)
    try:
        asyncio.run(test_with_cdp_client(R))
    except Exception as e:
        print(f"\n  CDP CLIENT ERROR: {e}")
        traceback.print_exc()

    failed = R.summary()
    return 1 if failed > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
