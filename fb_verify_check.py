# -*- coding: utf-8 -*-
"""
Facebook Verification Badge Checker V1.1 (via Meta Ad Library)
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
