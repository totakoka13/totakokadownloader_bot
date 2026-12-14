"""Cardiac Surgery Risk Bot (Telegram).

Adult: EuroSCORE II, EuroSCORE I (additive + logistic), ACEF,
Cleveland Clinic severity score (Higgins 1992), Cleveland Clinic
AKI score (Thakar), Essential Frailty Toolset,
MELD / Child-Pugh (only if cirrhosis), STS entry sheet.
Congenital: RACHS-1 category -> approximate mortality.
Decision support only. Verify against official calculators.
"""
import logging
import math
import os

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

logging.basicConfig(level=logging.INFO)
TOKEN = os.environ["BOT_TOKEN"]
ANSWER = 1

YN = [("Yes", 1), ("No", 0)]


def num(k, q, lo, hi, when=None):
    return dict(k=k, q=q, t="num", lo=lo, hi=hi, when=when)


def choice(k, q, opts, when=None):
    return dict(k=k, q=q, t="choice", opts=opts, when=when)


Q_ARTERIO = (
    "Extracardiac arteriopathy? (claudication, carotid occlusion "
    "or >50% stenosis, amputation, or prior/planned vascular "
    "intervention of aorta, limbs or carotids)"
)
Q_MOBILITY = (
    "Poor mobility? (severe impairment of walking or daily "
    "activity due to musculoskeletal or neurological problem)"
)
Q_NEURO = (
    "Neurological dysfunction severely affecting walking or "
    "daily functioning?"
)
Q_CRITICAL = (
    "Critical preoperative state? (VT/VF or aborted sudden death, "
    "preop CPR, ventilation, inotropes/IABP/ECMO, "
    "acute renal failure/anuria)"
)
Q_CHF = (
    "Congestive heart failure? (current symptoms/signs or "
    "previous admission for heart failure)"
)

ADULT = [
    num("age", "Age (years)?", 18, 110),
    choice("female", "Sex?", [("Male", 0), ("Female", 1)]),
    num("weight", "Weight (kg)?", 30, 250),
    num("cr", "Serum creatinine (mg/dL)?", 0.2, 15),
    choice("dialysis", "On dialysis (any form)?", YN),
    num("ef", "LVEF (%)?", 5, 80),
    choice("arteriopathy", Q_ARTERIO, YN),
    choice("mobility", Q_MOBILITY, YN),
    choice("neuro", Q_NEURO, YN),
    choice("redo", "Previous cardiac surgery (pericardium opened)?", YN),
    choice("lung", "Chronic lung disease (long-term bronchodilators "
           "or steroids)?", YN),
    choice("endo", "Active endocarditis (still on antibiotics at "
           "time of surgery)?", YN),
    choice("critical", Q_CRITICAL, YN),
    choice("iddm", "Diabetes on insulin?", YN),
    choice("chf", Q_CHF, YN),
    choice("nyha", "NYHA class?",
           [("I", 1), ("II", 2), ("III", 3), ("IV", 4)]),
    choice("ccs4", "CCS class 4 angina (angina at rest)?", YN),
    choice("unstable", "Unstable angina on IV nitrates until "
           "anaesthesia?", YN),
    choice("mi", "Recent MI (within 90 days)?", YN),
    choice("septal", "Post-infarct septal rupture?", YN),
    choice("pasp", "Pulmonary artery systolic pressure?",
           [("<31 mmHg", 0), ("31-54 mmHg", 1), (">=55 mmHg", 2)]),
    choice("pasp60", "Pulmonary artery systolic pressure > 60 mmHg?",
           YN, when=("pasp", 2)),
    choice("iabp", "Preoperative IABP?", YN),
    choice("urgency", "Urgency?",
           [("Elective", 0), ("Urgent", 1),
            ("Emergency", 2), ("Salvage", 3)]),
    choice("optype", "Type of operation?",
           [("Isolated CABG", 0), ("Valve surgery only", 1),
            ("CABG + valve", 2), ("Other cardiac / aorta", 3)]),
    choice("weightint", "Weight of the intervention?",
           [("Isolated CABG", 0), ("Single non-CABG", 1),
            ("2 major procedures", 2), ("3 or more", 3)]),
    choice("aorta", "Surgery on the thoracic aorta?", YN),
    choice("svlv", "Severe left ventricular dysfunction? (clinical "
           "judgment; roughly LVEF below 30-35%)", YN),
    choice("mr_op", "Operative mitral valve insufficiency (mitral "
           "regurgitation addressed at this operation)?", YN),
    choice("as_op", "Operative aortic stenosis (aortic valve operated "
           "for stenosis at this operation)?", YN),
    choice("vasc", "Previous vascular surgery?", YN),
    choice("dm_med", "Diabetes treated with oral agent or insulin?", YN),
    choice("cva", "Cerebrovascular disease?", YN),
    num("hct", "Hematocrit (%)?", 10, 65),
    choice("chair", "Frailty: can the patient rise from a chair "
           "5 times without using arms?",
           [("Yes", 0), ("No / unable", 2)]),
    choice("cog", "Cognitive impairment (MMSE < 24)?", YN),
    num("hb", "Hemoglobin (g/dL)?", 4, 20),
    num("alb", "Serum albumin (g/dL)?", 1, 6),
    choice("cirr", "Known liver cirrhosis?", YN),
    num("bili", "Total bilirubin (mg/dL)?", 0.1, 60,
        when=("cirr", 1)),
    num("inr", "INR?", 0.8, 10, when=("cirr", 1)),
    num("na", "Serum sodium (mmol/L)?", 100, 160, when=("cirr", 1)),
    choice("ascites", "Ascites?",
           [("None", 1), ("Mild / controlled", 2),
            ("Moderate-severe", 3)], when=("cirr", 1)),
    choice("enceph", "Hepatic encephalopathy?",
           [("None", 1), ("Grade 1-2 / controlled", 2),
            ("Grade 3-4", 3)], when=("cirr", 1)),
]

Q_RACHS = (
    "RACHS-1 category of the planned operation?\n"
    "1: e.g. ASD secundum closure\n"
    "2: e.g. VSD repair, TOF repair\n"
    "3-4: e.g. AVSD, Fontan, arterial switch\n"
    "6: e.g. Norwood\n"
    "(Check the full RACHS-1 list for your exact procedure.)"
)
CONG = [
    choice("rachs", Q_RACHS,
           [("1", 1), ("2", 2), ("3", 3), ("4", 4), ("5", 5), ("6", 6)]),
]

RACHS_MORT = {
    1: "~0.4%",
    2: "~3.8%",
    3: "~8.5%",
    4: "~19.4%",
    5: "insufficient data in original cohort",
    6: "~47%",
}


def euroscore2(a):
    age = a["age"]
    crcl = (140 - age) * a["weight"] / (72 * a["cr"])
    if a["female"]:
        crcl *= 0.85
    y = -5.324537
    y += 0.0285181 * (1 if age <= 60 else age - 60)
    y += 0.2196434 * a["female"]
    if a["dialysis"]:
        y += 0.6421508
    elif crcl < 50:
        y += 0.8592256
    elif crcl <= 85:
        y += 0.303553
    y += 0.5360268 * a["arteriopathy"]
    y += 0.2407181 * a["mobility"]
    y += 1.118599 * a["redo"]
    y += 0.1886564 * a["lung"]
    y += 0.6194522 * a["endo"]
    y += 1.086517 * a["critical"]
    y += 0.3542749 * a["iddm"]
    y += {1: 0, 2: 0.1070545, 3: 0.2958358, 4: 0.5597929}[a["nyha"]]
    y += 0.2226147 * a["ccs4"]
    ef = a["ef"]
    if ef <= 20:
        y += 0.9346919
    elif ef <= 30:
        y += 0.8084096
    elif ef <= 50:
        y += 0.3150652
    y += 0.1528943 * a["mi"]
    y += {0: 0, 1: 0.1788899, 2: 0.3491475}[a["pasp"]]
    y += {0: 0, 1: 0.3174673, 2: 0.7039121, 3: 1.362947}[a["urgency"]]
    y += {0: 0, 1: 0.0062118, 2: 0.5521478,
          3: 0.9724533}[a["weightint"]]
    y += 0.6527205 * a["aorta"]
    return 100 * math.exp(y) / (1 + math.exp(y)), crcl


def euroscore1(a):
    """Original EuroSCORE: additive points and logistic percent."""
    age = a["age"]
    ef = a["ef"]
    cr200 = 1 if a["cr"] * 88.4 > 200 else 0
    emerg = 1 if a["urgency"] >= 2 else 0
    other = 1 if a["weightint"] > 0 else 0
    p60 = a.get("pasp60", 0)
    lv_mid = 1 if 30 <= ef <= 50 else 0
    lv_low = 1 if ef < 30 else 0
    pts = int(max(0, (age - 55) // 5))
    pts += a["female"] + a["lung"] + 2 * a["arteriopathy"]
    pts += 2 * a["neuro"] + 3 * a["redo"] + 2 * cr200
    pts += 3 * a["endo"] + 3 * a["critical"] + 2 * a["unstable"]
    pts += lv_mid + 3 * lv_low + 2 * a["mi"] + 2 * p60
    pts += 2 * emerg + 2 * other + 3 * a["aorta"] + 4 * a["septal"]
    y = -4.789594
    y += 0.0666354 * (1 if age <= 58 else age - 58)
    y += 0.3304052 * a["female"] + 0.4931341 * a["lung"]
    y += 0.6558917 * a["arteriopathy"] + 0.841626 * a["neuro"]
    y += 1.002625 * a["redo"] + 0.6521653 * cr200
    y += 1.101265 * a["endo"] + 0.9058132 * a["critical"]
    y += 0.5677075 * a["unstable"]
    y += 0.4191643 * lv_mid + 1.094443 * lv_low
    y += 0.5460218 * a["mi"] + 0.7676924 * p60
    y += 0.7127953 * emerg + 0.5420364 * other
    y += 1.159787 * a["aorta"] + 1.462009 * a["septal"]
    pct = 100 * math.exp(y) / (1 + math.exp(y))
    cat = "low" if pts <= 2 else "medium" if pts <= 5 else "high"
    return pts, cat, pct


def acef(a):
    ef = max(a["ef"], 20)
    return a["age"] / ef + (1 if a["cr"] > 2.0 else 0)


def higgins(a):
    """Cleveland Clinic clinical severity score (Higgins, JAMA 1992).

    Derived in CABG patients. Mortality/morbidity are approximate
    values read from the published figures.
    """
    age = a["age"]
    p = 2 if age >= 75 else 1 if age >= 65 else 0
    p += 1 if a["weight"] <= 65 else 0
    p += 6 if a["urgency"] >= 2 else 0
    p += 3 * a["redo"] + 3 * a["svlv"] + 3 * a["mr_op"]
    p += a["as_op"] + 2 * a["vasc"] + 2 * a["lung"]
    p += a["dm_med"] + a["cva"]
    p += 2 if a["hct"] <= 34 else 0
    if a["cr"] >= 1.9:
        p += 4
    elif a["cr"] >= 1.6:
        p += 1
    mort = {0: "<1%", 1: "~1%", 2: "~2%", 3: "~2%", 4: "~2%",
            5: "~3%", 6: "~4%"}
    morb = {0: "~3%", 1: "~4%", 2: "~6%", 3: "~10%", 4: "~12%",
            5: "~11%", 6: "~18%"}
    if p >= 10:
        return p, "~27%", "~50%"
    if p >= 7:
        return p, "~7%", "~23%"
    return p, mort[p], morb[p]


def cleveland_aki(a):
    """Thakar score: risk of AKI needing dialysis. Not for dialysis."""
    if a["dialysis"]:
        return None
    p = a["female"] + a["chf"] + (1 if a["ef"] < 35 else 0)
    p += 2 * a["iabp"] + a["lung"] + a["iddm"] + a["redo"]
    p += 2 if a["urgency"] >= 2 else 0
    p += {0: 0, 1: 1, 2: 2, 3: 2}[a["optype"]]
    if a["cr"] >= 2.1:
        p += 5
    elif a["cr"] >= 1.2:
        p += 2
    if p <= 2:
        risk = "0.4%"
    elif p <= 5:
        risk = "1.8%"
    elif p <= 8:
        risk = "7.8%"
    else:
        risk = "21.5% or higher"
    return p, risk


def efrail(a):
    pts = a["chair"] + a["cog"]
    pts += 1 if a["hb"] < 13 else 0
    pts += 1 if a["alb"] < 3.5 else 0
    return pts


def liver(a):
    """MELD, MELD-Na and Child-Pugh (only when cirrhosis)."""
    if not a.get("cirr"):
        return None
    bili = max(a["bili"], 1.0)
    inr = max(a["inr"], 1.0)
    cr = 4.0 if a["dialysis"] else min(max(a["cr"], 1.0), 4.0)
    meld = round(3.78 * math.log(bili) + 11.2 * math.log(inr)
                 + 9.57 * math.log(cr) + 6.43)
    na = min(max(a["na"], 125), 137)
    meldna = meld
    if meld > 11:
        meldna = round(meld + 1.32 * (137 - na)
                       - 0.033 * meld * (137 - na))
    cp = a["ascites"] + a["enceph"]
    cp += 1 if a["bili"] < 2 else 2 if a["bili"] <= 3 else 3
    cp += 1 if a["alb"] > 3.5 else 2 if a["alb"] >= 2.8 else 3
    cp += 1 if a["inr"] < 1.7 else 2 if a["inr"] <= 2.3 else 3
    cls = "A" if cp <= 6 else "B" if cp <= 9 else "C"
    return meld, meldna, cp, cls


def adult_report(a):
    e2, crcl = euroscore2(a)
    tier = "low" if e2 < 2 else "intermediate" if e2 < 5 else "high"
    e1_pts, e1_cat, e1_pct = euroscore1(a)
    ac = acef(a)
    aki = cleveland_aki(a)
    hg = higgins(a)
    ft = efrail(a)
    frail = "FRAIL (>=3)" if ft >= 3 else "not frail (<3)"
    lv = liver(a)
    if aki is None:
        aki_txt = "not applicable (patient on dialysis)"
    else:
        aki_txt = f"{aki[0]} points -> AKI needing dialysis ~{aki[1]}"
    if lv is None:
        liver_txt = "no cirrhosis reported - not applicable"
    else:
        liver_txt = (f"MELD {lv[0]}, MELD-Na {lv[1]}, "
                     f"Child-Pugh {lv[2]} points (class {lv[3]})")
    return (
        "RISK SUMMARY (adult)\n\n"
        f"1) EuroSCORE II: {e2:.2f}% mortality ({tier})\n\n"
        f"2) EuroSCORE I additive: {e1_pts} points ({e1_cat}); "
        f"logistic: {e1_pct:.2f}% mortality "
        "(older model, tends to overestimate today)\n\n"
        f"3) ACEF: {ac:.2f} (age/EF + 1 if Cr > 2). Higher = worse\n\n"
        f"4) Cleveland Clinic severity score (Higgins): {hg[0]}/31 "
        f"points -> mortality {hg[1]}, morbidity {hg[2]} "
        "(derived in CABG patients)\n\n"
        f"5) Cleveland Clinic AKI score: {aki_txt}\n\n"
        f"6) Essential Frailty Toolset: {ft}/5 -> {frail}\n\n"
        f"7) Liver: {liver_txt}\n\n"
        "8) STS PROM: STS no longer shares its model coefficients, "
        "so it cannot be calculated here. Use the entry sheet "
        "below with the official calculator.\n\n"
        f"Calculated CrCl (Cockcroft-Gault): {crcl:.0f} mL/min\n\n"
        "Scores do not replace Heart Team judgment (hostile chest, "
        "porcelain aorta, prior radiation are under-captured). "
        "Verify against the official calculators before using "
        "clinically."
    )


def sts_sheet(a):
    """Entry sheet for the official STS calculator (no coefficients)."""
    proc = {
        0: "CABG only",
        1: "Valve only (pick AVR / MVR / MV repair)",
        2: "Valve + CABG (pick AVR / MVR / MV repair + CABG)",
        3: "Other (not a standard STS PROM procedure)",
    }[a["optype"]]
    if a["iddm"]:
        dm = "Insulin"
    elif a["dm_med"]:
        dm = "Non-insulin (oral/other)"
    else:
        dm = "None"
    status = ["Elective", "Urgent", "Emergent",
              "Emergent salvage"][a["urgency"]]
    nyha = {1: "I", 2: "II", 3: "III", 4: "IV"}[a["nyha"]]

    def yn(k):
        return "Yes" if a[k] else "No"

    sex = "Female" if a["female"] else "Male"
    rows = [
        f"Procedure: {proc}",
        f"Status: {status}",
        f"Age: {a['age']:.0f}   Sex: {sex}",
        f"Weight: {a['weight']:.0f} kg",
        f"Creatinine: {a['cr']} mg/dL   Dialysis: {yn('dialysis')}",
        f"LVEF: {a['ef']:.0f}%   Hematocrit: {a['hct']}%",
        f"Diabetes: {dm}",
        f"Cerebrovascular disease: {yn('cva')}",
        f"Peripheral arterial disease: {yn('arteriopathy')} "
        "(from extracardiac arteriopathy answer)",
        f"Chronic lung disease: {yn('lung')} "
        "(choose mild / moderate / severe)",
        f"Liver disease: {yn('cirr')}",
        f"Previous cardiac operation: {yn('redo')}",
        f"MI within 90 days: {yn('mi')} (enter exact timing)",
        f"Heart failure: {yn('chf')}   NYHA: {nyha}",
        f"IABP: {yn('iabp')}   Endocarditis: {yn('endo')}",
        f"Critical state (check shock / inotropes / ventilation): "
        f"{yn('critical')}",
        f"Mitral insufficiency: {yn('mr_op')}   "
        f"Aortic stenosis: {yn('as_op')} (enter severity)",
    ]
    return (
        "STS PROM ENTRY SHEET\n"
        "Enter these in the official STS Operative Risk Calculator "
        "(https://acsdb.sts.org/).\n\n"
        + "\n".join(rows)
        + "\n\nNot asked by this bot: race, height, WBC, platelets, "
        "hypertension, smoking, number of diseased vessels, left main, "
        "proximal LAD, arrhythmia, other valve lesion grades, home "
        "oxygen, immunosuppression, steroids, ADP-inhibitor timing, "
        "cancer within 5 years, mediastinal radiation. "
        "The calculator imputes blank fields."
    )


def cong_report(a):
    c = a["rachs"]
    return (
        f"RESULTS (congenital)\n\nRACHS-1 category {c}: approximate "
        f"in-hospital mortality {RACHS_MORT[c]} (original cohort).\n\n"
        "For current estimates use STAT (STS-EACTS) categories and "
        "your own unit's data."
    )


def visible(q, a):
    w = q.get("when")
    return w is None or a.get(w[0]) == w[1]


async def begin(update, context, name):
    context.user_data.clear()
    context.user_data.update(flow=name, i=0, a={})
    return await ask(update, context)


async def adult(update, context):
    return await begin(update, context, "adult")


async def congenital(update, context):
    return await begin(update, context, "cong")


def flow_of(context):
    return ADULT if context.user_data["flow"] == "adult" else CONG


async def ask(update, context):
    ud = context.user_data
    flow = flow_of(context)
    a = ud["a"]
    i = ud["i"]
    while i < len(flow) and not visible(flow[i], a):
        i += 1
    ud["i"] = i
    msg = update.effective_message
    if i >= len(flow):
        if ud["flow"] == "adult":
            text = adult_report(a)
        else:
            text = cong_report(a)
        await msg.reply_text(text)
        if ud["flow"] == "adult":
            await msg.reply_text(sts_sheet(a))
        return ConversationHandler.END
    q = flow[i]
    header = f"(Q{len(a) + 1}) "
    if q["t"] == "choice":
        kb = [
            [InlineKeyboardButton(lbl, callback_data=f"{i}:{n}")]
            for n, (lbl, _) in enumerate(q["opts"])
        ]
        await msg.reply_text(
            header + q["q"], reply_markup=InlineKeyboardMarkup(kb)
        )
    else:
        await msg.reply_text(header + q["q"])
    return ANSWER


async def on_button(update, context):
    query = update.callback_query
    ud = context.user_data
    if "flow" not in ud:
        await query.answer()
        await query.message.reply_text("Session expired. Send /adult.")
        return ConversationHandler.END
    qi, n = (int(x) for x in query.data.split(":"))
    if qi != ud["i"]:
        await query.answer("Old question - use the latest one.")
        return ANSWER
    await query.answer()
    q = flow_of(context)[ud["i"]]
    label, value = q["opts"][n]
    ud["a"][q["k"]] = value
    ud["i"] += 1
    first_line = q["q"].splitlines()[0]
    await query.edit_message_text(f"{first_line}\n-> {label}")
    return await ask(update, context)


async def on_text(update, context):
    q = flow_of(context)[context.user_data["i"]]
    if q["t"] != "num":
        await update.message.reply_text("Please use the buttons.")
        return ANSWER
    try:
        v = float(update.message.text.replace(",", "."))
        if not q["lo"] <= v <= q["hi"]:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            f"Enter a number between {q['lo']} and {q['hi']}."
        )
        return ANSWER
    context.user_data["a"][q["k"]] = v
    context.user_data["i"] += 1
    return await ask(update, context)


async def expired(update, context):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(
        "Session expired. Send /adult or /congenital to start again."
    )


async def start(update, context):
    await update.message.reply_text(
        "Cardiac surgery risk bot.\n\n"
        "/adult - EuroSCORE II and I, ACEF, Cleveland Clinic "
        "scores, frailty, liver scores, STS entry sheet\n"
        "/congenital - RACHS-1\n"
        "/cancel - stop\n\n"
        "Decision support only."
    )


async def cancel(update, context):
    context.user_data.clear()
    await update.message.reply_text(
        "Cancelled. /adult or /congenital to start again."
    )
    return ConversationHandler.END


def main():
    app = Application.builder().token(TOKEN).build()
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("adult", adult),
            CommandHandler("congenital", congenital),
        ],
        states={
            ANSWER: [
                CallbackQueryHandler(on_button),
                MessageHandler(filters.TEXT & ~filters.COMMAND, on_text),
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(expired))
    app.run_polling()


if __name__ == "__main__":
    main()
