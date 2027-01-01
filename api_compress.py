import os
import threading
from flask import Blueprint, request, jsonify, send_file, abort
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from models import db, DownloadLog
from utils import generate_task_id, get_file_size_str, make_download_filename
from config import Config
from datetime import datetime

compress_bp = Blueprint('compress', __name__, url_prefix='/api/compress')

_app = None
_socketio = None

ALLOWED_INPUT = {'mp4', 'avi', 'mkv', 'mov', 'wmv', 'flv', 'webm', 'mpeg', 'mpg', 'm4v', '3gp'}
ALLOWED_OUTPUT = {'mp4', 'mkv', 'webm', 'avi', 'mov'}

# Пресеты из tasks._build_compress_command + custom_size
ALLOWED_PRESETS = {
    'discord_8mb', 'discord_10mb', 'discord_25mb', 'discord_50mb',
    'discord_100mb', 'discord_500mb', 'telegram', 'telegram_2gb',
    'whatsapp', 'whatsapp_100mb', 'viber', 'vk',
    'instagram_reels', 'instagram_story', 'tiktok', 'youtube_short', 'twitter',
    'ultralight', 'light', 'medium', 'heavy', 'ultra_compress', 'potato',
    'gaming_clip', 'gaming_hq', 'replay_small',
    'scale_4k', 'scale_1080p', 'scale_720p', 'scale_480p', 'scale_360p',
    'custom_size',
}


def init_compress_bp(app, socketio):
    global _app, _socketio
    _app = app
    _socketio = socketio


@compress_bp.route('/start', methods=['POST'])
@login_required
def start_compress():
    from tasks import compress_video_task

    if 'file' not in request.files:
        return jsonify({'error': 'Файл не загружен'}), 400

    file = request.files['file']
    preset = request.form.get('preset', 'medium')
    target_size = request.form.get('target_size', None)
    output_format = request.form.get('format', 'mp4').lower()
    encode_speed = request.form.get('encode_speed', 'medium')
    remove_audio = request.form.get('remove_audio', '0') == '1'
    fast_start = request.form.get('fast_start', '1') == '1'

    if preset not in ALLOWED_PRESETS:
        preset = 'medium'

    # int('abc') раньше падал с ValueError и отдавал 500
    try:
        max_fps = int(float(request.form.get('max_fps', '0') or '0'))
    except (ValueError, TypeError):
        return jsonify({'error': 'max_fps должен быть числом'}), 400

    # Целевой размер для custom_size валидируем сразу: нечисло/неположительное
    # значение раньше тихо превращалось в пресет medium
    target_mb = None
    if preset == 'custom_size':
        if not target_size:
            return jsonify({'error': 'Укажите целевой размер'}), 400
        try:
            target_mb = float(target_size)
        except (ValueError, TypeError):
            return jsonify({'error': 'Целевой размер должен быть числом'}), 400
        if target_mb <= 0 or target_mb > 5000:
            return jsonify({'error': 'Целевой размер должен быть от 0 до 5000 МБ'}), 400
    elif target_size:
        # Как и раньше: явно переданный target_size включает режим размера
        try:
            parsed = float(target_size)
            if 0 < parsed <= 5000:
                target_mb = parsed
        except (ValueError, TypeError):
            target_mb = None

    if not file or not file.filename:
        return jsonify({'error': 'Пустое имя файла'}), 400

    original_name = file.filename
    ext = ''
    if '.' in original_name:
        ext = original_name.rsplit('.', 1)[-1].lower()

    if ext not in ALLOWED_INPUT:
        return jsonify({'error': f'Формат .{ext} не поддерживается'}), 400

    if output_format not in ALLOWED_OUTPUT:
        output_format = 'mp4'

    valid_speeds = ['ultrafast', 'superfast', 'veryfast', 'faster', 'fast', 'medium', 'slow', 'slower', 'veryslow']
    if encode_speed not in valid_speeds:
        encode_speed = 'medium'

    if max_fps < 0 or max_fps > 120:
        max_fps = 0

    task_id = generate_task_id()

    safe_name = secure_filename(original_name)
    if not safe_name:
        safe_name = f'video.{ext}'

    input_path = os.path.join(Config.DOWNLOAD_FOLDER, f"{task_id}_input_{safe_name}")

    try:
        file.save(input_path)
    except Exception as e:
        return jsonify({'error': f'Ошибка сохранения: {str(e)}'}), 500

    file_size = os.path.getsize(input_path)

    if file_size > Config.MAX_VIDEO_SIZE:
        os.remove(input_path)
        return jsonify({'error': f'Файл слишком большой: {get_file_size_str(file_size)} (макс 5 ГБ)'}), 400

    if file_size == 0:
        os.remove(input_path)
        return jsonify({'error': 'Файл пустой'}), 400

    log = DownloadLog(
        user_id=current_user.id,
        task_type='compress',
        title=original_name[:500],
        status='queued',
        preset=preset,
        file_size=file_size
    )
    db.session.add(log)
    db.session.commit()

    thread = threading.Thread(
        target=compress_video_task,
        args=(_app, db, DownloadLog, _socketio, current_user.id,
              task_id, log.id, input_path, preset, target_mb, output_format,
              encode_speed, remove_audio, fast_start, max_fps),
        daemon=True
    )
    thread.start()

    return jsonify({
        'task_id': task_id,
        'log_id': log.id,
        'message': 'Сжатие начато',
        'original_size': get_file_size_str(file_size)
    })


@compress_bp.route('/file/<int:log_id>')
@login_required
def compress_file(log_id):
    log = db.session.get(DownloadLog, log_id)
    if not log:
        abort(404)

    if log.user_id != current_user.id:
        abort(403)

    if log.status != 'done' or not log.file_path or not os.path.exists(log.file_path):
        abort(404, description='Файл не найден')

    if log.expires_at and datetime.utcnow() > log.expires_at:
        abort(410, description='Файл истёк')

    # "Мой клип (сжато).mp4"
    ext = log.filename.rsplit('.', 1)[-1] if log.filename and '.' in log.filename else 'mp4'
    original_title = log.title or 'video'
    # Убираем расширение из title если есть
    if '.' in original_title:
        original_title = original_title.rsplit('.', 1)[0]
    pretty_name = make_download_filename(original_title, ext, 'сжато')

    return send_file(
        log.file_path,
        as_attachment=True,
        download_name=pretty_name
    )