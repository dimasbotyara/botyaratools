import os
import re
import uuid
import subprocess
import shutil


def generate_task_id():
    return str(uuid.uuid4()).replace('-', '')[:12]


def safe_filename(name):
    if not name:
        return 'download'
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)
    name = name.strip('. ')
    name = re.sub(r'_+', '_', name)
    name = re.sub(r'\s+', ' ', name)
    if len(name) > 200:
        name = name[:200]
    return name or 'download'


def make_download_filename(title, ext, prefix=None):
    """
    Создаёт красивое имя для скачивания.
    'Rick Astley - Never Gonna Give You Up' + 'mp4' → 'Rick Astley - Never Gonna Give You Up.mp4'
    С prefix: 'compressed' → 'Rick Astley - Never Gonna Give You Up (compressed).mp4'
    """
    clean = safe_filename(title)
    if prefix:
        return f"{clean} ({prefix}).{ext}"
    return f"{clean}.{ext}"


def make_storage_filename(task_id, title, ext, prefix=None):
    """
    Создаёт имя для хранения на сервере (с task_id для уникальности).
    Но download_name будет красивым через make_download_filename.
    """
    clean = safe_filename(title)
    if prefix:
        return f"{task_id}_{clean}_{prefix}.{ext}"
    return f"{task_id}_{clean}.{ext}"


def get_file_size_str(size_bytes):
    if size_bytes is None or size_bytes == 0:
        return 'Неизвестно'
    if isinstance(size_bytes, float) and size_bytes < 0:
        return 'Неизвестно'
    for unit in ['Б', 'КБ', 'МБ', 'ГБ']:
        if abs(size_bytes) < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} ТБ"


def get_duration_str(seconds):
    if seconds is None:
        return 'Неизвестно'
    try:
        seconds = int(float(seconds))
    except (ValueError, TypeError):
        return 'Неизвестно'
    if seconds < 0:
        return 'Неизвестно'
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours > 0:
        return f"{hours}ч {minutes}м {secs}с"
    elif minutes > 0:
        return f"{minutes}м {secs}с"
    else:
        return f"{secs}с"


def get_ffmpeg_path():
    path = shutil.which('ffmpeg')
    return path if path else 'ffmpeg'


def get_ffprobe_path():
    path = shutil.which('ffprobe')
    return path if path else 'ffprobe'


def get_video_duration_ffprobe(filepath):
    try:
        result = subprocess.run([
            get_ffprobe_path(),
            '-v', 'error',
            '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1',
            filepath
        ], capture_output=True, text=True, timeout=30)
        duration = result.stdout.strip()
        if duration:
            return float(duration)
        return None
    except Exception:
        return None


def build_ytdlp_base_opts():
    from config import Config
    import os

    opts = {
        'quiet': True,
        'no_warnings': True,
        'no_color': True,
        'retries': Config.YTDLP_RETRIES,
        'fragment_retries': Config.YTDLP_FRAGMENT_RETRIES,
        'concurrent_fragment_downloads': Config.YTDLP_CONCURRENT_FRAGMENTS,
        'extractor_retries': 5,
        'file_access_retries': 5,
        'ignoreerrors': False,
    }

    if Config.YTDLP_COOKIES_FILE and os.path.exists(Config.YTDLP_COOKIES_FILE):
        opts['cookiefile'] = Config.YTDLP_COOKIES_FILE

    if Config.YTDLP_COOKIES_FROM_BROWSER:
        opts['cookiesfrombrowser'] = (Config.YTDLP_COOKIES_FROM_BROWSER,)

    if Config.YTDLP_PROXY:
        opts['proxy'] = Config.YTDLP_PROXY

    if Config.YTDLP_USER_AGENT:
        opts['http_headers'] = opts.get('http_headers', {})
        opts['http_headers']['User-Agent'] = Config.YTDLP_USER_AGENT

    if Config.YTDLP_CUSTOM_HEADERS:
        if 'http_headers' not in opts:
            opts['http_headers'] = {}
        opts['http_headers'].update(Config.YTDLP_CUSTOM_HEADERS)

    if Config.YTDLP_GEO_BYPASS:
        opts['geo_bypass'] = True
    if Config.YTDLP_GEO_BYPASS_COUNTRY:
        opts['geo_bypass_country'] = Config.YTDLP_GEO_BYPASS_COUNTRY

    if Config.YTDLP_RATE_LIMIT:
        opts['ratelimit'] = _parse_rate_limit(Config.YTDLP_RATE_LIMIT)

    if Config.YTDLP_SLEEP_INTERVAL:
        opts['sleep_interval'] = Config.YTDLP_SLEEP_INTERVAL

    if Config.YTDLP_SLEEP_INTERVAL_REQUESTS:
        opts['sleep_interval_requests'] = Config.YTDLP_SLEEP_INTERVAL_REQUESTS

    if Config.YTDLP_EXTRACTOR_ARGS:
        extractor_args = {}
        for extractor, args in Config.YTDLP_EXTRACTOR_ARGS.items():
            formatted_args = []
            for key, values in args.items():
                if isinstance(values, list):
                    for v in values:
                        formatted_args.append(f"{key}={v}")
                else:
                    formatted_args.append(f"{key}={values}")
            if formatted_args:
                extractor_args[extractor] = formatted_args
        if extractor_args:
            opts['extractor_args'] = extractor_args

    if Config.YTDLP_EXTERNAL_DOWNLOADER:
        opts['external_downloader'] = Config.YTDLP_EXTERNAL_DOWNLOADER
        if Config.YTDLP_EXTERNAL_DOWNLOADER_ARGS:
            dl_name = Config.YTDLP_EXTERNAL_DOWNLOADER
            if dl_name in Config.YTDLP_EXTERNAL_DOWNLOADER_ARGS:
                opts['external_downloader_args'] = {
                    dl_name: Config.YTDLP_EXTERNAL_DOWNLOADER_ARGS[dl_name]
                }

    if Config.YTDLP_AGE_LIMIT is not None:
        opts['age_limit'] = Config.YTDLP_AGE_LIMIT

    ffmpeg_dir = os.path.dirname(get_ffmpeg_path())
    if ffmpeg_dir:
        opts['ffmpeg_location'] = ffmpeg_dir

    return opts


def _parse_rate_limit(limit_str):
    if not limit_str:
        return None
    limit_str = str(limit_str).strip().upper()
    try:
        if limit_str.endswith('M'):
            return int(float(limit_str[:-1]) * 1024 * 1024)
        elif limit_str.endswith('K'):
            return int(float(limit_str[:-1]) * 1024)
        elif limit_str.endswith('G'):
            return int(float(limit_str[:-1]) * 1024 * 1024 * 1024)
        else:
            return int(limit_str)
    except (ValueError, TypeError):
        return None