import os, re, asyncio, threading, requests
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

def get_video_id(url):
    m = re.search(r'(?:v=|youtu\.be/|shorts/|live/)([A-Za-z0-9_-]{11})', url)
    return m.group(1) if m else None

# METHOD 1: Free hosted API - no key, works from Render
def download_via_freeapi(url, is_mp3):
    r = requests.get("https://freeapi.pro/api/alldl", params={"url": url}, timeout=60)
    data = r.json()
    # Try all possible fields
    d = data.get("data") or data
    if is_mp3:
        for k in ["audioUrl", "audio", "music", "mp3"]:
            if d.get(k): return d[k]
    else:
        for k in ["videoUrl", "video", "url", "downloadUrl"]:
            if d.get(k): return d[k]
    # Sometimes it's a list
    if isinstance(d, list) and d:
        return d[0].get("videoUrl") or d[0].get("url")
    raise Exception(f"FreeAPI: {str(data)[:200]}")

# METHOD 2: yt-dlp with PO Token + client rotation - bypasses Render IP block
def download_via_ytdlp(url, is_mp3):
    clients = [
        "android_vr",  # No PO token needed, JS-less - best for servers
        "web_embedded,android_vr",
        "ios",
        "tv",
        "web_embedded",
    ]
    last_err = ""
    for client in clients:
        try:
            ydl_opts = {
                'outtmpl': 'downloads/%(title)s.%(ext)s',
                'format': 'bestaudio/best' if is_mp3 else '18/best[ext=mp4]/best',
                'noplaylist': True,
                'quiet': True,
                'no_warnings': True,
                'extractor_args': {
                    'youtube': {
                        'player_client': [client],
                        # Use bgutil PO token provider if installed
                        'getpot': True,
                    }
                },
                'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3'}] if is_mp3 else [],
            }
            if os.path.exists("cookies.txt"):
                # Only use if it's real Netscape format
                with open("cookies.txt", errors="ignore") as f:
                    if "# Netscape" in f.read(500):
                        ydl_opts['cookiefile'] = "cookies.txt"
            os.makedirs("downloads", exist_ok=True)
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
                if is_mp3: filename = filename.rsplit(".", 1)[0] + ".mp3"
            return filename
        except Exception as e:
            last_err = f"{client}: {str(e)[:150]}"
            continue
    raise Exception(last_err)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Send me a YouTube link 🎥\n/mp3 + link for audio")

async def download(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    is_mp3 = text.startswith("/mp3")
    url = text.replace("/mp3", "").strip()
    if "youtube.com" not in url and "youtu.be" not in url:
        await update.message.reply_text("Send a valid YouTube link")
        return
    await update.message.reply_text("Downloading... wait ⏳")
    os.makedirs("downloads", exist_ok=True)
    errors = []

    # Try FreeAPI first - it downloads on THEIR server, not Render
    try:
        file_url = download_via_freeapi(url, is_mp3)
        filename = "downloads/file.mp3" if is_mp3 else "downloads/file.mp4"
        with requests.get(file_url, stream=True, timeout=120, headers={"User-Agent": "Mozilla/5.0"}) as dl:
            dl.raise_for_status()
            with open(filename, 'wb') as f:
                for chunk in dl.iter_content(chunk_size=8192):
                    f.write(chunk)
    except Exception as e:
        errors.append(f"FreeAPI: {e}")
        try:
            filename = download_via_ytdlp(url, is_mp3)
        except Exception as e2:
            errors.append(f"yt-dlp: {e2}")
            await update.message.reply_text("All failed ❌\n\n" + "\n".join(errors))
            return

    try:
        if is_mp3: await update.message.reply_audio(audio=open(filename, 'rb'))
        else: await update.message.reply_video(video=open(filename, 'rb'))
        os.remove(filename)
    except Exception as e:
        await update.message.reply_text(f"Error sending: {e} - file >50MB?")

if __name__ == "__main__":
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    threading.Thread(target=run_web, daemon=True).start()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, download))
    app.add_handler(CommandHandler("mp3", download))
    app.run_polling()
