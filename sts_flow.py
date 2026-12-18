"""Telegram flow: asks the STS calculator questions, runs the official
calculator through sts_driver, and returns only the outcomes table and
the clinical summary. Decision support only."""
import asyncio
import logging
import os
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

import sts_driver

log = logging.getLogger("sts_flow")
STS = 11
COOLDOWN = 20
LOCK = asyncio.Lock()
LAST = [0.0]
ALLOWED = {
    int(x) for x in os.environ.get("ALLOWED_IDS", "").replace(" ", "")
    .split(",") if x.isdigit()
}
LE = "\u2264"
GE = "\u2265"


def O(*vals):
    return [(v, v) for v in vals]


def one(k, q, opts, when=None, need=False):
    return dict(t="one", k=k, q=q, opts=opts, when=when, need=need)


def many(k, q, opts, when=None, mx=None):
    return dict(t="many", k=k, q=q, opts=opts, when=when, mx=mx)


def number(k, q, lo, hi, when=None):
    return dict(t="num", k=k, q=q, lo=lo, hi=hi, when=when)


def checks(k, q, items, when=None):
    return dict(t="checks", k=k, q=q, opts=items, when=when)


NONE_REM_REC = O("None", "Remote", "Recent")
REGURG = O("None", "Trivial/Trace", "Mild", "Moderate", "Severe",
           "Unknown")
MV_PROCS = ("Isolated MVR", "MV Repair", "Isolated Primary MR Repair",
            "MV Repair + CABG", "MVR + CABG")

PROC = [
    ("Isolated CABG", "Isolated CABG"),
    ("Isolated AVR", "Isolated AVR"),
    ("Isolated MVR", "Isolated MVR"),
    ("AVR + CABG", "AVR + CABG"),
    ("MVR + CABG", "MVR + CABG"),
    ("MV Repair", "MV Repair - any etiology"),
    ("Isolated Primary MR Repair", "MV Repair for primary MR"),
    ("MV Repair + CABG", "MV Repair + CABG"),
]

PREV_VALVE = O(
    "Aortic valve balloon valvotomy/valvuloplasty",
    "Aortic valve repair, surgical",
    "Aortic valve replacement, surgical",
    "Mitral valve balloon valvotomy/valvuloplasty",
    "Mitral valve commissurotomy, surgical",
    "Mitral valve repair, surgical",
    "Mitral valve replacement, surgical",
    "Tricuspid valve balloon valvotomy/valvuloplasty",
    "Tricuspid valve repair, surgical",
    "Tricuspid valve replacement, surgical",
    "Tricuspid valvectomy",
    "Pulmonary valve balloon valvotomy/valvuloplasty",
    "Pulmonary valve repair, surgical",
    "Pulmonary valve replacement, surgical",
    "Pulmonary valvectomy",
    "Other valve procedure",
)
PREV_PCI = O(
    "At this facility %s 6 hours" % LE,
    "At this facility > 6 hours",
    "At this facility timing unknown",
    "Not at this facility %s 6 hours" % LE,
    "Not at this facility > 6 hours",
    "Not at this facility timing unknown",
    "Not during this episode of care",
)
PREV_OTHER = O(
    "Ablation, catheter, atrial arrhythmia",
    "Ablation, catheter, other or unknown",
    "Ablation, catheter, ventricular arrhythmia",
    "Ablation, surgical, atrial arrhythmia",
    "Ablation, surgical, other or unknown",
    "Aneurysmectomy, LV",
    "Aortic procedure, arch",
    "Aortic procedure, ascending",
    "Aortic procedure, descending",
    "Aortic procedure, root",
    "Aortic procedure, thoracoabdominal",
    "Aortic Procedure, TEVAR",
    "Aortic root procedure, valve sparing",
    "Atrial appendage obliteration, left, surgical",
    "Atrial appendage obliteration, left, transcatheter",
    "Cardiac Tumor",
    "Cardioversion(s)",
    "Closure device, atrial septal defect",
    "Closure device, ventricular septal defect",
    "Congenital cardiac repair, surgical",
    "ECMO",
    "Myectomy (not congenital)",
    "Permanent Pacemaker",
    "Pericardial window / Pericardiocentesis",
    "Pericardiectomy",
    "Implantable Cardioverter Defibrillator (ICD) with or without pacer",
    "Pulmonary Thromboembolectomy",
    "Total Artificial Heart (TAH)",
    "Transmyocardial Laser Revascularization (TMR)",
    "Transplant heart & lung",
    "Transplant, heart",
    "Transplant, lung(s)",
    "Ventricular Assist Device (VAD), BiVAD",
    "Ventricular Assist Device (VAD), left",
    "Ventricular Assist Device (VAD), right",
    "Other Cardiac Intervention (not listed)",
)


def has_prev(name):
    return lambda f: name in f.get("prcvint", "").split("|")


STEPS = [
    one("Proc", "Planned surgery?", PROC, need=True),
    checks("tv", "Concomitant tricuspid repair?",
           [("vstrpr", "Concomitant tricuspid repair")],
           when=lambda f: f.get("Proc") in MV_PROCS),
    one("incidenc", "Surgery incidence?", O(
        "First CV surgery", "ReOp#1 CV surgery", "ReOp#2 CV surgery",
        "ReOp#3 CV surgery", "ReOp%s4 CV surgery" % GE)),
    one("status", "Surgical priority?", O(
        "Elective", "Urgent", "Emergent", "Emergent Salvage")),
    one("gender", "Sex?", O("Male", "Female")),
    number("ageN", "Age (years)?", 18, 110),
    number("heightN", "Height (cm)?", 100, 230),
    number("weightN", "Weight (kg)?", 30, 250),
    many("racemulti", "Race (select all that apply)?", O(
        "White", "Black/African American", "Asian", "Am Indian/Alaskan",
        "Hawaiian/Pacific Islander", "Hispanic", "Other")),
    many("payordata", "Payor/insurance (max 2)?", O(
        "None / self", "Medicare (any)", "Medicaid (any)", "Commercial",
        "HMO", "Military", "Non-U.S. Plan", "Other"), mx=2),
    number("creatlstN", "Creatinine (mg/dL)?", 0.1, 20),
    number("hctN", "Hematocrit (%)?", 10, 65),
    number("wbcN", "WBC count (10^3/uL)?", 0.5, 100),
    number("plateletsN", "Platelet count (cells/uL, e.g. 250000)?",
           5000, 2000000),
    checks("meds", "Preoperative medications (tap to select):", [
        ("medacei48", "ACE inhibitors/ARBs <= 48 hrs"),
        ("medgp", "GP IIb/IIIa inhibitor <= 24 hrs"),
        ("medinotr", "Inotropes <= 48 hrs"),
        ("medster", "Steroids <= 24 hrs"),
        ("medadp5days", "ADP inhibitors <= 5 days")]),
    number("medadpidis", "ADP inhibitor: days since last dose?", 0, 30,
           when=lambda f: f.get("medadp5days") == "1"),
    one("diabetes", "Diabetes?", O(
        "No", "Yes, Diet Only", "Yes, Oral", "Yes, Insulin",
        "Yes, Other SubQ", "Yes, Other Control", "Yes, No Control Method",
        "Yes, Unknown Control", "Unknown")),
    checks("comorb", "Risk factors / comorbidities (tap to select):", [
        ("fhcad", "Family history of CAD"),
        ("hypertn", "Hypertension"),
        ("dialysis", "Dialysis"),
        ("liverdis", "Liver disease"),
        ("cancer", "Cancer <= 5 yrs"),
        ("mediastrad", "Mediastinal radiation"),
        ("syncope", "Syncope"),
        ("unrespstat", "Unresponsive state"),
        ("immsupp", "Immunocompromised")]),
    one("endocarditis", "Endocarditis?", O(
        "No", "Yes, treated", "Yes, active", "Yes, unknown")),
    one("ivdrugab", "Illicit drug use?", O("No", "Yes", "Unknown")),
    one("alcohol", "Alcohol use?", O(
        "None", "%s 1 drink/week" % LE, "2-7 drinks/week",
        "%s 8 drinks/week" % GE, "Unknown")),
    one("tobaccouse", "Tobacco use?", O(
        "Never smoker", "Current smoker", "Former smoker",
        "Smoking status unknown")),
    one("chrlungd", "Chronic lung disease?", O(
        "No", "Mild", "Moderate", "Severe", "Severity Unknown",
        "Unknown")),
    checks("pulm", "Pulmonary (tap to select):", [
        ("pneumonia", "Recent pneumonia"),
        ("slpapn", "Sleep apnea"),
        ("hmo2", "Home O2")]),
    one("cvd", "Cerebrovascular disease?", O(
        "No", "CVA %s 30 days" % LE, "CVA > 30 days", "CVA timing unk",
        "TIA", "Other CVD")),
    checks("vasc", "Vascular (tap to select):", [
        ("pvd", "Peripheral artery disease"),
        ("cvdpcarsurg", "Prior carotid surgery"),
        ("cvdstenrt", "Right carotid stenosis >= 80%"),
        ("cvdstenlft", "Left carotid stenosis >= 80%")]),
    one("heartfailtmg", "Heart failure?", O(
        "None", "Yes - Acute", "Yes - Chronic", "Yes - Both")),
    one("classnyh", "NYHA class?", O(
        "Class I", "Class II", "Class III", "Class IV")),
    many("mcs", "Preoperative mechanical circulatory support?", O(
        "Catheter based device", "ECMO (any)", "IABP", "Other")),
    number("hdef", "Ejection fraction (%)?", 5, 85),
    checks("cardstat", "Cardiac status (tap to select):", [
        ("carshock", "Cardiogenic shock"),
        ("resusc", "Resuscitation <= 1 hr")]),
    one("cardsymptimeofadm", "Primary coronary symptom?", O(
        "None/Other", "Stable Angina", "Unstable Angina",
        "Non-ST Elevation MI", "STEMI")),
    one("miwhen", "Myocardial infarction - when?", O(
        "No MI", "%s 6 Hrs" % LE, "6 < Hrs < 24", "1 to 7 Days",
        "8 to 21 Days", "> 21 Days", "Unknown time", "Unknown")),
    one("numdisv", "Number of diseased vessels?", O(
        "None", "One", "Two", "Three")),
    checks("covalve", "Coronary and valve findings (tap to select):", [
        ("stenleftmain", "Left main stenosis >= 50%"),
        ("laddiststenpercent", "Proximal LAD stenosis >= 70%"),
        ("vdstena", "Aortic stenosis"),
        ("vdstenm", "Mitral stenosis"),
        ("vdaoprimet", "Aortic root abscess")]),
    one("vdinsufa", "Aortic regurgitation?", REGURG),
    one("vdinsufm", "Mitral regurgitation?", REGURG),
    one("vdinsuft", "Tricuspid regurgitation?", REGURG),
    one("arrhythatrfib", "Atrial fibrillation?", NONE_REM_REC),
    one("arrhythafib", "Atrial fibrillation type?",
        O("Paroxysmal", "Persistent", "Unknown"),
        when=lambda f: f.get("arrhythatrfib") in ("Remote", "Recent")),
    one("arrhythaflutter", "Atrial flutter?", NONE_REM_REC),
    one("arrhythvv", "V. tach / V. fib?", NONE_REM_REC),
    one("arrhythsss", "Sick sinus syndrome?", NONE_REM_REC),
    one("arrhythsecond", "2nd degree block?", NONE_REM_REC),
    one("arrhyththird", "3rd degree block?", NONE_REM_REC),
    many("prcvint", "Previous cardiac interventions (select all that "
         "apply)?", O("CABG", "Valve", "PCI", "Other")),
    many("prvalveproc", "Previous valve procedures?", PREV_VALVE,
         when=has_prev("Valve")),
    one("pocpci", "Previous PCI - where and when?", PREV_PCI,
        when=has_prev("PCI")),
    many("pocint", "Previous other cardiac interventions?", PREV_OTHER,
         when=has_prev("Other")),
]


def btn(text, data):
    return InlineKeyboardButton(text, callback_data=data)


def markup(step, i, cur):
    t = step["t"]
    rows = []
    if t == "one":
        for n, (val, lab) in enumerate(step["opts"]):
            rows.append([btn(lab, "sts:o:%d:%d" % (i, n))])
    elif t in ("many", "checks"):
        for n, (val, lab) in enumerate(step["opts"]):
            mark = "[x] " if val in cur else "[ ] "
            rows.append([btn(mark + lab, "sts:t:%d:%d" % (i, n))])
    ctl = []
    if t in ("many", "checks"):
        ctl.append(btn("Done", "sts:d:%d" % i))
    elif not step.get("need"):
        ctl.append(btn("Skip", "sts:s:%d" % i))
    if not step.get("need"):
        ctl.append(btn("Calculate now", "sts:c"))
    if ctl:
        rows.append(ctl)
    return InlineKeyboardMarkup(rows)


def authorized(update):
    user = update.effective_user
    return bool(user) and user.id in ALLOWED


def clean_summary(text):
    skip = ("Simulated Patient Summary", "Clinical Summary",
            "PDF(Clinical Summary)", "Copy")
    out = []
    for line in text.splitlines():
        s = " ".join(line.split())
        if s and s not in skip:
            out.append(s)
    return "\n".join(out)


def format_result(res, failed):
    lines = ["STS CALCULATOR RESULT - %s" % (res["procedure"] or "?"), ""]
    for name, val in res["outcomes"].items():
        lines.append("%s: %s" % (name, val))
    summ = clean_summary(res["summary"])
    if summ:
        lines += ["", "Clinical summary:", summ]
    if failed:
        lines += ["", "WARNING - could not set: " + ", ".join(failed)]
    lines += ["", "Source: STS Short-Term Risk Calculator "
              "(acsdriskcalcm.research.sts.org). Decision support only."]
    return "\n".join(lines)


def skip_hidden(i, f):
    while i < len(STEPS) and STEPS[i]["when"] and not STEPS[i]["when"](f):
        i += 1
    return i


async def myid(update, context):
    await update.message.reply_text(
        "Your Telegram ID: %d\nAdd it to ALLOWED_IDS in Render."
        % update.effective_user.id)


async def sts_start(update, context):
    if not ALLOWED:
        await update.message.reply_text(
            "STS mode is off. Send /myid, then add your number as "
            "ALLOWED_IDS in Render.")
        return ConversationHandler.END
    if not authorized(update):
        await update.message.reply_text("Not authorized.")
        return ConversationHandler.END
    context.user_data["sts"] = dict(i=0, f={}, cur=set())
    await update.message.reply_text(
        "Official STS calculator. Do not enter names, IDs or dates. "
        "Tap Skip for anything unknown; /cancel stops.")
    return await ask(update, context)


async def ask(update, context):
    st = context.user_data["sts"]
    st["i"] = skip_hidden(st["i"], st["f"])
    st["cur"] = set()
    if st["i"] >= len(STEPS):
        return await finish(update, context)
    step = STEPS[st["i"]]
    text = step["q"]
    if step["t"] == "num":
        text += " (type a number)"
    await update.effective_message.reply_text(
        text, reply_markup=markup(step, st["i"], set()))
    return STS


def commit(step, st, picked):
    f = st["f"]
    if step["t"] == "one":
        f[step["k"]] = picked
    elif step["t"] == "many":
        if picked:
            f[step["k"]] = "|".join(picked)
    elif step["t"] == "checks":
        for key in picked:
            f[key] = "1"


async def on_cb(update, context):
    q = update.callback_query
    st = context.user_data.get("sts")
    if st is None:
        await q.answer()
        await q.message.reply_text("Session expired. Send /sts.")
        return ConversationHandler.END
    parts = q.data.split(":")
    kind = parts[1]
    if kind == "c":
        await q.answer()
        return await finish(update, context)
    i = int(parts[2])
    if i != st["i"]:
        await q.answer("Old question - use the latest one.")
        return STS
    step = STEPS[i]
    if kind == "o":
        val, lab = step["opts"][int(parts[3])]
        await q.answer()
        commit(step, st, val)
        await q.edit_message_text("%s\n-> %s" % (step["q"], lab))
    elif kind == "t":
        val = step["opts"][int(parts[3])][0]
        if val in st["cur"]:
            st["cur"].discard(val)
        elif step.get("mx") and len(st["cur"]) >= step["mx"]:
            await q.answer("Maximum %d." % step["mx"])
            return STS
        else:
            st["cur"].add(val)
        await q.answer()
        await q.edit_message_reply_markup(
            reply_markup=markup(step, i, st["cur"]))
        return STS
    elif kind == "d":
        await q.answer()
        picked = [v for v, _ in step["opts"] if v in st["cur"]]
        commit(step, st, picked)
        shown = ", ".join(picked) if picked else "none"
        await q.edit_message_text("%s\n-> %s" % (step["q"], shown))
    else:
        await q.answer()
        await q.edit_message_text("%s\n-> skipped" % step["q"])
    st["i"] += 1
    return await ask(update, context)


async def on_text(update, context):
    st = context.user_data.get("sts")
    if st is None:
        return ConversationHandler.END
    step = STEPS[st["i"]]
    if step["t"] != "num":
        await update.message.reply_text("Please use the buttons.")
        return STS
    try:
        v = float(update.message.text.replace(",", "."))
        if not step["lo"] <= v <= step["hi"]:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "Enter a number between %g and %g." % (step["lo"], step["hi"]))
        return STS
    st["f"][step["k"]] = str(int(v)) if v.is_integer() else str(v)
    st["i"] += 1
    return await ask(update, context)


async def expired(update, context):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text("Session expired. Send /sts.")


async def finish(update, context):
    st = context.user_data["sts"]
    msg = update.effective_message
    if "Proc" not in st["f"]:
        await msg.reply_text("Planned surgery is required first.")
        return STS
    fields = dict(st["f"])
    context.user_data.pop("sts", None)
    await msg.reply_text(
        "Running the official STS calculator - about a minute...")
    async with LOCK:
        wait = COOLDOWN - (time.time() - LAST[0])
        if wait > 0:
            await asyncio.sleep(wait)
        LAST[0] = time.time()
        try:
            res, failed = await asyncio.to_thread(
                sts_driver.run_case, fields)
        except Exception as exc:
            log.exception("STS run failed")
            await msg.reply_text(
                "Could not read the STS calculator (%s). "
                "Try again in a few minutes." % type(exc).__name__)
            return ConversationHandler.END
    await msg.reply_text(format_result(res, failed))
    return ConversationHandler.END


async def cancel(update, context):
    context.user_data.pop("sts", None)
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END


def register(app):
    conv = ConversationHandler(
        entry_points=[CommandHandler("sts", sts_start)],
        states={
            STS: [
                CallbackQueryHandler(on_cb, pattern="^sts:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, on_text),
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(conv)
