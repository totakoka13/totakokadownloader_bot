"""STS calculator driver test (step 2).

Fills the official STS calculator for ONE patient scenario per request
and returns the outcomes table and the clinical summary.
Safeguards: password required (STS_KEY), 20 s cooldown between runs,
one run at a time. Never enter names, IDs or dates. Not for bulk use.
"""
import json
import os
import re
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

URL = "https://acsdriskcalcm.research.sts.org"
PORT = int(os.environ.get("PORT", "10000"))
KEY = os.environ.get("STS_KEY", "")
ARGS = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
SHOT_PATH = "/tmp/case.png"
COOLDOWN = 20

SELECTS = [
    "Proc", "incidenc", "status", "gender", "racemulti", "payordata",
    "diabetes", "endocarditis", "ivdrugab", "alcohol", "tobaccouse",
    "chrlungd", "cvd", "heartfailtmg", "classnyh", "mcs",
    "cardsymptimeofadm", "miwhen", "numdisv", "vdinsufa", "vdinsufm",
    "vdinsuft", "arrhythatrfib", "arrhythafib", "arrhythaflutter",
    "arrhythvv", "arrhythsss", "arrhythsecond", "arrhyththird",
    "prvalveproc", "pocpci", "pocint",
]
MULTI = {"racemulti", "payordata", "mcs", "prvalveproc", "pocint"}
NUMBERS = [
    "ageN", "heightN", "weightN", "creatlstN", "hctN", "wbcN",
    "plateletsN", "hdef", "medadpidis",
]
CHECKS = [
    "vstrpr", "medacei48", "medgp", "medinotr", "medster", "medadp5days",
    "fhcad", "hypertn", "dialysis", "liverdis", "cancer", "mediastrad",
    "syncope", "unrespstat", "immsupp", "pneumonia", "slpapn", "hmo2",
    "pvd", "cvdpcarsurg", "cvdstenrt", "cvdstenlft", "carshock",
    "resusc", "stenleftmain", "laddiststenpercent", "vdstena",
    "vdstenm", "vdaoprimet",
]
GROUPS = ["prcvint"]
OUTCOMES = [
    "Operative Mortality", "Morbidity & Mortality", "Stroke",
    "Renal Failure", "Reoperation", "Prolonged Ventilation",
    "Deep Sternal Wound Infection", "Long Hospital Stay (>14 days)",
    "Short Hospital Stay (<6 days)",
]
ALL_KEYS = SELECTS + NUMBERS + CHECKS + GROUPS

LOCK = threading.Lock()
LAST = [0.0]

SET_SELECT = """([id, vals]) => {
  const el = window.jQuery('#' + id);
  el.selectpicker('val', vals);
  el.trigger('change');
}"""
READ_SELECT = "(id) => JSON.stringify(window.jQuery('#' + id).val())"
CLICK_CHECK = """(id) => {
  const e = document.getElementById(id);
  if (e && !e.checked) { e.click(); }
}"""


def block_heavy(route):
    if route.request.resource_type in ("image", "font", "media"):
        route.abort()
    else:
        route.continue_()


def settle(page, ms=600):
    page.wait_for_timeout(ms)
    try:
        page.wait_for_function(
            "!document.documentElement.classList.contains('shiny-busy')",
            timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(300)


def apply_fields(page, fields, notes):
    order = ["Proc"] + [k for k in fields if k != "Proc"]
    for key in order:
        if key not in fields:
            continue
        val = fields[key]
        if key in SELECTS:
            vals = val.split("|") if key in MULTI else [val]
            page.evaluate(SET_SELECT, [key, vals])
            settle(page, 400)
            got = page.evaluate(READ_SELECT, key)
            notes.append("%s -> %s" % (key, got))
        elif key in NUMBERS:
            page.fill("#" + key, val)
            page.keyboard.press("Tab")
            settle(page, 400)
            notes.append("%s = %s" % (key, val))
        elif key in CHECKS:
            if val in ("1", "true", "yes", "on"):
                page.evaluate(CLICK_CHECK, key)
                settle(page, 300)
                notes.append("%s checked" % key)
        elif key in GROUPS:
            for v in val.split("|"):
                page.locator("#%s button" % key, has_text=v).first.click()
                settle(page, 300)
            notes.append("%s -> %s" % (key, val))


def parse_results(body):
    start = body.find("PERIOPERATIVE OUTCOME")
    tail = body[start:] if start >= 0 else body
    out = {}
    for name in OUTCOMES:
        m = re.search(re.escape(name) + r"\s*([<>~]?\s*[0-9.]+\s*%)", tail)
        out[name] = m.group(1).replace(" ", "") if m else None
    pm = re.search(r"Procedure Type:\s*([^\n]+)", body)
    k = body.find("Simulated Patient Summary")
    return {
        "procedure": pm.group(1).strip() if pm else None,
        "outcomes": out,
        "summary": body[k:k + 2500].strip() if k >= 0 else "",
    }


def run_case(fields):
    from playwright.sync_api import sync_playwright

    notes = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=ARGS)
        try:
            page = browser.new_page(viewport={"width": 430, "height": 900})
            page.route("**/*", block_heavy)
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2000)
            accept = page.get_by_text("Accept", exact=True)
            if accept.count():
                accept.first.click(timeout=10000)
            page.wait_for_selector("#Proc", state="attached", timeout=30000)
            settle(page, 1500)
            apply_fields(page, fields, notes)
            page.wait_for_function(
                "document.body.innerText.includes('Operative Mortality')",
                timeout=30000)
            settle(page, 1500)
            body = page.inner_text("body")
            page.screenshot(path=SHOT_PATH, full_page=True)
        finally:
            browser.close()
    return parse_results(body), notes


def format_result(res, notes):
    lines = ["Procedure type: %s" % res["procedure"], ""]
    for name, val in res["outcomes"].items():
        lines.append("%s: %s" % (name, val))
    lines += ["", "--- clinical summary ---", res["summary"],
              "", "--- fields applied ---"] + notes
    return "\n".join(lines)


INDEX = (
    "<html><body style='font-family:sans-serif'><h3>STS driver test</h3>"
    "<p>Use: /case?key=YOURKEY&amp;Proc=Isolated%20AVR</p>"
    "<p>Check: Isolated AVR with nothing else should show about 0.414% "
    "mortality (as in your earlier screenshot).</p>"
    "<p><a href='/shot'>Last screenshot</a></p>"
    "<p>Field names: " + ", ".join(ALL_KEYS) + "</p></body></html>"
)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, ctype, body):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _text(self, code, text):
        self._send(code, "text/plain; charset=utf-8", text)

    def do_HEAD(self):
        self._send(200, "text/html; charset=utf-8", INDEX)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/case":
                self.handle_case(q)
            elif u.path == "/shot" and os.path.exists(SHOT_PATH):
                if not KEY or q.get("key") != KEY:
                    self._text(403, "key required: /shot?key=YOURKEY")
                    return
                with open(SHOT_PATH, "rb") as f:
                    self._send(200, "image/png", f.read())
            else:
                self._send(200, "text/html; charset=utf-8", INDEX)
        except Exception:
            self._text(500, traceback.format_exc())

    def handle_case(self, q):
        if not KEY:
            self._text(403, "Set the STS_KEY environment variable first.")
            return
        if q.pop("key", None) != KEY:
            self._text(403, "Wrong or missing key.")
            return
        bad = [k for k in q if k not in ALL_KEYS]
        if bad or "Proc" not in q:
            self._text(400, "Need Proc. Unknown fields: %s" % bad)
            return
        if not LOCK.acquire(blocking=False):
            self._text(429, "A run is already in progress.")
            return
        try:
            wait = COOLDOWN - (time.time() - LAST[0])
            if wait > 0:
                self._text(429, "Please wait %d s." % int(wait))
                return
            LAST[0] = time.time()
            res, notes = run_case(q)
            self._text(200, format_result(res, notes))
        finally:
            LOCK.release()


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
