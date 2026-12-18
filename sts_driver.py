"""Drives the official STS calculator for ONE patient scenario.

Used by the Telegram bot. Never enter names, IDs or dates.
Not for bulk use: the bot enforces a cooldown between runs.
"""
import json
import re

URL = "https://acsdriskcalcm.research.sts.org"
ARGS = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
SHOT_PATH = "/tmp/case.png"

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
READ_CHECK = "(id) => { const e = document.getElementById(id); " \
             "return !!(e && e.checked); }"


def block_heavy(route):
    if route.request.resource_type in ("image", "font", "media"):
        route.abort()
    else:
        route.continue_()


def settle(page, ms=500):
    page.wait_for_timeout(ms)
    try:
        page.wait_for_function(
            "!document.documentElement.classList.contains('shiny-busy')",
            timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(250)


def apply_fields(page, fields):
    """Set every field; return the list of fields that did not take."""
    failed = []
    order = ["Proc"] + [k for k in fields if k != "Proc"]
    for key in order:
        if key not in fields:
            continue
        val = fields[key]
        try:
            if key in SELECTS:
                vals = val.split("|") if key in MULTI else [val]
                page.evaluate(SET_SELECT, [key, vals])
                settle(page, 350)
                got = json.loads(page.evaluate(READ_SELECT, key)) or []
                if not all(v in got for v in vals):
                    failed.append(key)
            elif key in NUMBERS:
                page.fill("#" + key, val, timeout=8000)
                page.keyboard.press("Tab")
                settle(page, 350)
            elif key in CHECKS:
                if val in ("1", "true", "yes", "on"):
                    page.evaluate(CLICK_CHECK, key)
                    settle(page, 300)
                    if not page.evaluate(READ_CHECK, key):
                        failed.append(key)
            elif key in GROUPS:
                for v in val.split("|"):
                    page.locator("#%s button" % key,
                                 has_text=v).first.click(timeout=8000)
                    settle(page, 300)
        except Exception:
            failed.append(key)
    return failed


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
    """Return (results dict, list of fields that could not be set)."""
    from playwright.sync_api import sync_playwright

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
            failed = apply_fields(page, fields)
            page.wait_for_function(
                "document.body.innerText.includes('Operative Mortality')",
                timeout=30000)
            settle(page, 1500)
            body = page.inner_text("body")
            page.screenshot(path=SHOT_PATH, full_page=True)
        finally:
            browser.close()
    return parse_results(body), failed
