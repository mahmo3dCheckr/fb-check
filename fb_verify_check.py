# -*- coding: utf-8 -*-
"""
Facebook Verification Badge Checker V1.2 (via Meta Ad Library)
---------------------------------------------------------------
Checks whether each Facebook page shows the blue verification badge,
by typing its page name in the Ad Library search box and reading the
advertiser suggestions (same steps you do by hand).

Statuses:
  VERIFIED      the page's @username appears with the badge
  NOT_VERIFIED  the page appears without the badge
  NOT_FOUND     the @username did not appear in the suggestions

Sends a Telegram alert only when a page's status changes since the
previous run (first run = baseline report). Use --report to always
send the full report.

Setup (once, in CMD):
  pip install playwright
  python -m playwright install chromium
  setx FB_BOT_TOKEN "your_bot_token"
  setx FB_CHAT_ID   "your_chat_id"
(open a new CMD window after setx)

Run (each run checks every page in PAGES):
  python fb_verify_check.py            -> check and alert on changes
  python fb_verify_check.py --report   -> check and send full report
  python fb_verify_check.py --show     -> show browser window (debugging)
"""

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

# ===== Pages to check =====
# (username without @, text to type in the search box)
# The search box matches page NAMES better than usernames, so type the
# page name (or part of it). The result is matched by @username.
PAGES = [
    ("medskyairways", "Medsky Airways"),
    ("masarat.ly", "Masarat Fintech"),
    ("andalusbnak", "Andalus Bank"),
    ("ah.alkhitouni", "اللواء عبد الحكيم الخيتوني"),
]

AD_LIBRARY_URL = (
    "https://www.facebook.com/ads/library/?active_status=all&ad_type=all"
    "&country=ALL&media_type=all&search_type=keyword_unordered&q=a"
)  # q= is needed: without it the page opens the country picker, not the search box
WAIT_FOR_RESULTS_SEC = 10   # max wait for suggestions per page
DELAY_BETWEEN_PAGES = 3     # seconds between pages (be gentle with Facebook)
STATE_FILE = Path(__file__).with_name("fb_verify_state.json")

BOT_TOKEN = os.environ.get("FB_BOT_TOKEN", "")
CHAT_ID = os.environ.get("FB_CHAT_ID", "")

# Reads the suggestions list: which @handles appear, and which of them
# have the 12x12 verification badge next to them.
READ_SUGGESTIONS_JS = r"""
() => {
  const handles = new Set();
  const verified = new Set();
  for (const li of document.querySelectorAll('li')) {
    if (!li.querySelector('img')) continue;
    for (const m of (li.innerText || '').matchAll(/@([\w.]+)/g)) {
      handles.add(m[1].toLowerCase());
    }
    for (const s of li.querySelectorAll('svg[viewBox="0 0 12 12"]')) {
      let n = s.parentElement;
      for (let i = 0; i < 6 && n && n !== li; i++) {
        const m = (n.innerText || '').match(/@([\w.]+)/);
        if (m) { verified.add(m[1].toLowerCase()); break; }
        n = n.parentElement;
      }
    }
  }
  return { handles: [...handles], verified: [...verified] };
}
"""

ICONS = {"VERIFIED": "✅", "NOT_VERIFIED": "⚪", "NOT_FOUND": "❓"}
LABELS_AR = {
    "VERIFIED": "موثقة",
    "NOT_VERIFIED": "غير موثقة",
    "NOT_FOUND": "لم تظهر في البحث",
}


def check_page(page, username, search_text):
    box = page.locator('input[type="search"]').first
    box.click()
    box.fill("")
    box.type(search_text, delay=60)

    target = username.lower()
    deadline = time.time() + WAIT_FOR_RESULTS_SEC
    data = {"handles": [], "verified": []}
    while time.time() < deadline:
        time.sleep(1)
        data = page.evaluate(READ_SUGGESTIONS_JS)
        if target in data["handles"]:
            break

    if target in data["verified"]:
        return "VERIFIED"
    if target in data["handles"]:
        return "NOT_VERIFIED"
    return "NOT_FOUND"


def send_telegram(text):
    if not BOT_TOKEN or not CHAT_ID:
        print("[!] FB_BOT_TOKEN / FB_CHAT_ID not set - Telegram skipped")
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    body = f"chat_id={quote(CHAT_ID)}&text={quote(text)}".encode()
    try:
        urlopen(Request(url, data=body), timeout=20).read()
    except Exception as e:
        print(f"[!] Telegram error: {e}")


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def main():
    full_report = "--report" in sys.argv
    show = "--show" in sys.argv
    old = load_state()
    results = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not show)
        ctx = browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
        page = ctx.new_page()
        page.goto(AD_LIBRARY_URL, wait_until="domcontentloaded")
        page.wait_for_selector('input[type="search"]', timeout=30000)

        for u, search_text in PAGES:
            status = "NOT_FOUND"
            for attempt in range(2):  # retry once: NOT_FOUND is often a slow load
                try:
                    status = check_page(page, u, search_text)
                except Exception as e:
                    print(f"[!] {u}: {e}")
                if status != "NOT_FOUND":
                    break
            results[u] = status
            print(f"{ICONS[results[u]]} @{u}: {results[u]}")
            time.sleep(DELAY_BETWEEN_PAGES)
        browser.close()

    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    # NOT_FOUND is usually a slow/blocked search, not a real change:
    # keep the last known status and do not alert on it.
    for u, s in list(results.items()):
        if s == "NOT_FOUND" and old.get(u) in ("VERIFIED", "NOT_VERIFIED"):
            print(f"[i] @{u}: not found this time, keeping last status {old[u]}")
            results[u] = old[u]

    changes = [u for u in results if u in old and old[u] != results[u]]

    if not old or full_report:
        lines = [f"📋 تقرير توثيق صفحات فيسبوك - {now}", ""]
        lines += [f"{ICONS[s]} @{u}: {LABELS_AR[s]}" for u, s in results.items()]
        send_telegram("\n".join(lines))
    elif changes:
        lines = [f"🚨 تغيّر في توثيق صفحات فيسبوك - {now}", ""]
        for u in changes:
            lines.append(f"📌 @{u}")
            lines.append(f"قبل: {ICONS[old[u]]} {LABELS_AR[old[u]]}")
            lines.append(f"الآن: {ICONS[results[u]]} {LABELS_AR[results[u]]}")
            lines.append("")
        send_telegram("\n".join(lines))

    STATE_FILE.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
