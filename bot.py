import os
import asyncio
import threading
import requests
from flask import Flask
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
import yt_dlp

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

def download_via_cobalt(url, is_mp3):
    payload = {
        "url": url,
        "vCodec": "h264",
        "vQuality": "720",
        "aFormat": "mp3" if is_mp3 else "best",
        "isAudioOnly": is_mp3,
        "filenameStyle": "basic"
    }
    r = requests.post(
        "https://co.wuk.sh/api/json",
        json=payload,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        timeout=60
    )
    data = r.json()
    if data.get("status") not in ["stream", "redirect"]:
        raise Exception(f"Cobalt: {data.get('text', data)}")
    return data["url"]

def download_via_ytdlp(url, is_mp3):
    ydl_opts = {
        'outtmpl': 'downloads/%(title)s.%(ext)s',
        'format': 'bestaudio/best' if is_mp3 else '18/best[ext=mp4]/best',
        'noplaylist': True,
        'quiet': True,
        'no_warnings': True,
        'remote_components': ['ejs:github'],
        'extractor_args': {'youtube': {'player_client': ['android', 'ios', 'web']}},
        'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3'}] if is_mp3 else [],
    }
    os.makedirs("downloads", exist_ok=True)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        if is_mp3:
            filename = filename.rsplit(".", 1)[0] + ".mp3"
    return filename

async def download(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    is_mp3 = text.startswith("/mp3")
    url = text.replace("/mp3", "").strip()

    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("Send a valid YouTube link please")
        return

    await update.message.reply_text("Downloading... wait ⏳")
    os.makedirs("downloads", exist_ok=True)

    try:
        file_url = download_via_cobalt(url, is_mp3)
        filename = "downloads/file.mp3" if is_mp3 else "downloads/file.mp4"
        with requests.get(file_url, stream=True, timeout=120) as dl:
            dl.raise_for_status()
            with open(filename, 'wb') as f:
                for chunk in dl.iter_content(chunk_size=8192):
                    f.write(chunk)
    except Exception as e:
        print(f"Cobalt failed, trying yt-dlp: {e}")
        try:
            filename = download_via_ytdlp(url, is_mp3)
        except Exception as e2:
            await update.message.reply_text(f"Both methods failed. Try another video.\nError: {e2}")
            return

    try:
        if is_mp3:
            await update.message.reply_audio(audio=open(filename, 'rb'))
        else:
            await update.message.reply_video(video=open(filename, 'rb'))
        os.remove(filename)
    except Exception as e:
        await update.message.reply_text(f"Error sending file: {e} - file may be too big for Telegram (50MB limit)")

if __name__ == "__main__":
    # FIX FOR PYTHON 3.14 - create event loop manually
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    threading.Thread(target=run_web, daemon=True).start()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, download))
    app.add_handler(CommandHandler("mp3", download))
    app.run_polling()
