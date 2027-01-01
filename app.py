import os
from flask import Flask, render_template, redirect, url_for, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge
from flask_login import LoginManager, login_required, current_user
from flask_socketio import SocketIO, join_room
from config import Config
from models import db, User, DownloadLog
from auth import auth_bp
from api_download import download_bp, init_download_bp
from api_compress import compress_bp, init_compress_bp
from api_music import music_bp, init_music_bp
from api_settings import settings_bp
from api_tools import tools_bp, init_tools_bp
from cleanup import cleanup_expired_files

app = Flask(__name__)
app.config.from_object(Config)

db.init_app(app)

# Просто threading, без eventlet
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'auth.login'
login_manager.login_message = 'Войдите в аккаунт для продолжения'
login_manager.login_message_category = 'info'


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        # Подделанная/битая строка _user_id в куке — просто не авторизуем
        return None


@app.errorhandler(RequestEntityTooLarge)
def handle_too_large(error):
    # Превышен MAX_CONTENT_LENGTH — фронтенд ждёт JSON, а не HTML-страницу 413
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Файл слишком большой (макс. 5 ГБ)'}), 413
    return error


app.register_blueprint(auth_bp)
app.register_blueprint(download_bp)
app.register_blueprint(compress_bp)
app.register_blueprint(music_bp)
app.register_blueprint(settings_bp)
app.register_blueprint(tools_bp)

init_download_bp(app, socketio)
init_compress_bp(app, socketio)
init_music_bp(app, socketio)
init_tools_bp(app, socketio)


@socketio.on('connect')
def on_connect():
    try:
        if current_user.is_authenticated:
            join_room(f'user_{current_user.id}')
            print(f"🔌 {current_user.username} подключился")
    except Exception:
        pass


@socketio.on('join')
def on_join(data=None):
    try:
        if current_user.is_authenticated:
            join_room(f'user_{current_user.id}')
    except Exception:
        pass


@app.route('/api/active-tasks')
@login_required
def get_active_tasks():
    from tasks import task_progress
    from datetime import datetime

    active_logs = DownloadLog.query.filter(
        DownloadLog.user_id == current_user.id,
        DownloadLog.status.in_(['queued', 'downloading', 'processing'])
    ).order_by(DownloadLog.created_at.desc()).all()

    done_logs = DownloadLog.query.filter(
        DownloadLog.user_id == current_user.id,
        DownloadLog.status == 'done',
        DownloadLog.file_path.isnot(None),
        DownloadLog.expires_at > datetime.utcnow()
    ).order_by(DownloadLog.created_at.desc()).all()

    tasks = []

    # Фоновые потоки параллельно меняют task_progress — снимаем снимок,
    # иначе итерация может упасть с "dictionary changed size during iteration"
    progress_by_log = {}
    for tid, p in list(task_progress.items()):
        if isinstance(p, dict) and p.get('_log_id') is not None:
            progress_by_log[p['_log_id']] = p

    for log in active_logs:
        progress = progress_by_log.get(log.id)

        tasks.append({
            'log_id': log.id,
            'task_type': log.task_type,
            'title': log.title or log.url or 'Задача',
            'status': log.status,
            'progress': progress
        })

    for log in done_logs:
        remaining = int((log.expires_at - datetime.utcnow()).total_seconds())
        prefix = _get_api_prefix(log.task_type)
        tasks.append({
            'log_id': log.id,
            'task_type': log.task_type,
            'title': log.title or 'Готово',
            'status': 'done',
            'filename': log.filename,
            'file_size': log.file_size,
            'download_url': f'/api/{prefix}/file/{log.id}',
            'expires_in': max(remaining, 0)
        })

    return jsonify(tasks)


def _get_api_prefix(task_type):
    return {'video': 'download', 'compress': 'compress', 'music': 'music', 'tools': 'tools'}.get(task_type, 'download')


@app.route('/api/cancel/<int:log_id>', methods=['POST'])
@login_required
def cancel_task(log_id):
    from tasks import cancel_flags

    log = db.session.get(DownloadLog, log_id)
    if not log or log.user_id != current_user.id:
        return jsonify({'error': 'Не найдено'}), 404

    if log.status in ('queued', 'downloading', 'processing'):
        cancel_flags[log_id] = True
        log.status = 'error'
        log.error_message = 'Отменено пользователем'
        db.session.commit()

        socketio.emit('task_cancelled', {'log_id': log_id}, room=f'user_{current_user.id}')
        return jsonify({'message': 'Задача отменена'})

    return jsonify({'error': 'Нельзя отменить'}), 400


@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('downloader_page'))
    return redirect(url_for('auth.login'))


@app.route('/download')
@login_required
def downloader_page():
    return render_template('downloader.html')


@app.route('/compress')
@login_required
def compressor_page():
    return render_template('compressor.html')


@app.route('/music')
@login_required
def music_page():
    return render_template('music.html')


@app.route('/tools')
@login_required
def tools_page():
    return render_template('tools.html')


@app.route('/history')
@login_required
def history_page():
    return render_template('history.html')


@app.route('/settings')
@login_required
def settings_page():
    return render_template('settings.html')


if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
    Config.init_dirs()
    has_ffmpeg = Config.check_ffmpeg()
    if not has_ffmpeg:
        print("⚠️  Некоторые функции недоступны без ffmpeg")

    Config.check_cookies()
    Config.check_external_downloader()

    with app.app_context():
        db.create_all()
        print("✅ База данных готова")

    cleanup_expired_files(app, db, DownloadLog)


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8000))
    host = '0.0.0.0'
    print(f"\n🚀 Сервер: http://{host}:{port}")
    print("📱 Для телефона используй IP в сети\n")
    socketio.run(app, host=host, port=port, debug=True, allow_unsafe_werkzeug=True)
