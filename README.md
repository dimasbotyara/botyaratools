# 🔧 botyaratools

> **A self-hosted web app for downloading, compressing, converting, and processing video & audio from 1000+ platforms.** yt-dlp + ffmpeg with a clean dark UI, user accounts, and task history.

**⚠️ This is a wrapper UI for `yt-dlp` and `ffmpeg` — you must have both installed on your system.**

---

## ✨ Features

### ⬇️ Media Downloader
- **1000+ platforms** via `yt-dlp` — YouTube, VK, TikTok, Twitter/X, Instagram, Reddit, Twitch, and everything else yt-dlp supports
- **Flexible quality** — up to 1080p Full HD (or higher, depending on source)
- **Audio & video formats** — MP4, MKV, WebM, MP3, FLAC, WAV, Opus, M4A
- **Metadata & subtitles** — optionally embed thumbnails and subtitle tracks
- **Large files** — handles long videos (~10 hours) and big files (~5 GB)

### 🗜️ Video Compressor
- **Preset-based compression** — Discord / Telegram-optimized, or custom target sizes
- **Fine-grained controls** — target size, resolution, encoding speed, audio removal

### 🎵 Music Search
- **Search songs and artists** — top results in **320 kbps MP3**
- **Auto-embedded cover art and ID3 metadata** — title, artist, album

### 🛠️ Media Processing Tools
- **Link analysis** — inspect available formats and sizes before downloading
- **URL trimming** — download specific fragments using start/end timestamps
- **Audio extraction & conversion** — pull audio from local videos and convert between MP3, WAV, FLAC, OGG, AAC, M4A, WMA, OPUS

### 👥 User Management & History
- **Registration & authentication** — multi-user
- **Task execution history** — see everything you've downloaded/compressed/converted
- **Per-user settings**

---

## 🚀 Quick Start

### Prerequisites

- **Python 3.10+**
- **FFmpeg** (required for extraction & compression)
- **yt-dlp** — installs as a Python dependency, but the binary must be on `PATH` if you use it standalone

### Install FFmpeg

<details>
<summary><b>Arch Linux / CachyOS</b></summary>

```bash
sudo pacman -S ffmpeg
```
</details>

<details>
<summary><b>Ubuntu / Debian</b></summary>

```bash
sudo apt install ffmpeg
```
</details>

<details>
<summary><b>Fedora</b></summary>

```bash
sudo dnf install ffmpeg    # RPM Fusion may be required
```
</details>

<details>
<summary><b>Alpine Linux</b></summary>

```bash
sudo apk add ffmpeg
```
</details>

<details>
<summary><b>macOS (Homebrew)</b></summary>

```bash
brew install ffmpeg
```
</details>

<details>
<summary><b>Windows</b></summary>

```powershell
choco install ffmpeg -y
# or
winget install --id=Gyan.FFmpeg -e
# or
scoop install ffmpeg
```

Or grab a static build from [ffmpeg.org/download.html](https://ffmpeg.org/download.html) and add `C:\ffmpeg\bin` to your `PATH`.
</details>

### Install botyaratools

```bash
git clone https://github.com/dimasbotyara/botyaratools.git
cd botyaratools

python -m venv venv
source venv/bin/activate      # Linux / macOS
# venv\Scripts\activate       # Windows

pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:8000** in your browser. 🎉

---

## 📁 Project Structure

```
botyaratools/
├── app.py                # 🎯 Flask entry point
├── config.py             # Configuration
├── models.py             # SQLAlchemy models (users, tasks, history)
├── auth.py               # Auth blueprint (register / login / logout)
├── utils.py              # Helpers
├── cleanup.py            # Temp file cleanup
├── tasks.py              # Background task runner
│
├── api_download.py       # ⬇️ Downloader endpoints
├── api_compress.py       # 🗜️ Compressor endpoints
├── api_music.py          # 🎵 Music search endpoints
├── api_tools.py          # 🛠️ Media processing endpoints
├── api_settings.py       # ⚙️ Settings endpoints
│
├── templates/            # Jinja2 templates
│   ├── base.html         # Base layout
│   ├── login.html        # Login
│   ├── register.html     # Register
│   ├── downloader.html   # Downloader UI
│   ├── compressor.html   # Compressor UI
│   ├── music.html        # Music search
│   ├── tools.html        # Media tools
│   ├── history.html      # Task history
│   └── settings.html     # User settings
│
├── static/
│   ├── css/style.css     # Dark theme stylesheet
│   └── js/app.js         # Frontend logic
│
├── downloads/            # Output directory (gitignored)
├── app.db                # SQLite DB (auto-created, gitignored)
└── requirements.txt
```

---

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| **Backend** | Python 3, Flask |
| **Database** | SQLite + SQLAlchemy |
| **Media** | yt-dlp, FFmpeg |
| **Frontend** | Vanilla HTML5 / CSS3 / JavaScript |
| **Auth** | Flask session-based, password hashing |
| **Task system** | Background threads with per-user history |

No JS framework, no npm, no bundler. Just Flask + vanilla JS.

---

## 🔧 Configuration

Most settings live in `config.py` or in-app via **Settings**:

- **SECRET_KEY** — set the `SECRET_KEY` environment variable in production. If it's unset, a random key is generated at startup and all sessions are invalidated on restart.

- **Download path** — where files are saved (`downloads/` by default)
- **Max file size** — cap for downloads
- **Concurrent tasks** — how many downloads/compressions can run at once
- **Cleanup interval** — how often temp files are purged
- **User settings** — per-user defaults for quality, format, etc.

All user data lives in `app.db` (gitignored).

---

## 🐛 Troubleshooting

**"yt-dlp not found" or "ffmpeg not found"**
- Both must be on your `PATH`. Verify with `yt-dlp --version` and `ffmpeg -version`.
- On Windows, restart your terminal after adding FFmpeg to `PATH`.

**Downloads fail on some sites**
- yt-dlp supports 1000+ sites, but individual sites change their APIs constantly. Update yt-dlp: `pip install -U yt-dlp`.

**Slow downloads on YouTube**
- YouTube throttles anonymous downloads. yt-dlp's built-in workarounds usually handle it — make sure you're on the latest version.

**Compression produces a giant file**
- "Target size" is a soft goal. FFmpeg can only do so much with a short/action-heavy source. Lower the resolution or remove audio for better compression.

**Discord rejects the file**
- Discord's free tier caps uploads at 25 MB (10 MB on older servers). Use the **Discord preset** in the compressor — it targets ~10 MB.

**Database locks up with concurrent tasks**
- SQLite doesn't love high concurrency. Reduce concurrent tasks in settings, or migrate to PostgreSQL by swapping the SQLAlchemy URL in `config.py`.

---

## 🚧 Roadmap

- ⬜ Playlist / channel batch downloads
- ⬜ Scheduled downloads (queue tasks for later)
- ⬜ Postgres support
- ⬜ Docker image
- ⬜ Optional API tokens for headless use
- ⬜ Thumbnail preview before download

---

## ⚠️ Disclaimer

`botyaratools` is a **thin wrapper around yt-dlp and ffmpeg**. It doesn't bypass DRM or paywalls — it just gives those tools a nice UI.

You are responsible for respecting copyright and the terms of service of any site you download from. Don't use this to redistribute copyrighted content. **This project is for personal and educational use.**

---

## 📜 License

MIT — see [LICENSE](LICENSE).

---

## 👤 Author

**dimasbotyara** — [@dimasbotyara](https://github.com/dimasbotyara)

Made with 🔧, ☕, and a deep appreciation for what yt-dlp can do.

---

<div align="center">

**If you used this to grab a 3-hour lecture in FLAC, drop a ⭐**

</div>
