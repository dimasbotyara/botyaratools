import os
import threading
from flask import Blueprint, request, jsonify, send_file, abort
from flask_login import login_required, current_user
from models import db, DownloadLog
from utils import generate_task_id, make_download_filename
from datetime import datetime

download_bp = Blueprint('download', __name__, url_prefix='/api/download')

ALLOWED_PRESETS = {
    'best', '4k', '2k', '1080p', '720p', '480p', '360p', '240p', '144p', 'worst',
    'mobile_save', 'mobile_hd', 'tv_4k',
    'audio_best', 'audio_mp3_320', 'audio_mp3_192', 'audio_mp3_128',
    'audio_wav', 'audio_flac', 'audio_opus',
    'thumbnail', 'subs_only',
}


def _as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ('1', 'true', 'yes'):
            return True
        if lowered in ('0', 'false', 'no', ''):
            return False
    if value is None:
        return default
    return bool(value)

_app = None
_socketio = None


def init_download_bp(app, socketio):
    global _app, _socketio
    _app = app
    _socketio = socketio


@download_bp.route('/start', methods=['POST'])
@login_required
def start_download():
    from tasks import download_video_task

    data = request.get_json()
    if not data:
        return jsonify({'error': 'Нет данных'}), 400

    # Клиент может прислать не строки (числа/списки) — приводим к строке,
    # иначе .strip() падает с AttributeError и отдает 500 вместо 400
    url = str(data.get('url') or '').strip()
    preset = str(data.get('preset') or 'best')
    if preset not in ALLOWED_PRESETS:
        preset = 'best'
    embed_subs = _as_bool(data.get('embed_subs', False))
    embed_thumb = _as_bool(data.get('embed_thumb', True), default=True)

    if not url:
        return jsonify({'error': 'URL обязателен'}), 400

    if not url.startswith(('http://', 'https://')):
        return jsonify({'error': 'URL должен начинаться с http:// или https://'}), 400

    task_id = generate_task_id()

    options = {
        'embed_subs': embed_subs,
        'embed_thumb': embed_thumb,
    }

    log = DownloadLog(
        user_id=current_user.id,
        task_type='video',
        url=url[:2048],
        status='queued',
        preset=preset
    )
    db.session.add(log)
    db.session.commit()

    thread = threading.Thread(
        target=download_video_task,
        args=(_app, db, DownloadLog, _socketio, current_user.id, task_id, log.id, url, preset, options),
        daemon=True
    )
    thread.start()

    return jsonify({
        'task_id': task_id,
        'log_id': log.id,
        'message': 'Задача добавлена в очередь'
    })


@download_bp.route('/file/<int:log_id>')
@login_required
def download_file(log_id):
    log = db.session.get(DownloadLog, log_id)
    if not log:
        abort(404)

    if log.user_id != current_user.id:
        abort(403)

    if log.status != 'done':
        abort(404, description='Файл ещё не готов')

    if not log.file_path or not os.path.exists(log.file_path):
        abort(404, description='Файл не найден')

    if log.expires_at and datetime.utcnow() > log.expires_at:
        abort(410, description='Файл истёк')

    # Красивое имя: "Rick Astley - Never Gonna Give You Up.mp4"
    ext = log.filename.rsplit('.', 1)[-1] if log.filename and '.' in log.filename else 'mp4'
    pretty_name = make_download_filename(log.title or 'video', ext)

    return send_file(
        log.file_path,
        as_attachment=True,
        download_name=pretty_name
    )


@download_bp.route('/history')
@login_required
def history():
    logs = DownloadLog.query.filter_by(
        user_id=current_user.id,
        task_type='video'
    ).order_by(DownloadLog.created_at.desc()).limit(50).all()

    return jsonify([{
        'id': l.id,
        'url': l.url,
        'title': l.title,
        'status': l.status,
        'preset': l.preset,
        'file_size': l.file_size,
        'created_at': l.created_at.isoformat() if l.created_at else None,
        'error': l.error_message
    } for l in logs])