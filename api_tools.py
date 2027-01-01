import os
import re
import threading
from flask import Blueprint, request, jsonify, send_file, abort
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from models import db, DownloadLog
from utils import generate_task_id, get_file_size_str, build_ytdlp_base_opts, make_download_filename
from config import Config
from datetime import datetime

tools_bp = Blueprint('tools', __name__, url_prefix='/api/tools')

_app = None
_socketio = None

ALLOWED_VIDEO = {'mp4', 'avi', 'mkv', 'mov', 'wmv', 'flv', 'webm', 'mpeg', 'mpg', 'm4v', '3gp'}
ALLOWED_AUDIO = {'mp3', 'wav', 'flac', 'ogg', 'aac', 'm4a', 'wma', 'opus', 'webm'}
ALLOWED_AUDIO_OUT = {'mp3', 'flac', 'wav', 'aac', 'opus', 'ogg'}
ALLOWED_BITRATES = {'64', '96', '128', '192', '256', '320'}


def init_tools_bp(app, socketio):
    global _app, _socketio
    _app = app
    _socketio = socketio


@tools_bp.route('/info', methods=['POST'])
@login_required
def video_info():
    import yt_dlp

    data = request.get_json()
    if not data:
        return jsonify({'error': 'Нет данных'}), 400

    url = str(data.get('url') or '').strip()
    if not url:
        return jsonify({'error': 'URL обязателен'}), 400
    if not url.startswith(('http://', 'https://')):
        return jsonify({'error': 'URL должен начинаться с http:// или https://'}), 400

    try:
        opts = {**build_ytdlp_base_opts(), 'skip_download': True, 'socket_timeout': 30}

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)

        if not info:
            return jsonify({'error': 'Не удалось получить информацию'}), 400

        formats = []
        for f in info.get('formats', []):
            formats.append({
                'format_id': f.get('format_id', '?'),
                'ext': f.get('ext', '?'),
                'resolution': f.get('resolution', 'audio only' if not f.get('height') else f'{f.get("width", "?")}x{f.get("height", "?")}'),
                'filesize': get_file_size_str(f.get('filesize') or f.get('filesize_approx')),
                'vcodec': f.get('vcodec', 'none'),
                'acodec': f.get('acodec', 'none'),
                'has_video': f.get('vcodec', 'none') != 'none',
                'has_audio': f.get('acodec', 'none') != 'none',
            })

        formats.sort(key=lambda x: (not (x['has_video'] and x['has_audio']), not x['has_video']))

        return jsonify({
            'title': info.get('title', 'Неизвестно'),
            'uploader': info.get('uploader', 'Неизвестно'),
            'duration': info.get('duration'),
            'duration_str': _format_duration(info.get('duration')),
            'view_count': info.get('view_count'),
            'thumbnail': info.get('thumbnail', ''),
            'webpage_url': info.get('webpage_url', url),
            'format_count': len(formats),
            'formats': formats[:30],
        })

    except Exception as e:
        return jsonify({'error': f'Ошибка: {str(e)[:200]}'}), 400


@tools_bp.route('/trim', methods=['POST'])
@login_required
def trim_video():
    from tasks import trim_video_task

    data = request.get_json()
    if not data:
        return jsonify({'error': 'Нет данных'}), 400

    # Значения могут прийти числами (start=80) — str() обязателен,
    # иначе .strip() падает; при этом 0 нельзя превращать в '' через `or`
    url = str(data.get('url') or '').strip()
    start_raw = data.get('start')
    end_raw = data.get('end')
    start_time = '' if start_raw is None else str(start_raw).strip()
    end_time = '' if end_raw is None else str(end_raw).strip()
    preset = str(data.get('preset') or '1080p')
    if preset not in ('best', '1080p', '720p', '480p'):
        preset = '1080p'

    if not url:
        return jsonify({'error': 'URL обязателен'}), 400
    if not url.startswith(('http://', 'https://')):
        return jsonify({'error': 'Некорректный URL'}), 400
    if not start_time or not end_time:
        return jsonify({'error': 'Укажите начало и конец'}), 400

    start_sec = _parse_time_input(start_time)
    end_sec = _parse_time_input(end_time)

    if start_sec is None or end_sec is None:
        return jsonify({'error': 'Неверный формат времени'}), 400
    if end_sec <= start_sec:
        return jsonify({'error': 'Конец должен быть позже начала'}), 400

    task_id = generate_task_id()

    log = DownloadLog(
        user_id=current_user.id,
        task_type='tools',
        url=url[:2048],
        status='queued',
        preset=f'trim_{preset}'
    )
    db.session.add(log)
    db.session.commit()

    thread = threading.Thread(
        target=trim_video_task,
        args=(_app, db, DownloadLog, _socketio, current_user.id,
              task_id, log.id, url, start_sec, end_sec, preset),
        daemon=True
    )
    thread.start()

    return jsonify({'task_id': task_id, 'log_id': log.id, 'message': 'Обрезка начата'})


@tools_bp.route('/extract-audio', methods=['POST'])
@login_required
def extract_audio():
    from tasks import extract_audio_task

    if 'file' not in request.files:
        return jsonify({'error': 'Файл не загружен'}), 400

    file = request.files['file']
    audio_format = request.form.get('format', 'mp3')
    quality = request.form.get('quality', '320')
    # Произвольное значение уходило прямо в ffmpeg -b:a {quality}k
    if quality not in ALLOWED_BITRATES:
        quality = '320'

    if not file or not file.filename:
        return jsonify({'error': 'Пустой файл'}), 400

    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in ALLOWED_VIDEO:
        return jsonify({'error': f'Формат .{ext} не поддерживается'}), 400
    if audio_format not in ALLOWED_AUDIO_OUT:
        audio_format = 'mp3'

    task_id = generate_task_id()
    safe_name = secure_filename(file.filename) or f'video.{ext}'
    input_path = os.path.join(Config.DOWNLOAD_FOLDER, f"{task_id}_input_{safe_name}")

    try:
        file.save(input_path)
    except Exception as e:
        return jsonify({'error': f'Ошибка: {str(e)}'}), 500

    file_size = os.path.getsize(input_path)
    if file_size == 0:
        os.remove(input_path)
        return jsonify({'error': 'Файл пустой'}), 400
    if file_size > Config.MAX_VIDEO_SIZE:
        os.remove(input_path)
        return jsonify({'error': 'Файл слишком большой'}), 400

    log = DownloadLog(
        user_id=current_user.id,
        task_type='tools',
        title=file.filename[:500],
        status='queued',
        preset=f'extract_{audio_format}',
        file_size=file_size
    )
    db.session.add(log)
    db.session.commit()

    thread = threading.Thread(
        target=extract_audio_task,
        args=(_app, db, DownloadLog, _socketio, current_user.id,
              task_id, log.id, input_path, audio_format, quality),
        daemon=True
    )
    thread.start()

    return jsonify({'task_id': task_id, 'log_id': log.id, 'original_size': get_file_size_str(file_size)})


@tools_bp.route('/convert-audio', methods=['POST'])
@login_required
def convert_audio():
    from tasks import convert_audio_task

    if 'file' not in request.files:
        return jsonify({'error': 'Файл не загружен'}), 400

    file = request.files['file']
    output_format = request.form.get('format', 'mp3')
    bitrate = request.form.get('bitrate', '192')
    if bitrate not in ALLOWED_BITRATES:
        bitrate = '192'

    if not file or not file.filename:
        return jsonify({'error': 'Пустой файл'}), 400

    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in ALLOWED_AUDIO:
        return jsonify({'error': f'Формат .{ext} не поддерживается'}), 400
    if output_format not in ALLOWED_AUDIO_OUT:
        output_format = 'mp3'

    task_id = generate_task_id()
    safe_name = secure_filename(file.filename) or f'audio.{ext}'
    input_path = os.path.join(Config.DOWNLOAD_FOLDER, f"{task_id}_input_{safe_name}")

    try:
        file.save(input_path)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

    file_size = os.path.getsize(input_path)
    if file_size == 0:
        os.remove(input_path)
        return jsonify({'error': 'Файл пустой'}), 400
    # Лимит размера, как в extract-audio: раньше конвертер принимал до 5 ГБ из MAX_CONTENT_LENGTH
    if file_size > Config.MAX_VIDEO_SIZE:
        os.remove(input_path)
        return jsonify({'error': 'Файл слишком большой'}), 400

    log = DownloadLog(
        user_id=current_user.id,
        task_type='tools',
        title=file.filename[:500],
        status='queued',
        preset=f'convert_{output_format}',
        file_size=file_size
    )
    db.session.add(log)
    db.session.commit()

    thread = threading.Thread(
        target=convert_audio_task,
        args=(_app, db, DownloadLog, _socketio, current_user.id,
              task_id, log.id, input_path, output_format, bitrate),
        daemon=True
    )
    thread.start()

    return jsonify({'task_id': task_id, 'log_id': log.id, 'original_size': get_file_size_str(file_size)})


@tools_bp.route('/file/<int:log_id>')
@login_required
def tools_file(log_id):
    log = db.session.get(DownloadLog, log_id)
    if not log:
        abort(404)
    if log.user_id != current_user.id:
        abort(403)
    if log.status != 'done' or not log.file_path or not os.path.exists(log.file_path):
        abort(404)
    if log.expires_at and datetime.utcnow() > log.expires_at:
        abort(410)

    # Красивое имя
    ext = log.filename.rsplit('.', 1)[-1] if log.filename and '.' in log.filename else 'mp4'
    title = log.title or 'file'
    if '.' in title:
        title = title.rsplit('.', 1)[0]

    prefix = None
    if log.preset and log.preset.startswith('trim'):
        prefix = 'обрезка'
    elif log.preset and log.preset.startswith('extract'):
        prefix = 'аудио'
    elif log.preset and log.preset.startswith('convert'):
        prefix = 'конвертировано'

    pretty_name = make_download_filename(title, ext, prefix)

    return send_file(log.file_path, as_attachment=True, download_name=pretty_name)


@tools_bp.route('/history')
@login_required
def full_history():
    task_type = request.args.get('type', 'all')
    query = DownloadLog.query.filter_by(user_id=current_user.id)
    if task_type != 'all':
        query = query.filter_by(task_type=task_type)

    logs = query.order_by(DownloadLog.created_at.desc()).limit(100).all()

    return jsonify([{
        'id': l.id,
        'task_type': l.task_type,
        'url': l.url,
        'title': l.title,
        'status': l.status,
        'preset': l.preset,
        'file_size': l.file_size,
        'file_size_str': get_file_size_str(l.file_size) if l.file_size else None,
        'error': l.error_message,
        'created_at': l.created_at.isoformat() if l.created_at else None,
        'completed_at': l.completed_at.isoformat() if l.completed_at else None,
    } for l in logs])


def _parse_time_input(time_str):
    time_str = time_str.strip()
    try:
        return float(time_str)
    except ValueError:
        pass
    match = re.match(r'^(?:(\d+):)?(\d{1,2}):(\d{1,2})$', time_str)
    if match:
        return int(match.group(1) or 0) * 3600 + int(match.group(2)) * 60 + int(match.group(3))
    return None


def _format_duration(seconds):
    if not seconds:
        return 'Неизвестно'
    seconds = int(seconds)
    h, m, s = seconds // 3600, (seconds % 3600) // 60, seconds % 60
    return f'{h}:{m:02d}:{s:02d}' if h > 0 else f'{m}:{s:02d}'