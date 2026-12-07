"""Q3 Accessibility & usability tests in a real browser (Playwright + axe-core).

Standard: WCAG 2.2 level AA (axe tags wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa).
Also checks keyboard operability, focus visibility, error identification
(WCAG 3.3.1), and reflow at 320 px width (WCAG 1.4.10).
Raw axe results are written to evidence/accessibility/ for the report.
Traceability: REQ-UI-01 / RISK-08
"""
import json
import os
import shutil
import threading
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from app.db import connect
from app.seed import seed
from tests.conftest import FIXED_NOW, PASSWORDS

pytestmark = pytest.mark.a11y

playwright = pytest.importorskip("playwright.sync_api")
AXE = Path(__file__).parent / "vendor" / "axe.min.js"
OUT = Path(os.environ.get("A11Y_OUT", "evidence/accessibility"))
CHROME = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

PAGES = {
    "staff1": ["/", "/equipment", "/equipment/1", "/bookings", "/faults"],
    "admin": ["/", "/equipment/new", "/maintenance", "/equipment/3", "/equipment/1/edit", "/faults"],
    "tech1": ["/maintenance", "/faults", "/equipment/3"],
}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    from app import create_app
    db = str(tmp_path_factory.mktemp("a11y") / "a11y.sqlite")
    app = create_app({"DATABASE": db, "SECRET_KEY": "a11y", "CLOCK": lambda: FIXED_NOW})
    c = connect(db)
    seed(c, FIXED_NOW)
    c.close()
    srv = make_server("127.0.0.1", 0, app)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        kwargs = {"args": ["--no-sandbox"]}
        if CHROME:
            kwargs["executable_path"] = CHROME
        b = p.chromium.launch(**kwargs)
        yield b
        b.close()


def logged_in_page(browser, server, user, **ctx):
    page = browser.new_context(locale="en-GB", bypass_csp=True, **ctx).new_page()
    page.goto(f"{server}/login")
    page.fill("#username", user)
    page.fill("#password", PASSWORDS[user] if user in PASSWORDS else "")
    page.click("button[type=submit]")
    page.wait_for_url(f"{server}/")
    return page


def run_axe(page):
    page.add_script_tag(path=str(AXE))
    return page.evaluate("tags => axe.run(document, {runOnly: {type: 'tag', values: tags}})", WCAG_TAGS)


CASES = [(u, p) for u, paths in PAGES.items() for p in paths] + [(None, "/login")]


@pytest.mark.parametrize("user,path", CASES, ids=[f"{u or 'anon'}:{p}" for u, p in CASES])
def test_axe_wcag_aa(browser, server, user, path):
    if user:
        page = logged_in_page(browser, server, user)
    else:
        # bypass_csp: our CSP (correctly) blocks injected scripts, including axe itself.
        page = browser.new_context(bypass_csp=True).new_page()
    page.goto(server + path)
    res = run_axe(page)
    OUT.mkdir(parents=True, exist_ok=True)
    name = f"{user or 'anon'}_{path.strip('/').replace('/', '_') or 'home'}.json"
    (OUT / name).write_text(json.dumps({"url": path, "violations": res["violations"],
                                        "passes": len(res["passes"]), "incomplete": len(res["incomplete"])},
                                       indent=2))
    summary = [(v["id"], v["impact"], len(v["nodes"])) for v in res["violations"]]
    assert not summary, f"axe violations on {path}: {summary}"
    page.context.close()


def test_skip_link_is_first_tab_stop_and_works(browser, server):
    page = logged_in_page(browser, server, "staff1")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.textContent.trim()") == "Skip to main content"
    page.keyboard.press("Enter")
    assert page.url.endswith("#main")
    page.context.close()


def test_focus_is_visible_on_interactive_elements(browser, server):
    page = logged_in_page(browser, server, "staff1")
    page.goto(server + "/equipment")
    page.focus("#q")
    outline = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
    assert outline not in ("none", ""), "no visible focus indicator"
    page.context.close()


def test_booking_can_be_completed_with_keyboard_only(browser, server):
    page = logged_in_page(browser, server, "staff1")
    page.goto(server + "/equipment/2")
    page.focus("#start_time")
    page.keyboard.type("17112026")
    page.keyboard.press("Tab")
    page.keyboard.type("1400")
    page.focus("#end_time")
    page.keyboard.type("17112026")
    page.keyboard.press("Tab")
    page.keyboard.type("1500")
    page.focus("#purpose")
    page.keyboard.type("Keyboard test")
    page.keyboard.press("Enter")
    page.wait_for_load_state()
    msg = page.locator(".flash").first.inner_text()
    assert "Booking confirmed" in msg, msg
    page.context.close()


def test_error_messages_identified_and_announced(browser, server):
    """WCAG 3.3.1: errors are identified in text and exposed to assistive tech."""
    page = logged_in_page(browser, server, "staff1")
    page.goto(server + "/equipment/2")
    page.fill("#description", "short")
    page.evaluate("document.querySelector('#description').removeAttribute('minlength')")
    page.click("text=Report fault")
    alert = page.locator("[role=alert]")
    assert alert.count() == 1 and "at least 10 characters" in alert.inner_text()
    page.context.close()


def test_reflow_at_320px_has_no_horizontal_scroll(browser, server):
    """WCAG 1.4.10 Reflow: content usable at 320 CSS px without 2-D scrolling."""
    page = logged_in_page(browser, server, "admin", viewport={"width": 320, "height": 640})
    results = {}
    for path in ["/", "/equipment", "/equipment/1", "/maintenance"]:
        page.goto(server + path)
        results[path] = page.evaluate("document.documentElement.scrollWidth")
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / "reflow_320_maintenance.png"), full_page=True)
    too_wide = {p: w for p, w in results.items() if w > 320}
    assert not too_wide, f"horizontal scrolling at 320px: {too_wide}"
    page.context.close()


def test_scrollable_tables_are_keyboard_reachable(browser, server):
    """Follow-on from DEF-07: a horizontally scrollable region must be focusable (WCAG 2.1.1)."""
    page = logged_in_page(browser, server, "admin", viewport={"width": 320, "height": 640})
    page.goto(server + "/maintenance")
    wrap = page.locator(".table-wrap").first
    assert wrap.get_attribute("tabindex") == "0" and wrap.get_attribute("role") == "region"
    wrap.focus()
    page.keyboard.press("ArrowRight")
    assert page.evaluate("document.activeElement.classList.contains('table-wrap')")
    page.context.close()


def test_maintenance_form_errors_are_announced(browser, server):
    """WCAG 3.3.1 on the new scheduling form: submitting empty identifies the error in text."""
    page = logged_in_page(browser, server, "admin")
    page.goto(server + "/maintenance")
    page.click("button:has-text('Schedule')")
    alert = page.locator("[role=alert], .field-error").first
    assert "Choose the equipment" in alert.inner_text()
    assert page.locator("#m-equipment").get_attribute("aria-invalid") == "true"
    res = run_axe(page)
    assert not [(v["id"], v["impact"]) for v in res["violations"]]
    page.context.close()


def test_row_buttons_have_distinct_accessible_names(browser, server):
    """Several 'Start'/'Resolve' buttons in one table must be distinguishable for screen-reader users."""
    page = logged_in_page(browser, server, "admin")
    page.goto(server + "/faults")
    names = page.eval_on_selector_all("td button", "els => els.map(e => e.textContent.trim())")
    assert names and len(names) == len(set(names)), names
    page.context.close()
