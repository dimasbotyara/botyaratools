import os
import time
import threading
from datetime import datetime


def cleanup_expired_files(app, db, DownloadLog):
    def run():
        while True:
            time.sleep(60)
            try:
                with app.app_context():
                    now = datetime.utcnow()
                    expired = DownloadLog.query.filter(
                        DownloadLog.status == 'done',
                        DownloadLog.expires_at.isnot(None),
                        DownloadLog.expires_at <= now
                    ).all()

                    for log in expired:
                        if log.file_path and os.path.exists(log.file_path):
                            try:
                                os.remove(log.file_path)
                                print(f"🗑️ Удалён: {log.file_path}")
                            except Exception as e:
                                print(f"⚠️ Ошибка удаления {log.file_path}: {e}")
                        log.status = 'expired'
                        log.file_path = None

                    if expired:
                        db.session.commit()

                    # Сирот убираем, только если нет активных задач: входной
                    # файл долгого сжатия/конвертации может лежать без
                    # изменений >15 минут, и уборка его удалит прямо во
                    # время работы задачи.
                    has_active = DownloadLog.query.filter(
                        DownloadLog.status.in_(['queued', 'downloading', 'processing'])
                    ).first() is not None
                    if has_active:
                        continue

                    referenced = {
                        log.file_path
                        for log in DownloadLog.query.filter(
                            DownloadLog.file_path.isnot(None)
                        ).all()
                    }

                    from config import Config
                    download_dir = Config.DOWNLOAD_FOLDER
                    if os.path.exists(download_dir):
                        for fname in os.listdir(download_dir):
                            fpath = os.path.join(download_dir, fname)
                            if fpath in referenced:
                                continue
                            if os.path.isfile(fpath):
                                try:
                                    age = time.time() - os.path.getmtime(fpath)
                                    if age > 900:
                                        os.remove(fpath)
                                        print(f"🗑️ Сирота удалён: {fpath}")
                                except Exception:
                                    pass
            except Exception as e:
                print(f"⚠️ Cleanup error: {e}")
                try:
                    db.session.rollback()
                except Exception:
                    pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    print("🧹 Очистка файлов запущена")
