import os
import threading
from flask import Blueprint, request, jsonify, send_file, abort
from flask_login import login_required, current_user
from models import db, DownloadLog
from utils import generate_task_id, make_download_filename
from datetime import datetime

music_bp = Blueprint('music', __name__, url_prefix='/api/music')

_app = None
_socketio = None


def init_music_bp(app, socketio):
    global _app, _socketio
    _app = app
    _socketio = socketio


@music_bp.route('/search', methods=['POST'])
@login_required
def search_music():
    from tasks import search_music_task

    data = request.get_json()
    if not data:
        return jsonify({'error': 'Нет данных'}), 400

    # Не-строковый query (число) раньше ронял .strip() с 500
    query = str(data.get('query') or '').strip()

    if not query:
        return jsonify({'error': 'Введите запрос'}), 400

    if len(query) > 200:
        return jsonify({'error': 'Запрос слишком длинный (макс 200 символов)'}), 400

    task_id = generate_task_id()

    log = DownloadLog(
        user_id=current_user.id,
        task_type='music',
        url=query[:200],
        title=f'Поиск: {query[:100]}',
        status='queued',
        preset=query[:200]
    )
    db.session.add(log)
    db.session.commit()

    thread = threading.Thread(
        target=search_music_task,
        args=(_app, db, DownloadLog, _socketio, current_user.id, task_id, log.id, query),
        daemon=True
    )
    thread.start()

    return jsonify({
        'task_id': task_id,
        'log_id': log.id,
        'message': 'Поиск начат'
    })


@music_bp.route('/file/<int:log_id>')
@login_required
def music_file(log_id):
    log = db.session.get(DownloadLog, log_id)
    if not log:
        abort(404)

    if log.user_id != current_user.id:
        abort(403)

    if log.status != 'done' or not log.file_path or not os.path.exists(log.file_path):
        abort(404, description='Файл не найден')

    if log.expires_at and datetime.utcnow() > log.expires_at:
        abort(410, description='Файл истёк')

    # "Artist - Song Name.mp3"
    pretty_name = make_download_filename(log.title or 'track', 'mp3')

    return send_file(
        log.file_path,
        as_attachment=True,
        download_name=pretty_name
    )


@music_bp.route('/stream/<int:log_id>')
@login_required
def stream_music(log_id):
    log = db.session.get(DownloadLog, log_id)
    if not log:
        abort(404)

    if log.user_id != current_user.id:
        abort(403)

    if log.status != 'done' or not log.file_path or not os.path.exists(log.file_path):
        abort(404, description='Файл не найден')

    if log.expires_at and datetime.utcnow() > log.expires_at:
        abort(410, description='Файл истёк')

    return send_file(
        log.file_path,
        mimetype='audio/mpeg',
        as_attachment=False
    )