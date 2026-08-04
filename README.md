# botyaratools 🚀🎬

A powerful, self-hosted web application built with Flask for downloading, compressing, converting, and processing video and audio files from 1000+ platforms. Features a clean, dark-themed responsive UI with user authentication. 🚀🎧🖤

## Features ✨

### 1. Media Downloader ⬇️🎥
- Multi-Platform Support: Download videos and audio from YouTube, VK, TikTok, Twitter/X, Instagram, Reddit, Twitch, and 1000+ other sites.
- Flexible Quality Options: Choose resolutions up to 1080p Full HD (or higher depending on source).
- Audio & Video Formats: Export to MP4, MKV, WebM, MP3, FLAC, WAV, Opus, M4A.
- Metadata & Subtitles: Optionally embed thumbnails and subtitles.
- Large File Support: Handles long videos (up to ~10 hours) and large files (up to ~5 GB).

### 2. Video Compressor 🗜️📦
- Preset-based Compression for messengers (Discord, Telegram) or custom sizes.
- Fine-grained controls: target size, resolution, encoding speed, audio removal.

### 3. Music Search 🎵🔎
- Search songs/artists and get top results in 320 kbps MP3.
- Auto-embed cover art and ID3 metadata (title, artist).

### 4. Media Processing Tools 🛠️🎚️
- Link Analysis: Inspect available formats and sizes before downloading.
- URL Trimming: Download specific fragments using start/end timestamps.
- Audio Extraction & Conversion: Extract audio from local videos and convert between MP3, WAV, FLAC, OGG, AAC, M4A, WMA, OPUS.

### 5. User Management & History 👥📜
- User registration and authentication.
- Task execution history and per-user settings.

## Tech Stack 🧰
- Backend: Python 3, Flask, SQLite / SQLAlchemy
- Media Processing: yt-dlp, FFmpeg
- Frontend: HTML5, CSS3, JavaScript (Vanilla UI with Dark Theme)

## Prerequisites ✅
- Python 3.10+
- FFmpeg (required for media extraction and compression)

Package install examples: 🛠️

- Arch Linux / CachyOS:

```bash
sudo pacman -S ffmpeg
```

- Ubuntu / Debian:

```bash
sudo apt install ffmpeg
```

- Fedora (may require RPM Fusion enabled):

```bash
sudo dnf install ffmpeg
```

- CentOS / RHEL (use dnf on newer releases or enable EPEL/RPM Fusion):

```bash
sudo yum install ffmpeg
# or
sudo dnf install ffmpeg
```

- Alpine Linux:

```bash
sudo apk add ffmpeg
```

- macOS (Homebrew):

```bash
brew install ffmpeg
```

- Windows (Chocolatey):

```powershell
choco install ffmpeg -y
```

- Windows (winget):

```powershell
winget install --id=Gyan.FFmpeg -e
```

- Windows (Scoop):

```powershell
scoop install ffmpeg
```

- Windows (Manual from official site):

1. Visit https://ffmpeg.org/download.html and choose a Windows build provider (e.g. Gyan, BtbN).
2. Download a static "release" ZIP, extract to a folder (e.g. C:\ffmpeg).
3. Add the FFmpeg bin folder to PATH (e.g. C:\ffmpeg\bin):
   - GUI: Start → Edit system environment variables → Environment Variables → Path → Edit → New → add C:\ffmpeg\bin → OK.
   - PowerShell (current user):

```powershell
[Environment]::SetEnvironmentVariable('Path', $env:Path + ';C:\ffmpeg\bin', 'User')
```

4. Open a new PowerShell/CMD and verify with:

```powershell
ffmpeg -version
```

Use admin rights if you need to install for all users.

If a distribution does not provide FFmpeg in official repos, enable common third-party repos (RPM Fusion, EPEL) or download FFmpeg builds from https://ffmpeg.org/download.html.
## Quick Start 🏁

Clone the repository and run locally:

```bash
git clone https://github.com/dimasbotyara/botyaratools.git
cd botyaratools

# create and activate venv
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# install dependencies
pip install -r requirements.txt

# run the app
python app.py
```

Open your browser at: http://127.0.0.1:8000 (or http://localhost:8000)

## License 📄⚖️
This project is licensed under the MIT License — see the LICENSE file for details.
