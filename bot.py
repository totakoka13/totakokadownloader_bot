import os
import threading
import requests
from flask import Flask
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes

TOKEN = os.getenv("TOKEN")
PORT = int(os.environ.get("PORT", 10000))

app_web = Flask(__name__)

@app_web.route('/')
def home():
    return "Bot is running!"

def run_web():
    app_web.run(host='0.0.0.0', port=PORT)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Send me a YouTube link 🎥\nSend /mp3 + link for audio only")

async def download(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    is_mp3 = text.startswith("/mp3")
    url = text.replace("/mp3", "").strip()

    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("Send a valid YouTube link please")
        return

    await update.message.reply_text("Downloading... wait ⏳")

    try:
        # 1. Ask Cobalt to give us a download link
        payload = {
            "url": url,
            "vCodec": "h264",
            "vQuality": "720",
            "aFormat": "mp3" if is_mp3 else "best",
            "isAudioOnly": is_mp3,
            "filenameStyle": "basic"
        }
        r = requests.post("https://co.wuk.sh/api/json", json=payload, headers={"Accept": "application/json"}, timeout=60)
        data = r.json()

        if data.get("status") not in ["stream", "redirect"]:
            await update.message.reply_text(f"Could not download this video. Try another link.\nCobalt says: {data.get('text', '')}")
            return

        file_url = data["url"]
        filename = "downloads/file.mp3" if is_mp3 else "downloads/file.mp4"
        os.makedirs("downloads", exist_ok=True)

        # 2. Download the file
        with requests.get(file_url, stream=True, timeout=120) as dl:
            dl.raise_for_status()
            with open(filename, 'wb') as f:
                for chunk in dl.iter_content(chunk_size=8192):
                    f.write(chunk)

        # 3. Send to user
        if is_mp3:
            await update.message.reply_audio(audio=open(filename, 'rb'))
        else:
            await update.message.reply_video(video=open(filename, 'rb'))

        os.remove(filename)

    except Exception as e:
        await update.message.reply_text(f"Error: {e}")

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, download))
    app.add_handler(CommandHandler("mp3", download))
    app.run_polling()
