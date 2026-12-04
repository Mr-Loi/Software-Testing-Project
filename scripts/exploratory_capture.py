"""Exploratory-testing helper: runs the seeded app, logs in as each role and
captures full-page screenshots of each screen (plus specific probes) into
evidence/exploratory/<label>/ for charter-based review."""
import os
import shutil
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("LABTRACK_HASH_METHOD", "pbkdf2:sha256:1000")
from datetime import datetime
from tempfile import mkdtemp

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from app import create_app
from app.db import connect
from app.seed import seed

NOW = datetime(2026, 11, 16, 9, 0)
label = sys.argv[1] if len(sys.argv) > 1 else "run"
out = f"evidence/exploratory/{label}"; os.makedirs(out, exist_ok=True)
db = os.path.join(mkdtemp(), "x.sqlite")
app = create_app({"DATABASE": db, "SECRET_KEY": "x", "CLOCK": lambda: NOW})
c = connect(db); seed(c, NOW); c.close()
srv = make_server("127.0.0.1", 0, app); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
PW = {"admin": "Admin#2026", "staff1": "Staff#2026", "tech1": "Tech#2026"}
with sync_playwright() as p:
    chrome = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")
    # Falls back to Playwright's own Chromium (python -m playwright install chromium) on Windows/macOS.
    b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox"]) if chrome else p.chromium.launch()
    for user, paths in {"staff1": ["/", "/equipment/1", "/equipment/999", "/maintenance"],
                        "admin": ["/", "/equipment", "/equipment/3", "/maintenance"]}.items():
        pg = b.new_context(locale="en-GB", viewport={"width": 1100, "height": 800}).new_page()
        pg.goto(base + "/login"); pg.fill("#username", user); pg.fill("#password", PW[user]); pg.click("button[type=submit]")
        for path in paths:
            pg.goto(base + path)
            pg.screenshot(path=f"{out}/{user}_{path.strip('/').replace('/','_') or 'home'}.png", full_page=True)
        if user == "staff1":
            # Probe: book the slot that seed data already holds -> conflict message wording
            pg.goto(base + "/equipment/1")
            pg.fill("#start_time", "2026-11-17T10:30"); pg.fill("#end_time", "2026-11-17T11:00")
            pg.click("text=Book"); pg.screenshot(path=f"{out}/staff1_booking_conflict.png", full_page=True)
    b.close()
srv.shutdown(); print("saved to", out)
