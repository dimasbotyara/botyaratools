import os
import platform
import secrets
import shutil
import subprocess

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

_SECRET_KEY = os.environ.get('SECRET_KEY')
if not _SECRET_KEY:
    # Встроенный ключ по умолчанию нельзя оставлять: его знает любой, кто
    # видел исходники, и сессии можно подделывать. Генерируем случайный;
    # он сбрасывается при перезапуске (всех выкинет из аккаунта), поэтому
    # для продакшена обязательно задай SECRET_KEY через переменную окружения.
    _SECRET_KEY = secrets.token_hex(32)
    print('⚠️  SECRET_KEY не задан в окружении — сгенерирован временный. '
          'Сессии сбросятся при перезапуске сервера.')


class Config:
    SECRET_KEY = _SECRET_KEY
    SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(BASE_DIR, 'app.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # SQLite под конкурентной нагрузкой фоновых задач часто ловит
    # "database is locked" — ждём до 30 секунд, прежде чем падать.
    SQLALCHEMY_ENGINE_OPTIONS = {'connect_args': {'timeout': 30}}
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024 * 1024
    MAX_VIDEO_DURATION = 10 * 3600
    MAX_VIDEO_SIZE = 5 * 1024 * 1024 * 1024
    DOWNLOAD_FOLDER = os.path.join(BASE_DIR, 'downloads')
    FILE_EXPIRY_SECONDS = 600

    # ===== yt-dlp настройки =====
    # Путь к файлу cookies (None = не использовать)
    # Варианты:
    #   1. Файл: 'cookies.txt' (положить в корень проекта)
    #   2. Из браузера: 'firefox', 'chrome', 'chromium', 'edge', 'opera', 'brave', 'vivaldi', 'safari'
    #   3. None — без cookies
    YTDLP_COOKIES_FILE = None  # Например: os.path.join(BASE_DIR, 'cookies.txt')
    # По умолчанию куки не используются. Включайте явно, иначе на машинах без
    # указанного браузера (сервер/CI/Docker) каждое скачивание будет падать с
    # ошибкой "could not find <browser> cookie database".
    YTDLP_COOKIES_FROM_BROWSER = None  # Например: 'firefox' или 'chrome'

    # Прокси (None = не использовать)
    # Формат: 'socks5://127.0.0.1:9050' или 'http://user:pass@proxy:8080'
    YTDLP_PROXY = None

    # User-Agent (None = стандартный yt-dlp)
    YTDLP_USER_AGENT = None  # Или: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36...'

    # Географический обход
    YTDLP_GEO_BYPASS = True
    YTDLP_GEO_BYPASS_COUNTRY = None  # Например: 'US', 'DE', 'JP'

    # Ограничение скорости скачивания (None = без ограничений)
    # Формат: '50M' = 50 MB/s, '1M' = 1 MB/s
    YTDLP_RATE_LIMIT = None

    # Количество попыток при ошибке
    YTDLP_RETRIES = 10
    YTDLP_FRAGMENT_RETRIES = 10

    # Параллельные фрагменты (ускоряет скачивание)
    YTDLP_CONCURRENT_FRAGMENTS = 4

    # Sleep между запросами (обход rate-limit)
    # Помогает не получить бан от YouTube
    YTDLP_SLEEP_INTERVAL = 0  # секунд между видео
    YTDLP_SLEEP_INTERVAL_REQUESTS = 0  # секунд между запросами

    # Использовать ли встроенный extractor для обхода throttling
    YTDLP_EXTRACTOR_ARGS = {
        'youtube': {
            # Использовать веб-клиент вместо Android (иногда помогает)
            # Варианты: 'web', 'android', 'ios', 'mweb'
            'player_client': ['web'],
            # Получать формат через потоковые данные (обход throttling)
            'player_skip': [],
        }
    }

    # ===== Продвинутые настройки =====
    # Кастомные заголовки HTTP
    YTDLP_CUSTOM_HEADERS = {
        # 'Referer': 'https://www.youtube.com/',
        # 'Accept-Language': 'en-US,en;q=0.9',
    }

    # Внешние загрузчики (aria2c ускоряет в разы)
    # Требует установки: apt install aria2 / pkg install aria2
    YTDLP_EXTERNAL_DOWNLOADER = None  # 'aria2c' или None
    YTDLP_EXTERNAL_DOWNLOADER_ARGS = {
        'aria2c': [
            '--min-split-size=1M',
            '--max-connection-per-server=4',
            '--max-concurrent-downloads=4',
            '--split=4',
        ]
    }

    # Обход возрастных ограничений
    YTDLP_AGE_LIMIT = None  # None = без ограничений, 18 = разрешить 18+

    @staticmethod
    def detect_platform():
        system = platform.system().lower()
        prefix = os.environ.get('PREFIX', '')
        if 'TERMUX_VERSION' in os.environ or 'com.termux' in prefix:
            return 'termux'
        elif system == 'linux':
            return 'linux'
        elif system == 'windows':
            return 'windows'
        elif system == 'darwin':
            return 'macos'
        else:
            return system

    @staticmethod
    def check_ffmpeg():
        ffmpeg_path = shutil.which('ffmpeg')
        if ffmpeg_path:
            try:
                result = subprocess.run(
                    ['ffmpeg', '-version'],
                    capture_output=True, text=True, timeout=10
                )
                version_line = result.stdout.split('\n')[0] if result.stdout else 'unknown'
                print(f"✅ ffmpeg найден: {ffmpeg_path}")
                print(f"   Версия: {version_line}")
                return True
            except Exception as e:
                print(f"⚠️ ffmpeg ошибка: {e}")
                return False
        else:
            plat = Config.detect_platform()
            print("❌ ffmpeg НЕ найден!")
            if plat == 'windows':
                print("   Установи: winget install FFmpeg")
            elif plat == 'termux':
                print("   Установи: pkg install ffmpeg")
            elif plat == 'macos':
                print("   Установи: brew install ffmpeg")
            else:
                print("   Установи: sudo apt install ffmpeg")
            return False

    @staticmethod
    def check_external_downloader():
        """Проверяет наличие внешнего загрузчика"""
        dl = Config.YTDLP_EXTERNAL_DOWNLOADER
        if not dl:
            return

        path = shutil.which(dl)
        if path:
            print(f"✅ Внешний загрузчик {dl}: {path}")
        else:
            print(f"⚠️ Внешний загрузчик {dl} не найден")
            plat = Config.detect_platform()
            if dl == 'aria2c':
                if plat == 'termux':
                    print("   Установи: pkg install aria2")
                elif plat == 'windows':
                    print("   Установи: winget install aria2")
                else:
                    print("   Установи: sudo apt install aria2")
            Config.YTDLP_EXTERNAL_DOWNLOADER = None

    @staticmethod
    def check_cookies():
        """Проверяет настройки cookies"""
        if Config.YTDLP_COOKIES_FILE:
            cookie_path = Config.YTDLP_COOKIES_FILE
            if not os.path.isabs(cookie_path):
                cookie_path = os.path.join(BASE_DIR, cookie_path)
                Config.YTDLP_COOKIES_FILE = cookie_path

            if os.path.exists(cookie_path):
                size = os.path.getsize(cookie_path)
                print(f"🍪 Cookies файл: {cookie_path} ({size} байт)")
            else:
                print(f"⚠️ Cookies файл не найден: {cookie_path}")
                Config.YTDLP_COOKIES_FILE = None

        elif Config.YTDLP_COOKIES_FROM_BROWSER:
            browser = Config.YTDLP_COOKIES_FROM_BROWSER
            print(f"🍪 Cookies из браузера: {browser}")
            plat = Config.detect_platform()
            if plat == 'termux':
                print("   ⚠️ Импорт из браузера может не работать в Termux")

        else:
            print("🍪 Cookies: не настроены (некоторые видео могут быть недоступны)")

    @staticmethod
    def init_dirs():
        os.makedirs(Config.DOWNLOAD_FOLDER, exist_ok=True)
        print(f"📁 Папка загрузок: {Config.DOWNLOAD_FOLDER}")
        print(f"🖥️  Платформа: {Config.detect_platform()}")