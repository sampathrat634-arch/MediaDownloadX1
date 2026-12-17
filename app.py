from flask import Flask, request, jsonify, send_from_directory, send_file
from flask_cors import CORS
import requests
import yt_dlp
import os
import subprocess
from io import BytesIO
from urllib.parse import urlparse
import smtplib
from email.message import EmailMessage
import threading
import time
import re
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().with_name(".env"), override=False)

def tiktok_cookie_opts():
    if os.path.isfile("cookies.txt"):
        return {"cookiefile": "cookies.txt"}
    return {}

app = Flask(__name__)
CORS(app)

download_progress = {}
media_progress = {}
mp3_progress = {}

FREESOUND_API_KEY = os.getenv("FREESOUND_API_KEY", "")
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")

headers = {
    "Authorization": PEXELS_API_KEY
}

# ================= BACKGROUND CLEANUP =================
def cleanup_old_downloads():
    while True:
        time.sleep(3600)  # Check every 1 hour (සුරක්ෂිතයි)
        try:
            if os.path.exists("downloads"):
                now = time.time()
                for f in os.listdir("downloads"):
                    fpath = os.path.join("downloads", f)
                    if os.path.isfile(fpath):
                        if now - os.path.getmtime(fpath) > 3600:
                            os.remove(fpath)
                            print("Cleaned up old file:", f)
        except Exception as e:
            print("Cleanup error:", e)

cleanup_thread = threading.Thread(target=cleanup_old_downloads, daemon=True)
cleanup_thread.start()

# ================= HOME =================
@app.route("/")
def home():
    return send_from_directory(".", "MediaDownloadX1.html")

# ================= YOUTUBE INFO =================
@app.route("/api/youtube-info", methods=["POST"])
def youtube_info():
    try:
        data = request.get_json()
        url = data.get("url")

        if not url:
            return jsonify({"success": False, "error": "YouTube URL is required"}), 400

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        best_by_height = {}
        for f in info.get("formats", []):
            height = f.get("height")
            vcodec = f.get("vcodec")
            ext = f.get("ext")

            if not height or not vcodec or vcodec == "none" or ext not in ["mp4", "webm", "mkv"]:
                continue

            filesize = f.get("filesize") or f.get("filesize_approx") or 0
            current = best_by_height.get(height)

            if current is None:
                best_by_height[height] = f
            else:
                current_size = current.get("filesize") or current.get("filesize_approx") or 0
                if filesize > current_size:
                    best_by_height[height] = f

        formats = []
        for height, f in best_by_height.items():
            formats.append({
                "height": height,
                "quality": f"{height}p",
                "format_id": f.get("format_id"),
                "ext": f.get("ext"),
                "filesize": f.get("filesize"),
                "filesize_approx": f.get("filesize_approx")
            })

        formats.sort(key=lambda x: x["height"], reverse=True)

        return jsonify({
            "success": True,
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "qualities": formats
        })

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# ================= FREESOUND API =================
@app.route("/api/sfx")
def sfx():
    if not FREESOUND_API_KEY:
        return jsonify({"success": False, "error": "Search service not configured."}), 503
    try:
        query = request.args.get("query", "").strip()
        page = request.args.get("page", 1, type=int)

        if not query:
            query = "sound effect"

        response = requests.get(
            "https://freesound.org/apiv2/search/",
            headers={"Authorization": f"Token {FREESOUND_API_KEY}"},
            params={
                "query": query, "page": page, "page_size": 20,
                "sort": "downloads_desc",
                "fields": "id,name,tags,username,license,duration,previews"
            },
            timeout=20
        )

        if response.status_code != 200:
            return jsonify({"success": False, "error": "Freesound search failed."}), response.status_code

        data = response.json()
        sounds = []
        for sound in data.get("results", []):
            previews = sound.get("previews", {})
            sounds.append({
                "id": sound.get("id"),
                "name": sound.get("name"),
                "tags": sound.get("tags", []),
                "username": sound.get("username"),
                "license": sound.get("license"),
                "duration": sound.get("duration", 0),
                "preview": previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3")
            })

        return jsonify({"success": True, "count": data.get("count", 0), "sounds": sounds})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/sfx-download")
def sfx_download():
    try:
        preview_url = request.args.get("url", "").strip()
        filename = request.args.get("filename", "sound-effect.mp3").strip()

        if not preview_url: return "Sound URL missing", 400
        parsed = urlparse(preview_url)
        if parsed.scheme != "https" or parsed.netloc != "cdn.freesound.org":
            return "Invalid sound URL", 400

        response = requests.get(preview_url, timeout=30)
        if response.status_code != 200: return "Failed to download sound", 500

        if not filename.lower().endswith(".mp3"): filename += ".mp3"
        safe_filename = "".join(c for c in filename if c.isalnum() or c in " -_().").strip()
        if not safe_filename: safe_filename = "sound-effect.mp3"

        return send_file(BytesIO(response.content), mimetype="audio/mpeg", as_attachment=True, download_name=safe_filename)
    except Exception as e:
        return str(e), 500

# ================= PEXELS PHOTOS =================
@app.route("/api/photos")
def photos():
    if not PEXELS_API_KEY:
        return jsonify({"success": False, "error": "Search service not configured."}), 503
    page = request.args.get("page", 1, type=int)
    query = request.args.get("query", "").strip()
    orientation = request.args.get("orientation", "").strip()

    if orientation not in ["", "portrait", "landscape", "square"]: orientation = ""

    if query:
        url = "https://api.pexels.com/v1/search"
        params = {"query": query, "page": page, "per_page": 50}
        if orientation: params["orientation"] = orientation
    else:
        url = "https://api.pexels.com/v1/curated"
        params = {"page": page, "per_page": 50}

    response = requests.get(url, headers=headers, params=params)
    if response.status_code != 200:
        return jsonify({"error": "Pexels API request failed"}), response.status_code

    data = response.json()
    if not query and orientation:
        filtered = []
        for photo in data.get("photos", []):
            width, height = photo.get("width", 0), photo.get("height", 0)
            if not width or not height: continue
            ratio = width / height
            if orientation == "portrait" and ratio < 0.80: filtered.append(photo)
            elif orientation == "landscape" and ratio > 1.25: filtered.append(photo)
            elif orientation == "square" and 0.90 <= ratio <= 1.10: filtered.append(photo)
        data["photos"] = filtered

    return jsonify(data)

@app.route("/api/download")
def download_photo():
    image_url = request.args.get("url")
    if not image_url: return "Image URL missing", 400
    response = requests.get(image_url)
    if response.status_code != 200: return "Failed to download image", 500
    return send_file(BytesIO(response.content), mimetype="image/jpeg", as_attachment=True, download_name="pexels-photo.jpg")

# ================= PEXELS VIDEOS =================
@app.route("/api/videos")
def videos():
    if not PEXELS_API_KEY:
        return jsonify({"success": False, "error": "Search service not configured."}), 503
    page = request.args.get("page", 1, type=int)
    query = request.args.get("query", "").strip()
    orientation = request.args.get("orientation", "").strip()

    if orientation not in ["", "portrait", "landscape", "square"]: orientation = ""

    if query:
        url = "https://api.pexels.com/v1/videos/search"
        params = {"query": query, "page": page, "per_page": 30}
        if orientation: params["orientation"] = orientation
    else:
        url = "https://api.pexels.com/v1/videos/popular"
        params = {"page": page, "per_page": 30}

    response = requests.get(url, headers=headers, params=params)
    if response.status_code != 200:
        return jsonify({"error": "Pexels video API request failed"}), response.status_code

    data = response.json()
    if not query and orientation:
        filtered = []
        for video in data.get("videos", []):
            width, height = video.get("width", 0), video.get("height", 0)
            if not width or not height: continue
            ratio = width / height
            if orientation == "portrait" and ratio < 0.80: filtered.append(video)
            elif orientation == "landscape" and ratio > 1.25: filtered.append(video)
            elif orientation == "square" and 0.90 <= ratio <= 1.10: filtered.append(video)
        data["videos"] = filtered

    return jsonify(data)

# ================= PROGRESS TRACKING =================
@app.route("/api/download-progress/<job_id>", methods=["GET"])
def get_download_progress(job_id):
    return jsonify(download_progress.get(job_id, {"status": "starting", "percent": 0, "speed": "", "eta": ""}))

@app.route("/api/media-progress/<job_id>", methods=["GET"])
def get_media_progress(job_id):
    return jsonify(media_progress.get(job_id, {"status": "starting", "percent": 0, "speed": 0, "eta": 0}))

@app.route("/api/mp3-progress/<job_id>", methods=["GET"])
def get_mp3_progress(job_id):
    return jsonify(mp3_progress.get(job_id, {"status": "starting", "percent": 0, "speed": 0, "eta": 0}))

def media_progress_hook(d, job_id):
    if d["status"] == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        downloaded = d.get("downloaded_bytes", 0)
        percent = round((downloaded / total) * 100, 1) if total else 0
        media_progress[job_id] = {"status": "downloading", "percent": percent, "speed": d.get("speed", 0), "eta": d.get("eta", 0)}
    elif d["status"] == "finished":
        media_progress[job_id] = {"status": "processing", "percent": 100, "speed": 0, "eta": 0}

def progress_hook(d, job_id):
    if d["status"] == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        downloaded = d.get("downloaded_bytes", 0)
        percent = round((downloaded / total) * 100, 1) if total else 0
        download_progress[job_id] = {"status": "downloading", "percent": percent, "speed": d.get("speed", 0), "eta": d.get("eta", 0)}
    elif d["status"] == "finished":
        download_progress[job_id] = {"status": "processing", "percent": 100, "speed": "", "eta": ""}

def mp3_progress_hook(d, job_id):
    if d["status"] == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        downloaded = d.get("downloaded_bytes", 0)
        percent = round((downloaded / total) * 100, 1) if total else 0
        mp3_progress[job_id] = {"status": "downloading", "percent": percent, "speed": d.get("speed", 0), "eta": d.get("eta", 0)}
    elif d["status"] == "finished":
        mp3_progress[job_id] = {"status": "processing", "percent": 100, "speed": 0, "eta": 0}

# ================= FILE SIZE PROBE (FIXED) =================
def probe_filesize(url, timeout=8):
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        r = requests.head(url, headers=headers, allow_redirects=True, timeout=timeout)
        cl = r.headers.get("Content-Length")
        if cl and cl.isdigit(): return int(cl)
    except Exception: pass
    
    try:
        h = dict(headers)
        h["Range"] = "bytes=0-1"
        r = requests.get(url, headers=h, allow_redirects=True, timeout=timeout, stream=True)
        cr = r.headers.get("Content-Range", "")
        if "/" in cr:
            total = cr.split("/")[-1]
            r.close()
            if total.isdigit(): return int(total)
        cl = r.headers.get("Content-Length")
        r.close()
        if cl and cl.isdigit(): return int(cl)
    except Exception: pass
    return 0

def get_filesize_from_info(info):
    candidates = []
    for f in (info.get("formats") or []):
        if f.get("url"): candidates.append((f.get("height") or 0, f["url"]))
    if info.get("url"): candidates.append((info.get("height") or 0, info["url"]))
    if not candidates: return 0
    candidates.sort(key=lambda x: x[0], reverse=True)
    for _, u in candidates[:2]:
        s = probe_filesize(u)
        if s: return s
    return 0

# ================= OTHER MEDIA (TikTok / FB / Insta) =================
@app.route("/api/media-info", methods=["POST"])
def media_info():
    try:
        data = request.get_json()
        url = data.get("url")

        if "tiktok.com" in url:
            try:
                response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, allow_redirects=True, timeout=15)
                url = response.url
            except Exception as e:
                return jsonify({"success": False, "error": f"Could not resolve TikTok link: {str(e)}"}), 400

        if not url: return jsonify({"success": False, "error": "Media URL is required"}), 400

        ydl_opts = {
            "quiet": True, "no_warnings": True, "skip_download": True,
            "http_headers": {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"},
            **tiktok_cookie_opts(), 
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)   

        size = get_filesize_from_info(info)   

        return jsonify({
            "success": True, "title": info.get("title"), "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"), "filesize": size or None, "filesize_approx": size or None, "url": url
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/media-download", methods=["POST"])
def media_download():
    try:
        data = request.get_json()
        url = data.get("url")
        job_id = data.get("job_id")

        if not url: return jsonify({"success": False, "error": "Media URL is required"}), 400
        if not job_id: return jsonify({"success": False, "error": "Job ID is required"}), 400

        if "tiktok.com" in url:
            try:
                response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, allow_redirects=True, timeout=20)
                url = response.url
            except Exception as e:
                return jsonify({"success": False, "error": f"Could not resolve TikTok link: {str(e)}"}), 400

        os.makedirs("downloads", exist_ok=True)

        ydl_opts = {
            "outtmpl": f"downloads/{job_id}_%(title).100s.%(ext)s",
            "format": "bestvideo+bestaudio/best", "merge_output_format": "mp4",
            "http_headers": {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            "socket_timeout": 60, "retries": 10, "fragment_retries": 10,
            **tiktok_cookie_opts(),
            "progress_hooks": [lambda d: media_progress_hook(d, job_id)],
            "concurrent_fragment_downloads": 1
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

        mp4_file = os.path.splitext(filename)[0] + ".mp4"
        media_progress[job_id] = {"status": "completed", "percent": 100, "speed": 0, "eta": 0}

        return jsonify({"success": True, "message": "Media downloaded successfully", "filename": os.path.basename(mp4_file)})
    except Exception as e:
        media_progress[job_id] = {"status": "failed", "percent": 0, "speed": 0, "eta": 0}
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/media-file")
def media_file():
    filename = request.args.get("filename")
    if not filename: return "Filename missing", 400
    filename = os.path.basename(filename)
    file_path = os.path.join("downloads", filename)
    if not os.path.isfile(file_path): return "File not found", 404

    response = send_file(file_path, as_attachment=True, download_name=filename)

    @response.call_on_close
    def delete_file():
        try:
            if os.path.isfile(file_path):
                os.remove(file_path)
                print("Temporary media file deleted:", filename)
        except Exception as e:
            print("Could not delete temporary file:", e)
    return response

# ================= YOUTUBE DOWNLOAD =================
@app.route("/api/youtube-download", methods=["POST"])
def youtube_download():
    try:
        data = request.get_json()
        url = data.get("url")
        quality = data.get("quality", "1080")
        job_id = data.get("job_id")

        if isinstance(quality, dict): quality = quality.get("height", "1080")
        if not url: return jsonify({"success": False, "error": "YouTube URL is required"}), 400

        quality_map = {"4K": "2160", "1440p": "1440", "1080p": "1080", "720p": "720", "480p": "480"}
        height = str(quality) if str(quality).isdigit() else quality_map.get(quality, "1080")

        os.makedirs("downloads", exist_ok=True)

        ydl_opts = {
            "outtmpl": f"downloads/{job_id}_%(title).100s.%(ext)s",
            "format": f"bestvideo[height<={height}]+bestaudio/best[height<={height}]",
            "merge_output_format": "mp4",
            "progress_hooks": [lambda d: progress_hook(d, job_id)],
            "retries": 10, "fragment_retries": 10, "socket_timeout": 30, "concurrent_fragment_downloads": 1,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

        mp4_file = os.path.splitext(filename)[0] + ".mp4"
        final_file = os.path.splitext(filename)[0] + "_final.mp4"

        download_progress[job_id] = {"status": "processing", "percent": 100, "speed": "", "eta": ""}

        # Convert Opus audio to AAC (Requires ffmpeg installed on server)
        subprocess.run(["ffmpeg", "-y", "-i", mp4_file, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", final_file], check=True)
        os.replace(final_file, mp4_file)
        
        download_progress[job_id] = {"status": "completed", "percent": 100, "speed": "", "eta": ""}
        return jsonify({"success": True, "message": "Video downloaded successfully", "filename": os.path.basename(mp4_file)})
    except Exception as e:
        download_progress[job_id] = {"status": "failed", "percent": 0, "speed": 0, "eta": 0}
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/youtube-file")
def youtube_file():
    filename = request.args.get("filename")
    if not filename: return "Filename missing", 400
    filename = os.path.basename(filename)
    file_path = os.path.join("downloads", filename)
    if not os.path.isfile(file_path): return "File not found", 404

    response = send_file(file_path, as_attachment=True, download_name=filename)

    @response.call_on_close
    def delete_file():
        try:
            if os.path.isfile(file_path):
                os.remove(file_path)
        except Exception as e:
            print("Could not delete temporary file:", e)
    return response

# ================= CONTACT FORM =================
@app.route("/api/contact", methods=["POST"])
def contact():
    try:
        data = request.get_json() or {}
        name = str(data.get("name", "")).strip()
        sender_email = str(data.get("email", "")).strip()
        topic = str(data.get("topic", "")).strip()
        message = str(data.get("message", "")).strip()

        if not name or not sender_email or not message:
            return jsonify({"success": False, "message": "Please fill in all required fields."}), 400

        receiver_email = os.getenv("RECEIVER_EMAIL", "")
        smtp_email = os.getenv("SMTP_EMAIL", "")
        smtp_password = os.getenv("SMTP_PASSWORD", "")

        if not (smtp_email and smtp_password and receiver_email):
            return jsonify({"success": False, "message": "Email service not configured."}), 503

        msg = EmailMessage()
        msg["Subject"] = f"MediaDownloadX Contact - {topic}"
        msg["From"] = smtp_email
        msg["To"] = receiver_email
        msg["Reply-To"] = sender_email
        msg.set_content(f"New message from MediaDownloadX\n\nName: {name}\nEmail: {sender_email}\nTopic: {topic}\n\nMessage:\n{message}")

        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(smtp_email, smtp_password)
            smtp.send_message(msg)

        return jsonify({"success": True, "message": "Message sent successfully."})
    except Exception as e:
        print("Contact email error:", type(e).__name__)
        return jsonify({"success": False, "message": "Could not send the message."}), 500

# ================= MP3 DOWNLOAD =================
@app.route("/api/mp3-download", methods=["POST"])
def mp3_download():
    try:
        data = request.get_json()
        url = data.get("url")
        job_id = data.get("job_id")

        if not url: return jsonify({"success": False, "error": "Media URL is required"}), 400
        if not job_id: return jsonify({"success": False, "error": "Job ID is required"}), 400

        os.makedirs("downloads", exist_ok=True)

        ydl_opts = {
            "outtmpl": f"downloads/{job_id}_%(title).100s.%(ext)s",
            "format": "bestaudio/best",
            "progress_hooks": [lambda d: mp3_progress_hook(d, job_id)],
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "320"}],
            "retries": 10, "fragment_retries": 10, "socket_timeout": 30
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

        mp3_file = os.path.splitext(filename)[0] + ".mp3"
        mp3_progress[job_id] = {"status": "completed", "percent": 100, "speed": 0, "eta": 0}

        return jsonify({"success": True, "message": "MP3 downloaded successfully", "filename": os.path.basename(mp3_file)})
    except Exception as e:
        mp3_progress[job_id] = {"status": "failed", "percent": 0, "speed": 0, "eta": 0}
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/mp3-file")
def mp3_file():
    filename = request.args.get("filename")
    if not filename: return "Filename missing", 400
    filename = os.path.basename(filename)
    file_path = os.path.join("downloads", filename)
    if not os.path.isfile(file_path): return "File not found", 404

    response = send_file(file_path, as_attachment=True, download_name=filename)

    @response.call_on_close
    def delete_file():
        try:
            if os.path.isfile(file_path):
                os.remove(file_path)
        except Exception as e:
            print("Could not delete temporary file:", e)
    return response

if __name__ == "__main__":
    # Production එකේදී Gunicorn වැනි WSGI server එකක් භාවිතා කිරීම වඩාත් සුදුසුයි.
    app.run(debug=False, threaded=True, host="127.0.0.1", port=5000)
