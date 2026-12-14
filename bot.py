"""
Cardiac Surgery Risk Bot (Telegram)
Adult: EuroSCORE II, ACEF, Essential Frailty Toolset, STS pointer
Congenital: RACHS-1 category -> approximate mortality

Educational/decision-support only. Verify against the official calculators.
"""
import math
import os
import logging
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application, CommandHandler, ConversationHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters,
)

logging.basicConfig(level=logging.INFO)
TOKEN = os.environ["BOT_TOKEN"]
ANSWER = 1

YN = [("Yes", 1), ("No", 0)]


def num(k, q, lo, hi):
    return dict(k=k, q=q, t="num", lo=lo, hi=hi)


def choice(k, q, opts):
    return dict(k=k, q=q, t="choice", opts=opts)


# ---------------- ADULT QUESTIONS ----------------
ADULT = [
    num("age", "Age (years)?", 18, 110),
    choice("female", "Sex?", [("Male", 0), ("Female", 1)]),
    num("weight", "Weight (kg)?", 30, 250),
    num("cr", "Serum creatinine (mg/dL)?", 0.2, 15),
    choice("dialysis", "On dialysis (any form, regardless of creatinine)?", YN),
    num("ef", "LVEF (%)?", 5, 80),
    choice("arteriopathy", "Extracardiac arteriopathy? (claudication, carotid occlusion/>50% stenosis, "
           "amputation, or prior/planned vascular intervention of abdominal aorta, limb or carotids)", Y​​​​​​​​​​​​​​​​
