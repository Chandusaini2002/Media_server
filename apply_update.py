"""Apply the v2.2 source update (PU Chrome Dashboard + Pocket Ledger Play Store Apps Page + Lumen Photos + Tunely Music + Streamly Videos) without touching settings, media or the database."""
import shutil
import sqlite3
import os
import sys
from datetime import datetime
from pathlib import Path

FILES = (
    'templates/settings.html', 'templates/upload.html', 'templates/music.html',
    'templates/videos.html', 'templates/shorts.html', 'templates/photos.html', 'templates/apps.html', 'templates/messages.html', 'templates/server_status.html', 'VERSION', 'core/migrations/0007_message.py', 'core/migrations/0008_follow.py', 'core/migrations/0009_real_engagement.py',
    'core/video_prepare.py', 'core/management/commands/repair_video_playback.py',
    'core/management/commands/mediaworker.py', 'core/migrations/0004_media_playback.py',
    'core/migrations/0005_apitoken.py', 'core/migrations/0006_media_kinds_app_file.py',
    'core/management/commands/refresh_video_thumbnails.py',
    'core/models.py', 'core/services.py', 'core/api.py', 'core/migrations/0003_mediashare.py',
    'templates/private_shared.html', 'tests/short_progress.test.cjs', 'tests/upload_queue.test.cjs',
    'core/views.py', 'core/tests.py',
    'config/urls.py', 'templates/base.html', 'templates/browse.html', 'templates/detail.html',
    'static/app.js', 'static/app.css', 'tests/forms.test.cjs', 'tests/shorts.test.cjs',
    'docs/VALIDATION.md', 'UPDATE.md'
)

def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python apply_update.py /path/to/existing/folder/containing/manage.py')
    source = Path(__file__).resolve().parent
    target = Path(sys.argv[1]).expanduser().resolve()
    if source == target:
        raise SystemExit('Run this script from the separately extracted update, with your OLD project as the target.')
    if not (target / 'manage.py').is_file() or not (target / 'core/models.py').is_file():
        raise SystemExit('Target must be your existing media_server folder containing manage.py and core/models.py.')
    for name in FILES:
        if not (source / name).is_file():
            raise SystemExit('Update package is incomplete: ' + name)
    backup = target / 'update-backups' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    for name in FILES:
        old = target / name
        if old.is_file():
            saved = backup / name
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old, saved)
    from dotenv import dotenv_values
    config = dotenv_values(target / '.env')
    database = Path(os.environ.get('DATABASE_PATH') or config.get('DATABASE_PATH') or target / 'db.sqlite3')
    if not database.is_absolute():
        database = target / database
    if database.is_file():
        backup.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(database) as src, sqlite3.connect(backup / 'database.sqlite3') as dst:
            src.backup(dst)
        print('Database backup saved at:', backup / 'database.sqlite3')
    for name in FILES:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, dest)
    print('Update applied. Previous source files are backed up at:', backup)
    print('Database, uploaded media, .env and virtual environment were not changed.')
    print('IMPORTANT: Before restarting, run python manage.py migrate from your existing project virtual environment.')
    print('Then restart Django and the worker and hard-refresh your browser.')

if __name__ == '__main__':
    main()
