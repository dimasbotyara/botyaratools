import os
import re
import traceback
import yt_dlp
import subprocess
from datetime import datetime, timedelta
from config import Config
from utils import (
    safe_filename, get_file_size_str,
    get_duration_str, get_ffmpeg_path,
    get_video_duration_ffprobe, build_ytdlp_base_opts
)

task_progress = {}
cancel_flags = {}


def is_cancelled(log_id):
    return cancel_flags.get(log_id, False)


def cleanup_cancel_flag(log_id):
    cancel_flags.pop(log_id, None)


def emit_progress(socketio, user_id, task_id, data, log_id=None):
    if log_id:
        data['_log_id'] = log_id
        data['log_id'] = log_id
    task_progress[task_id] = data
    try:
        socketio.emit('task_progress', {
            'task_id': task_id,
            **data
        }, room=f'user_{user_id}')
    except Exception as e:
        print(f"⚠️ Emit error: {e}")


# ==================== DOWNLOAD ====================

def download_video_task(app, db, DownloadLog, socketio, user_id, task_id, log_id, url, preset, options=None):
    with app.app_context():
        log = db.session.get(DownloadLog, log_id)
        if not log:
            return

        options = options or {}

        try:
            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            log.status = 'downloading'
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'info',
                'message': '🔍 Получаю информацию о видео...',
                'percent': 0,
                'title': url
            }, log_id)

            base_opts = build_ytdlp_base_opts()
            info_opts = {**base_opts, 'skip_download': True}

            with yt_dlp.YoutubeDL(info_opts) as ydl:
                info = ydl.extract_info(url, download=False)

            if not info:
                raise ValueError('Не удалось получить информацию о видео')

            if info.get('_type') in ('playlist', 'multi_video'):
                raise ValueError('Плейлисты пока не поддерживаются — вставьте ссылку на одно видео')

            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            title = info.get('title', 'video') or 'video'
            duration = info.get('duration')
            uploader = info.get('uploader', 'Неизвестно') or 'Неизвестно'
            view_count = info.get('view_count')
            thumbnail = info.get('thumbnail', '')

            if duration and duration > Config.MAX_VIDEO_DURATION:
                raise ValueError(f'Видео слишком длинное: {get_duration_str(duration)} (макс: 10ч)')

            log.title = title[:500]
            db.session.commit()

            views_str = f"{view_count:,}".replace(',', ' ') if view_count else 'Н/Д'

            emit_progress(socketio, user_id, task_id, {
                'status': 'info',
                'message': f'📹 {title}',
                'title': title,
                'duration': get_duration_str(duration),
                'uploader': uploader,
                'views': views_str,
                'thumbnail': thumbnail,
                'percent': 5
            }, log_id)

            safe_title = safe_filename(title)
            output_path = os.path.join(Config.DOWNLOAD_FOLDER, f"{task_id}_{safe_title}.%(ext)s")

            format_spec, postprocessors, extra_opts = _get_download_config(preset)

            def progress_hook(d):
                if is_cancelled(log_id):
                    raise InterruptedError('Отменено')

                if d['status'] == 'downloading':
                    total = d.get('total_bytes') or d.get('total_bytes_estimate', 0)
                    downloaded = d.get('downloaded_bytes', 0)
                    speed = d.get('speed')
                    eta = d.get('eta')

                    # Раньше тут только ставился флаг, а скачивание шло до
                    # конца и файл >5 ГБ успевал забивать диск. Прерываем
                    # по фактически скачанным байтам (оценка total врёт).
                    if downloaded and downloaded > Config.MAX_VIDEO_SIZE:
                        raise ValueError('Файл слишком большой (больше 5 ГБ)')

                    percent = (downloaded / total * 100) if total and total > 0 else 0
                    scaled_percent = 5 + (percent * 0.85)

                    emit_progress(socketio, user_id, task_id, {
                        'status': 'downloading',
                        'message': '⬇️ Скачивание...',
                        'percent': round(min(scaled_percent, 90), 1),
                        'downloaded': get_file_size_str(downloaded),
                        'total': get_file_size_str(total) if total else '?',
                        'speed': (get_file_size_str(speed) + '/с') if speed else '?',
                        'eta': get_duration_str(eta) if eta else '?',
                        'title': title,
                        'thumbnail': thumbnail
                    }, log_id)

                elif d['status'] == 'finished':
                    emit_progress(socketio, user_id, task_id, {
                        'status': 'processing',
                        'message': '🔄 Обработка...',
                        'percent': 90,
                        'title': title,
                        'thumbnail': thumbnail
                    }, log_id)

            ydl_opts = {**base_opts}
            ydl_opts['outtmpl'] = output_path
            ydl_opts['progress_hooks'] = [progress_hook]

            if format_spec:
                ydl_opts['format'] = format_spec
            if postprocessors:
                ydl_opts['postprocessors'] = postprocessors

            ydl_opts.update(extra_opts)

            if options.get('embed_subs'):
                ydl_opts['writesubtitles'] = True
                ydl_opts['writeautomaticsub'] = True
                ydl_opts['subtitleslangs'] = ['ru', 'en']
                if 'postprocessors' not in ydl_opts:
                    ydl_opts['postprocessors'] = []
                ydl_opts['postprocessors'].append({'key': 'FFmpegEmbedSubtitle'})

            if options.get('embed_thumb', True):
                if 'postprocessors' not in ydl_opts:
                    ydl_opts['postprocessors'] = []
                ydl_opts['postprocessors'].append({'key': 'EmbedThumbnail'})
                ydl_opts['writethumbnail'] = True

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ret = ydl.download([url])

            if ret:
                raise RuntimeError('yt-dlp завершился с ошибкой')

            if is_cancelled(log_id):
                _cleanup_task_files(task_id)
                raise InterruptedError('Отменено')

            downloaded_file = _find_downloaded_file(task_id)
            if not downloaded_file:
                raise FileNotFoundError('Файл не найден после скачивания')

            file_size = os.path.getsize(downloaded_file)

            if file_size > Config.MAX_VIDEO_SIZE:
                os.remove(downloaded_file)
                raise ValueError(f'Файл слишком большой: {get_file_size_str(file_size)}')

            log.status = 'done'
            log.file_path = downloaded_file
            log.filename = os.path.basename(downloaded_file)
            log.file_size = file_size
            log.completed_at = datetime.utcnow()
            log.expires_at = datetime.utcnow() + timedelta(seconds=Config.FILE_EXPIRY_SECONDS)
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'done',
                'message': f'✅ Готово! {title}',
                'percent': 100,
                'title': title,
                'filename': os.path.basename(downloaded_file),
                'file_size': get_file_size_str(file_size),
                'download_url': f'/api/download/file/{log.id}',
                'expires_in': Config.FILE_EXPIRY_SECONDS,
                'thumbnail': thumbnail
            }, log_id)

        except (InterruptedError, Exception) as e:
            error_msg = str(e)
            if 'Отменено' in error_msg:
                print(f"🚫 Задача {log_id} отменена")
            else:
                print(f"❌ Download error: {traceback.format_exc()}")

            _cleanup_task_files(task_id)

            log = db.session.get(DownloadLog, log_id)
            if log and log.status != 'error':
                log.status = 'error'
                log.error_message = error_msg[:1000]
                db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'error',
                'message': f'❌ {error_msg[:200]}',
                'percent': 0,
                'title': url
            }, log_id)

        finally:
            cleanup_cancel_flag(log_id)
            task_progress.pop(task_id, None)


def _get_download_config(preset):
    pp = []
    extra = {}

    video_presets = {
        'best': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best',
        '4k': 'bestvideo[height<=2160][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=2160]+bestaudio/best[height<=2160]',
        '2k': 'bestvideo[height<=1440][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1440]+bestaudio/best[height<=1440]',
        '1080p': 'bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]',
        '720p': 'bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best[height<=720]',
        '480p': 'bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=480]+bestaudio/best[height<=480]',
        '360p': 'bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=360]+bestaudio/best[height<=360]',
        '240p': 'bestvideo[height<=240][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=240]+bestaudio/best[height<=240]',
        '144p': 'bestvideo[height<=144][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=144]+bestaudio/best[height<=144]',
        'worst': 'worstvideo[ext=mp4]+worstaudio[ext=m4a]/worstvideo+worstaudio/worst',
    }

    if preset in video_presets:
        extra['merge_output_format'] = 'mp4'
        return video_presets[preset], pp, extra

    if preset == 'mobile_save':
        extra['merge_output_format'] = 'mp4'
        return 'bestvideo[height<=360][ext=mp4]+worstaudio[ext=m4a]/best[height<=360]', pp, extra
    if preset == 'mobile_hd':
        extra['merge_output_format'] = 'mp4'
        return 'bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]', pp, extra
    if preset == 'tv_4k':
        extra['merge_output_format'] = 'mkv'
        return 'bestvideo[height<=2160]+bestaudio/best', pp, extra

    if preset == 'audio_best':
        return 'bestaudio/best', [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'best'}], extra
    if preset == 'audio_mp3_320':
        return 'bestaudio/best', [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '320'}], extra
    if preset == 'audio_mp3_192':
        return 'bestaudio/best', [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'}], extra
    if preset == 'audio_mp3_128':
        return 'bestaudio/best', [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '128'}], extra
    if preset == 'audio_wav':
        return 'bestaudio/best', [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'wav'}], extra
    if preset == 'audio_flac':
        return 'bestaudio/best', [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'flac'}], extra
    if preset == 'audio_opus':
        return 'bestaudio/best', [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'opus'}], extra

    if preset == 'thumbnail':
        extra['skip_download'] = True
        extra['writethumbnail'] = True
        return None, [{'key': 'FFmpegThumbnailsConvertor', 'format': 'jpg'}], extra

    if preset == 'subs_only':
        extra['skip_download'] = True
        extra['writesubtitles'] = True
        extra['writeautomaticsub'] = True
        extra['subtitleslangs'] = ['ru', 'en', 'all']
        extra['subtitlesformat'] = 'srt/ass/vtt'
        return None, [], extra

    extra['merge_output_format'] = 'mp4'
    return 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best', pp, extra


# ==================== COMPRESS ====================

def compress_video_task(app, db, DownloadLog, socketio, user_id, task_id, log_id,
                        input_path, preset, target_size_mb=None, output_format='mp4',
                        encode_speed='medium', remove_audio=False, fast_start=True, max_fps=0):
    with app.app_context():
        log = db.session.get(DownloadLog, log_id)
        if not log:
            return

        try:
            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            if not os.path.exists(input_path):
                raise FileNotFoundError('Входной файл не найден')

            log.status = 'processing'
            db.session.commit()

            original_name = os.path.splitext(os.path.basename(input_path))[0]
            display_name = original_name
            if '_input_' in display_name:
                display_name = display_name.split('_input_', 1)[-1]

            output_filename = f"{task_id}_compressed_{safe_filename(display_name)}.{output_format}"
            output_path = os.path.join(Config.DOWNLOAD_FOLDER, output_filename)

            duration = get_video_duration_ffprobe(input_path)
            if not duration or duration <= 0:
                duration = 60
            original_size = os.path.getsize(input_path)

            emit_progress(socketio, user_id, task_id, {
                'status': 'processing',
                'message': f'🔄 Сжатие видео... ({get_file_size_str(original_size)})',
                'percent': 10,
                'title': display_name
            }, log_id)

            cmd = _build_compress_command(
                input_path, output_path, preset,
                target_size_mb, duration, output_format,
                encode_speed, remove_audio, fast_start, max_fps
            )

            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                errors='replace'
            )

            last_percent = 10
            for line in iter(process.stderr.readline, ''):
                if not line:
                    break

                if is_cancelled(log_id):
                    process.kill()
                    process.wait()
                    raise InterruptedError('Отменено')

                time_match = _parse_ffmpeg_time(line)
                if time_match is not None and duration > 0:
                    percent = min(95, 10 + (time_match / duration * 85))
                    if percent - last_percent >= 1:
                        last_percent = percent
                        emit_progress(socketio, user_id, task_id, {
                            'status': 'processing',
                            'message': f'🔄 Сжатие... {int(percent)}%',
                            'percent': round(percent, 1),
                            'title': display_name
                        }, log_id)

            process.wait()

            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            if process.returncode != 0:
                raise RuntimeError(f'ffmpeg ошибка (код {process.returncode})')

            if not os.path.exists(output_path):
                raise FileNotFoundError('Выходной файл не создан')

            output_size = os.path.getsize(output_path)
            if output_size == 0:
                os.remove(output_path)
                raise RuntimeError('Выходной файл пустой')

            compression_ratio = (1 - output_size / original_size) * 100 if original_size > 0 else 0

            try:
                os.remove(input_path)
            except Exception:
                pass

            log.status = 'done'
            log.file_path = output_path
            log.filename = output_filename
            log.file_size = output_size
            log.completed_at = datetime.utcnow()
            log.expires_at = datetime.utcnow() + timedelta(seconds=Config.FILE_EXPIRY_SECONDS)
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'done',
                'message': f'✅ Сжато! {get_file_size_str(original_size)} → {get_file_size_str(output_size)} (-{compression_ratio:.0f}%)',
                'percent': 100,
                'title': display_name,
                'filename': output_filename,
                'file_size': get_file_size_str(output_size),
                'original_size': get_file_size_str(original_size),
                'compression': f'{compression_ratio:.1f}%',
                'download_url': f'/api/compress/file/{log.id}',
                'expires_in': Config.FILE_EXPIRY_SECONDS
            }, log_id)

        except (InterruptedError, Exception) as e:
            error_msg = str(e)
            if 'Отменено' not in error_msg:
                print(f"❌ Compress error: {traceback.format_exc()}")

            try:
                if os.path.exists(input_path):
                    os.remove(input_path)
            except Exception:
                pass
            _cleanup_task_files(task_id)

            log = db.session.get(DownloadLog, log_id)
            if log and log.status != 'error':
                log.status = 'error'
                log.error_message = error_msg[:1000]
                db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'error',
                'message': f'❌ {error_msg[:200]}',
                'percent': 0
            }, log_id)

        finally:
            cleanup_cancel_flag(log_id)
            task_progress.pop(task_id, None)

def _build_compress_command(input_path, output_path, preset, target_size_mb,
                            duration, output_format, encode_speed='medium',
                            remove_audio=False, fast_start=True, max_fps=0):
    ffmpeg = get_ffmpeg_path()
    base = [ffmpeg, '-i', input_path, '-y', '-hide_banner']

    if target_size_mb and target_size_mb > 0:
        return _build_target_size_cmd(base, output_path, target_size_mb,
                                       duration, encode_speed, remove_audio, fast_start, max_fps,
                                       output_format=output_format)

    preset_configs = {
        'discord_8mb': {'target_mb': 8},
        'discord_10mb': {'target_mb': 10},
        'discord_25mb': {'target_mb': 25},
        'discord_50mb': {'target_mb': 50},
        'discord_100mb': {'target_mb': 100},
        'discord_500mb': {'target_mb': 500},
        'telegram': {'target_mb': 50},
        'telegram_2gb': {'target_mb': 2000},
        'whatsapp': {'target_mb': 16},
        'whatsapp_100mb': {'target_mb': 100},
        'viber': {'target_mb': 200},
        'vk': {'target_mb': 2000},
        'instagram_reels': {'target_mb': 100, 'scale': '1080:-2'},
        'instagram_story': {'target_mb': 30, 'scale': '1080:-2'},
        'tiktok': {'target_mb': 75, 'scale': '1080:-2'},
        'youtube_short': {'target_mb': 60, 'scale': '1080:-2'},
        'twitter': {'target_mb': 512},
        'ultralight': {'crf': '18', 'preset_x264': encode_speed},
        'light': {'crf': '23', 'preset_x264': encode_speed},
        'medium': {'crf': '26', 'preset_x264': encode_speed},
        'heavy': {'crf': '32', 'preset_x264': encode_speed},
        'ultra_compress': {'crf': '38', 'preset_x264': 'veryslow', 'scale': '640:-2'},
        'potato': {'crf': '45', 'preset_x264': 'ultrafast', 'scale': '320:-2', 'audio_br': '32k'},
        'gaming_clip': {'crf': '23', 'preset_x264': encode_speed, 'scale': '1280:-2'},
        'gaming_hq': {'crf': '20', 'preset_x264': encode_speed, 'scale': '1920:-2'},
        'replay_small': {'target_mb': 25, 'scale': '1280:-2'},
        'scale_4k': {'crf': '20', 'preset_x264': encode_speed, 'scale': '3840:-2'},
        'scale_1080p': {'crf': '22', 'preset_x264': encode_speed, 'scale': '1920:-2'},
        'scale_720p': {'crf': '24', 'preset_x264': encode_speed, 'scale': '1280:-2'},
        'scale_480p': {'crf': '26', 'preset_x264': encode_speed, 'scale': '854:-2'},
        'scale_360p': {'crf': '28', 'preset_x264': encode_speed, 'scale': '640:-2'},
    }

    config = preset_configs.get(preset, preset_configs['medium'])

    if 'target_mb' in config:
        return _build_target_size_cmd(
            base, output_path, config['target_mb'],
            duration, encode_speed, remove_audio, fast_start, max_fps,
            scale=config.get('scale'), output_format=output_format
        )

    video_codec, audio_codec = _container_codecs(output_format)
    speed = config.get('preset_x264', encode_speed)

    if video_codec == 'libvpx-vp9':
        # libvpx не понимает x264-пресеты; CRF без -b:v 0 не работает
        cmd = base + ['-c:v', video_codec, '-crf', config['crf'], '-b:v', '0',
                      '-cpu-used', str(_vp9_cpu_used(speed))]
    else:
        cmd = base + ['-c:v', video_codec, '-crf', config['crf'],
                      '-preset', speed]

    vf_filters = []
    if 'scale' in config:
        vf_filters.append(f"scale={config['scale']}")
    if max_fps and max_fps > 0:
        vf_filters.append(f"fps={max_fps}")
    if vf_filters:
        cmd += ['-vf', ','.join(vf_filters)]

    if remove_audio:
        cmd += ['-an']
    else:
        audio_br = config.get('audio_br', '128k')
        cmd += ['-c:a', audio_codec, '-b:a', audio_br]

    if fast_start and output_format in ('mp4', 'mov'):
        cmd += ['-movflags', '+faststart']

    cmd.append(output_path)
    return cmd


def _container_codecs(output_format):
    """Кодеки обязаны совпадать с контейнером: WebM принимает только
    VP8/VP9/AV1 + Vorbis/Opus (libx264/aac там падает), AVI не дружит с AAC."""
    if output_format == 'webm':
        return 'libvpx-vp9', 'libopus'
    if output_format == 'avi':
        return 'libx264', 'libmp3lame'
    return 'libx264', 'aac'


_VP9_CPU_USED = {
    'ultrafast': 8, 'superfast': 7, 'veryfast': 6, 'faster': 5,
    'fast': 4, 'medium': 3, 'slow': 2, 'slower': 1, 'veryslow': 0,
}


def _vp9_cpu_used(encode_speed):
    return _VP9_CPU_USED.get(encode_speed, 3)


def _build_target_size_cmd(base, output_path, target_mb, duration,
                            encode_speed, remove_audio, fast_start, max_fps, scale=None,
                            output_format='mp4'):
    target_bits = target_mb * 8 * 1024 * 1024

    if remove_audio:
        audio_bitrate = 0
    else:
        audio_bitrate = 96 * 1024 if target_mb < 50 else 128 * 1024

    video_bitrate = int((target_bits / max(duration, 1)) - audio_bitrate)
    video_bitrate = max(video_bitrate, 50000)

    video_codec, audio_codec = _container_codecs(output_format)

    cmd = base + [
        '-c:v', video_codec,
        '-b:v', str(video_bitrate),
        '-maxrate', str(int(video_bitrate * 1.5)),
        '-bufsize', str(int(video_bitrate * 2)),
    ]
    if video_codec == 'libvpx-vp9':
        cmd += ['-cpu-used', str(_vp9_cpu_used(encode_speed))]
    else:
        cmd += ['-preset', encode_speed]

    vf_filters = []
    if scale:
        vf_filters.append(f"scale={scale}")
    if max_fps and max_fps > 0:
        vf_filters.append(f"fps={max_fps}")
    if vf_filters:
        cmd += ['-vf', ','.join(vf_filters)]

    if remove_audio:
        cmd += ['-an']
    else:
        abr = '96k' if target_mb < 50 else '128k'
        cmd += ['-c:a', audio_codec, '-b:a', abr]

    if fast_start and output_format in ('mp4', 'mov'):
        cmd += ['-movflags', '+faststart']

    cmd.append(output_path)
    return cmd


# ==================== MUSIC ====================

def search_music_task(app, db, DownloadLog, socketio, user_id, task_id, log_id, query):
    with app.app_context():
        log = db.session.get(DownloadLog, log_id)
        if not log:
            return

        try:
            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            log.status = 'downloading'
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'info',
                'message': f'🔍 Ищу: "{query}"...',
                'percent': 10,
                'title': f'Поиск: {query}'
            }, log_id)

            base_opts = build_ytdlp_base_opts()
            search_opts = {**base_opts}

            # Префикс ytsearch3: в URL уже задаёт поиск; устаревшая опция
            # default_search удалена в современных версиях yt-dlp и вызывает падение.
            with yt_dlp.YoutubeDL(search_opts) as ydl:
                results = ydl.extract_info(f"ytsearch3:{query}", download=False)

            if not results:
                raise ValueError('Ничего не найдено!')

            entries = results.get('entries', [])
            if not entries:
                raise ValueError('Ничего не найдено!')

            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            tracks = []
            for i, entry in enumerate(entries[:3]):
                if not entry:
                    continue

                if is_cancelled(log_id):
                    raise InterruptedError('Отменено')

                track_task_id = f"{task_id}_t{i}"
                video_id = entry.get('id', '')
                # У поисковых записей 'url' может быть голым video_id —
                # yt-dlp такой "URL" не откроет. Нужен полный webpage_url.
                track_url = entry.get('webpage_url') or entry.get('url') or ''
                if not str(track_url).startswith(('http://', 'https://')):
                    track_url = f"https://www.youtube.com/watch?v={video_id}" if video_id else track_url
                track_title = entry.get('title', 'Неизвестно') or 'Неизвестно'

                emit_progress(socketio, user_id, task_id, {
                    'status': 'downloading',
                    'message': f'⬇️ Скачиваю трек {i + 1}/3: {track_title[:50]}',
                    'percent': 10 + (i * 25),
                    'title': f'Поиск: {query}',
                    'track_index': i
                }, log_id)

                safe_track = safe_filename(track_title)
                output_tmpl = os.path.join(
                    Config.DOWNLOAD_FOLDER,
                    f"{track_task_id}_{safe_track}.%(ext)s"
                )

                dl_opts = {**base_opts}
                dl_opts['format'] = 'bestaudio/best'
                dl_opts['outtmpl'] = output_tmpl
                dl_opts['postprocessors'] = [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': '320',
                }]
                dl_opts['writethumbnail'] = True

                try:
                    with yt_dlp.YoutubeDL(dl_opts) as ydl:
                        track_info = ydl.extract_info(track_url, download=True)
                except Exception as e:
                    print(f"⚠️ Не удалось скачать трек {i + 1}: {e}")
                    _cleanup_task_files(track_task_id)
                    continue

                if not track_info:
                    _cleanup_task_files(track_task_id)
                    continue

                mp3_file = None
                thumb_file = None
                for fname in os.listdir(Config.DOWNLOAD_FOLDER):
                    if fname.startswith(track_task_id):
                        fpath = os.path.join(Config.DOWNLOAD_FOLDER, fname)
                        if fname.endswith('.mp3'):
                            mp3_file = fpath
                        elif any(fname.endswith(ext) for ext in ['.jpg', '.png', '.webp']):
                            thumb_file = fpath

                if not mp3_file:
                    _cleanup_task_files(track_task_id)
                    continue

                try:
                    _add_music_metadata(mp3_file, thumb_file, track_info, query)
                except Exception as e:
                    print(f"⚠️ Metadata error: {e}")

                file_size = os.path.getsize(mp3_file)

                track_log = DownloadLog(
                    user_id=user_id,
                    task_type='music',
                    url=track_url,
                    title=track_title[:500],
                    filename=os.path.basename(mp3_file),
                    file_size=file_size,
                    status='done',
                    preset=query[:200],
                    file_path=mp3_file,
                    completed_at=datetime.utcnow(),
                    expires_at=datetime.utcnow() + timedelta(seconds=Config.FILE_EXPIRY_SECONDS)
                )
                db.session.add(track_log)
                db.session.commit()

                tracks.append({
                    'index': i,
                    'title': track_title,
                    'duration': get_duration_str(track_info.get('duration')),
                    'uploader': track_info.get('uploader', 'Неизвестно') or 'Неизвестно',
                    'file_size': get_file_size_str(file_size),
                    'download_url': f'/api/music/file/{track_log.id}',
                    'stream_url': f'/api/music/stream/{track_log.id}',
                    'thumbnail': track_info.get('thumbnail', ''),
                    'log_id': track_log.id
                })

            # Отмена во время скачивания последнего трека не должна
            # превращаться в 'done' и затирать статус 'error' из /api/cancel
            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            if not tracks:
                raise ValueError('Не удалось скачать ни одного трека')

            log.status = 'done'
            log.completed_at = datetime.utcnow()
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'done',
                'message': f'✅ Найдено {len(tracks)} треков!',
                'percent': 100,
                'tracks': tracks,
                'title': f'Поиск: {query}'
            }, log_id)

        except (InterruptedError, Exception) as e:
            error_msg = str(e)
            if 'Отменено' not in error_msg:
                print(f"❌ Music error: {traceback.format_exc()}")

            log = db.session.get(DownloadLog, log_id)
            if log and log.status != 'error':
                log.status = 'error'
                log.error_message = error_msg[:1000]
                db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'error',
                'message': f'❌ {error_msg[:200]}',
                'percent': 0,
                'title': f'Поиск: {query}'
            }, log_id)

        finally:
            cleanup_cancel_flag(log_id)
            task_progress.pop(task_id, None)


# ==================== TOOLS ====================

def trim_video_task(app, db, DownloadLog, socketio, user_id, task_id, log_id,
                    url, start_sec, end_sec, preset):
    with app.app_context():
        log = db.session.get(DownloadLog, log_id)
        if not log:
            return

        try:
            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            log.status = 'downloading'
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'info',
                'message': '🔍 Получаю информацию...',
                'percent': 5,
                'title': url
            }, log_id)

            base_opts = build_ytdlp_base_opts()
            info_opts = {**base_opts, 'skip_download': True}

            with yt_dlp.YoutubeDL(info_opts) as ydl:
                info = ydl.extract_info(url, download=False)

            if not info:
                raise ValueError('Не удалось получить информацию о видео')
            if info.get('_type') in ('playlist', 'multi_video'):
                raise ValueError('Плейлисты пока не поддерживаются — вставьте ссылку на одно видео')

            title = info.get('title', 'video') or 'video'
            thumbnail = info.get('thumbnail', '')

            log.title = f"✂️ {title} [{_fmt_time(start_sec)}-{_fmt_time(end_sec)}]"[:500]
            db.session.commit()

            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            emit_progress(socketio, user_id, task_id, {
                'status': 'downloading',
                'message': f'⬇️ Скачиваю фрагмент {_fmt_time(start_sec)} — {_fmt_time(end_sec)}',
                'percent': 15,
                'title': title,
                'thumbnail': thumbnail
            }, log_id)

            safe_title = safe_filename(title)
            output_path = os.path.join(Config.DOWNLOAD_FOLDER, f"{task_id}_{safe_title}_trim.%(ext)s")

            format_spec, _, extra = _get_download_config(preset)

            ydl_opts = {**base_opts}
            ydl_opts['format'] = format_spec or 'bestvideo+bestaudio/best'
            ydl_opts['outtmpl'] = output_path
            ydl_opts['merge_output_format'] = 'mp4'
            ydl_opts['download_ranges'] = lambda info_dict, ydl: [{'start_time': start_sec, 'end_time': end_sec}]
            ydl_opts['force_keyframes_at_cuts'] = True

            def progress_hook(d):
                if is_cancelled(log_id):
                    raise InterruptedError('Отменено')

                if d['status'] == 'downloading':
                    total = d.get('total_bytes') or d.get('total_bytes_estimate', 0)
                    downloaded = d.get('downloaded_bytes', 0)
                    if downloaded and downloaded > Config.MAX_VIDEO_SIZE:
                        raise ValueError('Файл слишком большой (больше 5 ГБ)')
                    percent = (downloaded / total * 100) if total > 0 else 0
                    scaled = 15 + (percent * 0.7)
                    emit_progress(socketio, user_id, task_id, {
                        'status': 'downloading',
                        'message': '⬇️ Скачиваю фрагмент...',
                        'percent': round(min(scaled, 85), 1),
                        'title': title,
                        'thumbnail': thumbnail
                    }, log_id)
                elif d['status'] == 'finished':
                    emit_progress(socketio, user_id, task_id, {
                        'status': 'processing',
                        'message': '🔄 Финальная обработка...',
                        'percent': 90,
                        'title': title,
                        'thumbnail': thumbnail
                    }, log_id)

            ydl_opts['progress_hooks'] = [progress_hook]

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ret = ydl.download([url])

            if ret:
                raise RuntimeError('yt-dlp завершился с ошибкой')

            if is_cancelled(log_id):
                _cleanup_task_files(task_id)
                raise InterruptedError('Отменено')

            downloaded_file = _find_downloaded_file(task_id)
            if not downloaded_file:
                raise FileNotFoundError('Файл не найден')

            file_size = os.path.getsize(downloaded_file)
            if file_size > Config.MAX_VIDEO_SIZE:
                os.remove(downloaded_file)
                raise ValueError(f'Файл слишком большой: {get_file_size_str(file_size)}')

            log.status = 'done'
            log.file_path = downloaded_file
            log.filename = os.path.basename(downloaded_file)
            log.file_size = file_size
            log.completed_at = datetime.utcnow()
            log.expires_at = datetime.utcnow() + timedelta(seconds=Config.FILE_EXPIRY_SECONDS)
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'done',
                'message': f'✅ Фрагмент готов! {_fmt_time(start_sec)} — {_fmt_time(end_sec)}',
                'percent': 100,
                'title': title,
                'filename': os.path.basename(downloaded_file),
                'file_size': get_file_size_str(file_size),
                'download_url': f'/api/tools/file/{log.id}',
                'expires_in': Config.FILE_EXPIRY_SECONDS,
                'thumbnail': thumbnail
            }, log_id)

        except (InterruptedError, Exception) as e:
            error_msg = str(e)
            if 'Отменено' not in error_msg:
                print(f"❌ Trim error: {traceback.format_exc()}")
            _cleanup_task_files(task_id)
            log = db.session.get(DownloadLog, log_id)
            if log and log.status != 'error':
                log.status = 'error'
                log.error_message = error_msg[:1000]
                db.session.commit()
            emit_progress(socketio, user_id, task_id, {
                'status': 'error', 'message': f'❌ {error_msg[:200]}', 'percent': 0
            }, log_id)

        finally:
            cleanup_cancel_flag(log_id)
            task_progress.pop(task_id, None)


def extract_audio_task(app, db, DownloadLog, socketio, user_id, task_id, log_id,
                       input_path, audio_format, quality):
    with app.app_context():
        log = db.session.get(DownloadLog, log_id)
        if not log:
            return

        try:
            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            if not os.path.exists(input_path):
                raise FileNotFoundError('Файл не найден')

            log.status = 'processing'
            db.session.commit()

            original_name = os.path.splitext(os.path.basename(input_path))[0]
            display_name = original_name
            if '_input_' in display_name:
                display_name = display_name.split('_input_', 1)[-1]

            output_filename = f"{task_id}_{safe_filename(display_name)}.{audio_format}"
            output_path = os.path.join(Config.DOWNLOAD_FOLDER, output_filename)
            original_size = os.path.getsize(input_path)

            emit_progress(socketio, user_id, task_id, {
                'status': 'processing',
                'message': f'🎵 Извлекаю аудио из {display_name}...',
                'percent': 20,
                'title': display_name
            }, log_id)

            ffmpeg = get_ffmpeg_path()
            cmd = [ffmpeg, '-i', input_path, '-y', '-hide_banner', '-vn']

            if audio_format == 'mp3':
                cmd += ['-c:a', 'libmp3lame', '-b:a', f'{quality}k']
            elif audio_format == 'flac':
                cmd += ['-c:a', 'flac']
            elif audio_format == 'wav':
                cmd += ['-c:a', 'pcm_s16le']
            elif audio_format == 'aac':
                cmd += ['-c:a', 'aac', '-b:a', f'{quality}k']
            elif audio_format == 'opus':
                cmd += ['-c:a', 'libopus', '-b:a', f'{quality}k']
            elif audio_format == 'ogg':
                cmd += ['-c:a', 'libvorbis', '-b:a', f'{quality}k']

            cmd.append(output_path)

            duration = get_video_duration_ffprobe(input_path) or 60

            process = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                universal_newlines=True, errors='replace'
            )

            for line in iter(process.stderr.readline, ''):
                if not line:
                    break
                if is_cancelled(log_id):
                    process.kill()
                    process.wait()
                    raise InterruptedError('Отменено')
                t = _parse_ffmpeg_time(line)
                if t is not None and duration > 0:
                    percent = min(95, 20 + (t / duration * 75))
                    emit_progress(socketio, user_id, task_id, {
                        'status': 'processing',
                        'message': f'🎵 Извлечение... {int(percent)}%',
                        'percent': round(percent, 1),
                        'title': display_name
                    }, log_id)

            process.wait()

            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            if process.returncode != 0:
                raise RuntimeError(f'ffmpeg ошибка (код {process.returncode})')

            if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
                raise RuntimeError('Выходной файл пустой')

            file_size = os.path.getsize(output_path)

            try:
                os.remove(input_path)
            except Exception:
                pass

            log.status = 'done'
            log.file_path = output_path
            log.filename = output_filename
            log.file_size = file_size
            log.completed_at = datetime.utcnow()
            log.expires_at = datetime.utcnow() + timedelta(seconds=Config.FILE_EXPIRY_SECONDS)
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'done',
                'message': f'✅ Аудио извлечено! {get_file_size_str(original_size)} → {get_file_size_str(file_size)}',
                'percent': 100,
                'title': display_name,
                'filename': output_filename,
                'file_size': get_file_size_str(file_size),
                'download_url': f'/api/tools/file/{log.id}',
                'expires_in': Config.FILE_EXPIRY_SECONDS
            }, log_id)

        except (InterruptedError, Exception) as e:
            error_msg = str(e)
            if 'Отменено' not in error_msg:
                print(f"❌ Extract error: {traceback.format_exc()}")
            try:
                if os.path.exists(input_path):
                    os.remove(input_path)
            except Exception:
                pass
            _cleanup_task_files(task_id)
            log = db.session.get(DownloadLog, log_id)
            if log and log.status != 'error':
                log.status = 'error'
                log.error_message = error_msg[:1000]
                db.session.commit()
            emit_progress(socketio, user_id, task_id, {
                'status': 'error', 'message': f'❌ {error_msg[:200]}', 'percent': 0
            }, log_id)

        finally:
            cleanup_cancel_flag(log_id)
            task_progress.pop(task_id, None)


def convert_audio_task(app, db, DownloadLog, socketio, user_id, task_id, log_id,
                       input_path, output_format, bitrate):
    with app.app_context():
        log = db.session.get(DownloadLog, log_id)
        if not log:
            return

        try:
            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            if not os.path.exists(input_path):
                raise FileNotFoundError('Файл не найден')

            log.status = 'processing'
            db.session.commit()

            original_name = os.path.splitext(os.path.basename(input_path))[0]
            display_name = original_name
            if '_input_' in display_name:
                display_name = display_name.split('_input_', 1)[-1]

            output_filename = f"{task_id}_{safe_filename(display_name)}.{output_format}"
            output_path = os.path.join(Config.DOWNLOAD_FOLDER, output_filename)
            original_size = os.path.getsize(input_path)

            emit_progress(socketio, user_id, task_id, {
                'status': 'processing',
                'message': f'🔄 Конвертирую в {output_format.upper()}...',
                'percent': 20,
                'title': display_name
            }, log_id)

            ffmpeg = get_ffmpeg_path()
            cmd = [ffmpeg, '-i', input_path, '-y', '-hide_banner']

            if output_format == 'mp3':
                cmd += ['-c:a', 'libmp3lame', '-b:a', f'{bitrate}k']
            elif output_format == 'flac':
                cmd += ['-c:a', 'flac']
            elif output_format == 'wav':
                cmd += ['-c:a', 'pcm_s16le']
            elif output_format == 'aac':
                cmd += ['-c:a', 'aac', '-b:a', f'{bitrate}k']
            elif output_format == 'opus':
                cmd += ['-c:a', 'libopus', '-b:a', f'{bitrate}k']
            elif output_format == 'ogg':
                cmd += ['-c:a', 'libvorbis', '-b:a', f'{bitrate}k']

            cmd.append(output_path)

            duration = get_video_duration_ffprobe(input_path) or 30

            process = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                universal_newlines=True, errors='replace'
            )

            for line in iter(process.stderr.readline, ''):
                if not line:
                    break
                if is_cancelled(log_id):
                    process.kill()
                    process.wait()
                    raise InterruptedError('Отменено')
                t = _parse_ffmpeg_time(line)
                if t is not None and duration > 0:
                    percent = min(95, 20 + (t / duration * 75))
                    emit_progress(socketio, user_id, task_id, {
                        'status': 'processing',
                        'message': f'🔄 Конвертация... {int(percent)}%',
                        'percent': round(percent, 1),
                        'title': display_name
                    }, log_id)

            process.wait()

            if is_cancelled(log_id):
                raise InterruptedError('Отменено')

            if process.returncode != 0:
                raise RuntimeError(f'ffmpeg ошибка (код {process.returncode})')

            if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
                raise RuntimeError('Выходной файл пустой')

            file_size = os.path.getsize(output_path)

            try:
                os.remove(input_path)
            except Exception:
                pass

            log.status = 'done'
            log.file_path = output_path
            log.filename = output_filename
            log.file_size = file_size
            log.completed_at = datetime.utcnow()
            log.expires_at = datetime.utcnow() + timedelta(seconds=Config.FILE_EXPIRY_SECONDS)
            db.session.commit()

            emit_progress(socketio, user_id, task_id, {
                'status': 'done',
                'message': f'✅ Конвертировано! {get_file_size_str(original_size)} → {get_file_size_str(file_size)}',
                'percent': 100,
                'title': display_name,
                'filename': output_filename,
                'file_size': get_file_size_str(file_size),
                'download_url': f'/api/tools/file/{log.id}',
                'expires_in': Config.FILE_EXPIRY_SECONDS
            }, log_id)

        except (InterruptedError, Exception) as e:
            error_msg = str(e)
            if 'Отменено' not in error_msg:
                print(f"❌ Convert error: {traceback.format_exc()}")
            try:
                if os.path.exists(input_path):
                    os.remove(input_path)
            except Exception:
                pass
            _cleanup_task_files(task_id)
            log = db.session.get(DownloadLog, log_id)
            if log and log.status != 'error':
                log.status = 'error'
                log.error_message = error_msg[:1000]
                db.session.commit()
            emit_progress(socketio, user_id, task_id, {
                'status': 'error', 'message': f'❌ {error_msg[:200]}', 'percent': 0
            }, log_id)

        finally:
            cleanup_cancel_flag(log_id)
            task_progress.pop(task_id, None)


# ==================== HELPERS ====================

def _add_music_metadata(mp3_path, thumb_path, info, search_query):
    from mutagen.mp3 import MP3
    from mutagen.id3 import ID3, TIT2, TPE1, TALB, APIC

    try:
        audio = MP3(mp3_path, ID3=ID3)
    except Exception:
        audio = MP3(mp3_path)
        try:
            audio.add_tags()
        except Exception:
            pass

    if audio.tags is None:
        audio.tags = ID3()

    title = info.get('title', search_query) or search_query
    artist = info.get('uploader', 'Unknown') or 'Unknown'
    album = info.get('album', search_query) or search_query

    audio.tags.add(TIT2(encoding=3, text=title))
    audio.tags.add(TPE1(encoding=3, text=artist))
    audio.tags.add(TALB(encoding=3, text=album))

    if thumb_path and os.path.exists(thumb_path):
        mime = 'image/jpeg'
        if thumb_path.endswith('.png'):
            mime = 'image/png'
        elif thumb_path.endswith('.webp'):
            mime = 'image/webp'
        try:
            with open(thumb_path, 'rb') as img:
                img_data = img.read()
                if len(img_data) > 0:
                    audio.tags.add(APIC(encoding=3, mime=mime, type=3, desc='Cover', data=img_data))
        except Exception as e:
            print(f"⚠️ Cover error: {e}")
        try:
            os.remove(thumb_path)
        except Exception:
            pass

    audio.save()


def _find_downloaded_file(task_id):
    download_dir = Config.DOWNLOAD_FOLDER
    candidates = []
    for fname in os.listdir(download_dir):
        if fname.startswith(task_id) and not fname.endswith(('.part', '.ytdl', '.temp')):
            fpath = os.path.join(download_dir, fname)
            if os.path.isfile(fpath) and os.path.getsize(fpath) > 0:
                candidates.append(fpath)
    if not candidates:
        return None
    candidates.sort(key=lambda f: os.path.getsize(f), reverse=True)
    return candidates[0]


def _cleanup_task_files(task_id):
    download_dir = Config.DOWNLOAD_FOLDER
    if not os.path.exists(download_dir):
        return
    for fname in os.listdir(download_dir):
        if fname.startswith(task_id):
            try:
                os.remove(os.path.join(download_dir, fname))
            except Exception:
                pass


def _parse_ffmpeg_time(line):
    match = re.search(r'time=(\d{2}):(\d{2}):(\d{2})\.(\d{2})', line)
    if match:
        h, m, s, _ = match.groups()
        return int(h) * 3600 + int(m) * 60 + int(s)
    return None


def _fmt_time(seconds):
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f'{h}:{m:02d}:{s:02d}'
    return f'{m}:{s:02d}'