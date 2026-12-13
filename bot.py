import os, asyncio, re, threading, requests
from flask import Flask
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
import yt_dlp

TOKEN = os.getenv("TOKEN")
PORT = int(os.environ.get("PORT", 10000))
app_web = Flask(__name__)
@app_web.route('/')
def home(): return "Bot is running!"
def run_web(): app_web.run(host='0.0.0.0', port=PORT)

def get_id(url):
    m = re.search(r'(?:v=|shorts/|youtu\.be/)([A-Za-z0-9_-]{11})', url)
    return m.group(1) if m else None

def try_cobalt(url, is_mp3):
    # NEW WORKING INSTANCE FIRST - zImPatrick fork, still supports YouTube
    instances = [
        "https://cobalt.cloudwaddie.com",
        "https://co.wuk.sh",
    ]
    errors = []
    for base in instances:
        for endpoint in ["/api/json", "/"]:
            try:
                r = requests.post(base + endpoint, json={
                    "url": url, "vCodec": "h264", "vQuality": "720",
                    "aFormat": "mp3" if is_mp3 else "best",
                    "isAudioOnly": is_mp3, "filenameStyle": "basic"
                }, headers={"Accept": "application/json", "Content-Type": "application/json"}, timeout=60)
                data = r.json()
                if data.get("status") in ["stream", "redirect", "tunnel"]:
                    return data.get("url") or data.get("tunnel", [{}])[0].get("url") if isinstance(data.get("tunnel"), list) else data.get("url")
                errors.append(f"{base}: {data.get('text')}")
            except Exception as e:
                errors.append(f"{base}: {str(e)[:100]}")
    raise Exception(" | ".join(errors))

def try_piped(vid, is_mp3):
    # Use kavin.rocks - adminforge.de is dead
    for base in ["https://pipedapi.kavin.rocks", "https://pipedapi.syncpundit.io"]:
        try:
            r = requests.get(f"{base}/streams/{vid}", timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            if "application/json" not in r.headers.get("Content-Type", ""):
                continue
            d = r.json()
            if is_mp3:
                streams = d.get("audioStreams", [])
                streams = sorted(streams, key=lambda x: x.get("bitrate", 0), reverse=True)
            else:
                streams = [s for s in d.get("videoStreams", []) if s.get("mimeType", "").startswith("video/mp4")]
            if streams: return streams[0]["url"]
        except Exception as e:
            continue
    raise Exception("Piped: all instances down")

def try_ytdlp(url, is_mp3):
    opts = {
        'outtmpl': 'downloads/%(title)s.%(ext)s', 'noplaylist': True, 'quiet': True,
        'format': 'bestaudio/best' if is_mp3 else '18/best[ext=mp4]/best',
        'remote_components': ['ejs:github'],
        'extractor_args': {'youtube': {'player_client': ['android', 'ios', 'web']}},
        'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3'}] if is_mp3 else [],
    }
    # If you add cookies.txt, this will finally work on Render
    if os.path.exists("cookies.txt"):
        opts['cookiefile'] = "cookies.txt"
    os.makedirs("downloads", exist_ok=True)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        fn = ydl.prepare_filename(info)
        return fn.rsplit(".", 1)[0] + ".mp3" if is_mp3 else fn

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Send YouTube link 🎥\n/mp3 + link = audio only")

async def download(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    is_mp3 = text.startswith("/mp3")
    url = text.replace("/mp3", "").strip()
    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("Send a valid YouTube link"); return
    await update.message.reply_text("Downloading... wait ⏳")
    os.makedirs("downloads", exist_ok=True)
    errors = []
    # 1. Cobalt NEW instance
    try:
        file_url = try_cobalt(url, is_mp3)
        fn = "downloads/file.mp3" if is_mp3 else "downloads/file.mp4"
        with requests.get(file_url, stream=True, timeout=120) as dl:
            dl.raise_for_status()
            open(fn, 'wb').write(dl.content)
        filename = fn
    except Exception as e:
        errors.append(f"Cobalt: {e}")
        # 2. Piped
        try:
            file_url = try_piped(get_id(url), is_mp3)
            fn = "downloads/file.mp3" if is_mp3 else "downloads/file.mp4"
            with requests.get(file_url, stream=True, timeout=120) as dl:
                dl.raise_for_status()
                open(fn, 'wb').write(dl.content)
            filename = fn
        except Exception as e2:
            errors.append(f"Piped: {e2}")
            # 3. yt-dlp
            try:
                filename = try_ytdlp(url, is_mp3)
            except Exception as e3:
                await update.message.reply_text(f"All 3 failed.\n\n{chr(10).join(errors)}\nyt-dlp: {str(e3)[:300]}")
                return
    try:
        if is_mp3: await update.message.reply_audio(audio=open(filename, 'rb'))
        else: await update.message.reply_video(video=open(filename, 'rb'))
        os.remove(filename)
    except Exception as e:
        await update.message.reply_text(f"File too big for Telegram (50MB limit) or send error: {e}")

if __name__ == "__main__":
    loop = asyncio.new_event_loop(); asyncio.set_event_loop(loop)
    threading.Thread(target=run_web, daemon=True).start()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, download))
    app.add_handler(CommandHandler("mp3", download))
    app.run_polling()
