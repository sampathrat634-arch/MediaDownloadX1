# MediaDownloadX

A Flask web app for media conversion, photo and video search with Pexels, and sound discovery with Freesound. Use only media you have permission to download and follow the applicable service terms.

## Local setup on Windows

Install Python 3.12 and FFmpeg. Ensure ffmpeg and ffprobe are on PATH. In the project directory run the following commands.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Place your private .env beside app.py. If you do not have a .env file, copy .env.example to .env and fill in the values. Keep this file off GitHub. Existing environment variables take priority.

| Variable | Purpose |
| --- | --- |
| FREESOUND_API_KEY | Sound search |
| PEXELS_API_KEY | Photo and video search |
| SMTP_EMAIL | Gmail sender account |
| SMTP_PASSWORD | Gmail app password |
| RECEIVER_EMAIL | Destination for contact messages |

```powershell
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000/ in a browser. Flask serves both the interface and API. Missing credentials disable only the corresponding integrations.

## Repository and hosting

Commit .env.example and .gitignore. Never upload .env, private archives or cookies. If any credentials were published, revoke and replace them before reuse.

GitHub stores the source code. Running the backend requires a Python server with FFmpeg and writable temporary storage. The built-in server is for local use. Before public deployment, restrict outbound requests, configure access controls and rate limits, and review download size and storage limits.
