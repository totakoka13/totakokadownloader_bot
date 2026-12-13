import os
import re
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

def get_video_id(url):
    m = re.search(r'(?:v=|youtu\.be/|shorts/|live/)([A-Za-z0-9_-]{11})', url)
    return m.group(1) if m else None

def is_valid_cookies():
    # If cookies.txt is not Netscape format, ignore it - don't crash
    if not os.path.exists("cookies.txt"):
        return False
    try:
        with open("cookies.txt", "r", errors="ignore") as f:
            first = f.read(500)
            return "# Netscape HTTP Cookie File" in first or ".youtube.com" in first
    except:
        return False

def download_via_cobalt(url, is_mp3):
    instances = [
        "https://cobalt.cloudwaddie.com",
        "https://co.wuk.sh",
    ]
    errors = []
    for base in instances:
        for path in ["/api/json", "/"]:
            try:
                payload = {
                    "url": url,
                    "vCodec": "h264",
                    "vQuality": "720",
                    "aFormat": "mp3" if is_mp3 else "best",
                    "isAudioOnly": is_mp3,
                    "filenameStyle": "basic"
                }
                r = requests.post(
                    f"{base}{path}",
                    json=payload,
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    timeout=30
                )
                # If it returns HTML, it's not Cobalt - skip it
                if "text/html" in r.headers.get("Content-Type", ""):
                    errors.append(f"{base}{path}: returned HTML")
                    continue
                data = r.json()
                if data.get("status") in ["stream", "redirect", "tunnel"]:
                    return data["url"]
                errors.append(f"{base}{path}: {data.get('text', data)}")
            except Exception as e:
                errors.append(f"{base}{path}: {str(e)[:100]}")
    raise Exception(" | ".join(errors))

def download_via_piped(url, is_mp3):
    vid = get_video_id(url)
    if not vid:
        raise Exception("No video ID")
    instances = [
        "https://pipedapi.kavin.rocks",
        "https://pipedapi.syncpundit.io",
        "https://pipedapi.leptons.xyz",
    ]
    errors = []
    for base in instances:
        try:
            r = requests.get(f"{base}/streams/{vid}", timeout=30)
            if "text/html" in r.headers.get("Content-Type", ""):
                errors.append(f"{base}: HTML")
                continue
            data = r.json()
            if is_mp3:
                streams = sorted(data.get("audioStreams", []), key=lambda x: x.get("bitrate", 0), reverse=True)
            else:
                streams = [s for s in data.get("videoStreams", []) if "mp4" in s.get("mimeType", "")]
                streams = sorted(streams, key=lambda x: x.get("bitrate", 0), reverse=True)
            if streams:
                return streams[0]["url"]
            errors.append(f"{base}: no streams")
        except Exception as e:
            errors.append(f"{base}: {str(e)[:100]}")
    raise Exception(" | ".join(errors))

def download_via_ytdlp(url, is_mp3):
    ydl_opts = {
        'outtmpl': 'downloads/%(title)s.%(ext)s',
        'format': 'bestaudio/best' if is_mp3 else '18/best[ext=mp4]/best',
        'noplaylist': True,
        'quiet': True,
        'no_warnings': True,
        'remote_components': ['ejs:github'],
        'extractor_args': {'youtube': {'player_client': ['web']}},
        'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3'}] if is_mp3 else [],
    }
    if is_valid_cookies():
        ydl_opts['cookiefile'] = "cookies.txt"
    os.makedirs("downloads", exist_ok=True)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        if is_mp3:
            filename = filename.rsplit(".", 1)[0] + ".mp3"
    return filename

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
    os.makedirs("downloads", exist_ok=True)
    errors = []
    try:
        file_url = download_via_cobalt(url, is_mp3)
        filename = "downloads/file.mp3" if is_mp3 else "downloads/file.mp4"
        with requests.get(file_url, stream=True, timeout=120) as dl:
            dl.raise_for_status()
            with open(filename, 'wb') as f:
                for chunk in dl.iter_content(chunk_size=8192):
                    f.write(chunk)
    except Exception as e:
        errors.append(f"Cobalt: {e}")
        try:
            file_url = download_via_piped(url, is_mp3)
            filename = "downloads/file.mp3" if is_mp3 else "downloads/file.mp4"
            with requests.get(file_url, stream=True, timeout=120, headers={"User-Agent": "Mozilla/5.0"}) as dl:
                dl.raise_for_status()
                with open(filename, 'wb') as f:
                    for chunk in dl.iter_content(chunk_size=8192):
                        f.write(chunk)
        except Exception as e2:
            errors.append(f"Piped: {e2}")
            try:
                filename = download_via_ytdlp(url, is_mp3)
            except Exception as e3:
                errors.append(f"yt-dlp: {e3}")
                await update.message.reply_text("All 3 failed ❌\n\n" + "\n".join(errors))
                return
    try:
        if is_mp3:
            await update.message.reply_audio(audio=open(filename, 'rb'))
        else:
            await update.message.reply_video(video=open(filename, 'rb'))
        os.remove(filename)
    except Exception as e:
        await update.message.reply_text(f"Error sending: {e} - file may be >50MB")

if __name__ == "__main__":
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    threading.Thread(target=run_web, daemon=True).start()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, download))
    app.add_handler(CommandHandler("mp3", download))
    app.run_polling()
