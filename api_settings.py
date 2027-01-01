from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from models import db, DownloadLog

settings_bp = Blueprint('settings', __name__, url_prefix='/api/settings')


@settings_bp.route('/theme', methods=['POST'])
@login_required
def set_theme():
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Нет данных'}), 400

    theme = str(data.get('theme') or 'dark')
    if theme not in ('dark', 'light'):
        return jsonify({'error': 'Тема должна быть dark или light'}), 400

    current_user.theme = theme
    db.session.commit()
    return jsonify({'theme': theme, 'message': 'Тема сохранена'})


@settings_bp.route('/profile')
@login_required
def profile():
    total_downloads = DownloadLog.query.filter_by(user_id=current_user.id).count()
    video_downloads = DownloadLog.query.filter_by(user_id=current_user.id, task_type='video').count()
    compressions = DownloadLog.query.filter_by(user_id=current_user.id, task_type='compress').count()
    music_searches = DownloadLog.query.filter_by(user_id=current_user.id, task_type='music').count()

    return jsonify({
        'username': current_user.username,
        'theme': current_user.theme,
        'created_at': current_user.created_at.isoformat() if current_user.created_at else None,
        'stats': {
            'total': total_downloads,
            'videos': video_downloads,
            'compressions': compressions,
            'music': music_searches
        }
    })