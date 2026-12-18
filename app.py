"""Entry point: CTSRS bot (bot.py) + official STS flow (sts_flow.py).

Runs as a webhook on Render (free web service wakes on each message).
"""
import os

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

import bot
from sts_flow import register as register_sts


async def start(update, context):
    await update.message.reply_text(
        "CTSRS assessment bot.\n\n"
        "/sts - official STS calculator result (outcomes + summary)\n"
        "/adult - EuroSCORE II and I, ACEF, Cleveland Clinic scores, "
        "frailty, liver scores\n"
        "/congenital - RACHS-1\n"
        "/myid - show your Telegram ID\n"
        "/cancel - stop\n\n"
        "Decision support only."
    )


def main():
    app = Application.builder().token(bot.TOKEN).build()
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("adult", bot.adult),
            CommandHandler("congenital", bot.congenital),
        ],
        states={
            bot.ANSWER: [
                CallbackQueryHandler(bot.on_button),
                MessageHandler(filters.TEXT & ~filters.COMMAND,
                               bot.on_text),
            ]
        },
        fallbacks=[CommandHandler("cancel", bot.cancel)],
        allow_reentry=True,
    )
    app.add_handler(CommandHandler("start", start))
    register_sts(app)
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(bot.expired))
    url = os.environ.get("RENDER_EXTERNAL_URL")
    if url:
        app.run_webhook(
            listen="0.0.0.0",
            port=int(os.environ.get("PORT", "10000")),
            url_path=bot.TOKEN,
            webhook_url=url.rstrip("/") + "/" + bot.TOKEN,
        )
    else:
        app.run_polling()


if __name__ == "__main__":
    main()
