from urllib.parse import urljoin, urlparse

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy.exc import IntegrityError
from models import db, User

auth_bp = Blueprint('auth', __name__)


def is_safe_url(target):
    """Проверяет, что редирект ведёт на тот же хост (защита от open redirect)."""
    if not target:
        return False
    ref = urlparse(request.host_url)
    test = urlparse(urljoin(request.host_url, target))
    return test.scheme in ('http', 'https') and ref.netloc == test.netloc


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('downloader_page'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        password2 = request.form.get('password2', '').strip()

        if not username or not password:
            flash('Заполни все поля!', 'error')
            return render_template('register.html')

        if len(username) < 3 or len(username) > 30:
            flash('Ник от 3 до 30 символов!', 'error')
            return render_template('register.html')

        if len(password) < 4:
            flash('Пароль минимум 4 символа!', 'error')
            return render_template('register.html')

        if password != password2:
            flash('Пароли не совпадают!', 'error')
            return render_template('register.html')

        if User.query.filter_by(username=username).first():
            flash('Этот ник уже занят!', 'error')
            return render_template('register.html')

        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            # Гонка при регистрации: ник успел занять другой запрос
            db.session.rollback()
            flash('Этот ник уже занят!', 'error')
            return render_template('register.html')

        login_user(user, remember=True)
        flash(f'Добро пожаловать, {username}! 🎉', 'success')
        return redirect(url_for('downloader_page'))

    return render_template('register.html')


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('downloader_page'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        user = User.query.filter_by(username=username).first()

        if user and user.check_password(password):
            login_user(user, remember=True)
            next_page = request.args.get('next')
            if not is_safe_url(next_page):
                next_page = url_for('downloader_page')
            flash(f'С возвращением, {username}! 👋', 'success')
            return redirect(next_page or url_for('downloader_page'))
        else:
            flash('Неверный ник или пароль!', 'error')

    return render_template('login.html')


@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Вы вышли из аккаунта', 'info')
    return redirect(url_for('auth.login'))