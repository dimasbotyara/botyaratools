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

                    from config import Config
                    download_dir = Config.DOWNLOAD_FOLDER
                    if os.path.exists(download_dir):
                        for fname in os.listdir(download_dir):
                            fpath = os.path.join(download_dir, fname)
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

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    print("🧹 Очистка файлов запущена")