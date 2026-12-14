"""Cardiac Surgery Risk Bot (Telegram).

Adult: EuroSCORE II, ACEF, Essential Frailty Toolset, STS pointer.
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


def num(k, q, lo, hi):
    return dict(k=k, q=q, t="num", lo=lo, hi=hi)


def choice(k, q, opts):
    return dict(k=k, q=q, t="choice", opts=opts)


Q_ARTERIO = (
    "Extracardiac arteriopathy? (claudication, carotid occlusion "
    "or >50% stenosis, amputation, or prior/planned vascular "
    "intervention of aorta, limbs or carotids)"
)
Q_MOBILITY = (
    "Poor mobility? (severe impairment of walking or daily "
    "activity due to musculoskeletal or neurological problem)"
)
Q_CRITICAL = (
    "Critical preoperative state? (VT/VF or aborted sudden death, "
    "preop CPR, ventilation, inotropes/IABP/ECMO, "
    "acute renal failure/anuria)"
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
    choice("redo", "Previous cardiac surgery (pericardium opened)?", YN),
    choice("lung", "Chronic lung disease (long-term bronchodilators "
           "or steroids)?", YN),
    choice("endo", "Active endocarditis (still on antibiotics at "
           "time of surgery)?", YN),
    choice("critical", Q_CRITICAL, YN),
    choice("iddm", "Diabetes on insulin?", YN),
    choice("nyha", "NYHA class?",
           [("I", 1), ("II", 2), ("III", 3), ("IV", 4)]),
    choice("ccs4", "CCS class 4 angina (angina at rest)?", YN),
    choice("mi", "Recent MI (within 90 days)?", YN),
    choice("pasp", "Pulmonary artery systolic pressure?",
           [("<31 mmHg", 0), ("31-55 mmHg", 1), (">=55 mmHg", 2)]),
    choice("urgency", "Urgency?",
           [("Elective", 0), ("Urgent", 1),
            ("Emergency", 2), ("Salvage", 3)]),
    choice("weightint", "Weight of the intervention?",
           [("Isolated CABG", 0), ("Single non-CABG", 1),
            ("2 major procedures", 2), ("3 or more", 3)]),
    choice("aorta", "Surgery on the thoracic aorta?", YN),
    choice("chair", "Frailty: can the patient rise from a chair "
           "5 times without using arms?",
           [("Yes", 0), ("No / unable", 2)]),
    choice("cog", "Cognitive impairment (MMSE < 24)?", YN),
    num("hb", "Hemoglobin (g/dL)?", 4, 20),
    num("alb", "Serum albumin (g/dL)?", 1, 6),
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


def acef(a):
    ef = max(a["ef"], 20)
    return a["age"] / ef + (1 if a["cr"] > 2.0 else 0)


def efrail(a):
    pts = a["chair"] + a["cog"]
    pts += 1 if a["hb"] < 13 else 0
    pts += 1 if a["alb"] < 3.5 else 0
    return pts


def adult_report(a):
    e2, crcl = euroscore2(a)
    ac = acef(a)
    ft = efrail(a)
    tier = "low" if e2 < 2 else "intermediate" if e2 < 5 else "high"
    frail = "FRAIL (>=3)" if ft >= 3 else "not frail by EFT (<3)"
    return (
        "RESULTS (adult)\n\n"
        f"EuroSCORE II: {e2:.2f}% predicted mortality ({tier})\n"
        f"Calculated CrCl (Cockcroft-Gault): {crcl:.0f} mL/min\n\n"
        f"ACEF: {ac:.2f} (age/EF + 1 if Cr > 2). Higher = worse.\n\n"
        f"Essential Frailty Toolset: {ft}/5 -> {frail}\n\n"
        "STS PROM cannot be reproduced offline (proprietary "
        "procedure-specific models). Enter the same variables in "
        "the official calculator: https://acsdb.sts.org/\n\n"
        "Scores do not replace Heart Team judgment (redo, hostile "
        "chest, porcelain aorta, cirrhosis, prior radiation are "
        "under-captured). Verify EuroSCORE II at euroscore.org."
    )


def cong_report(a):
    c = a["rachs"]
    return (
        f"RESULTS (congenital)\n\nRACHS-1 category {c}: approximate "
        f"in-hospital mortality {RACHS_MORT[c]} (original cohort).\n\n"
        "For current estimates use STAT (STS-EACTS) categories and "
        "your own unit's data."
    )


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
    flow = flow_of(context)
    i = context.user_data["i"]
    msg = update.effective_message
    if i >= len(flow):
        a = context.user_data["a"]
        if context.user_data["flow"] == "adult":
            text = adult_report(a)
        else:
            text = cong_report(a)
        await msg.reply_text(text)
        return ConversationHandler.END
    q = flow[i]
    header = f"({i + 1}/{len(flow)}) "
    if q["t"] == "choice":
        kb = [
            [InlineKeyboardButton(lbl, callback_data=str(n))]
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
    await query.answer()
    q = flow_of(context)[context.user_data["i"]]
    if q["t"] != "choice":
        return ANSWER
    label, value = q["opts"][int(query.data)]
    context.user_data["a"][q["k"]] = value
    context.user_data["i"] += 1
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


async def start(update, context):
    await update.message.reply_text(
        "Cardiac surgery risk bot.\n\n"
        "/adult - EuroSCORE II, ACEF, frailty, STS pointer\n"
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
    app.run_polling()


if __name__ == "__main__":
    main()
