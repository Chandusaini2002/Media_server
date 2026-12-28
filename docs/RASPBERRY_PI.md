# Raspberry Pi production setup

## 1. Prepare the host

Use 64-bit Raspberry Pi OS, Python 3.10+, and an external drive. Back up valuable media first. The steps below do **not** format any drive.

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip nginx ffmpeg rsync
sudo useradd --system --create-home --home-dir /srv/mediaserver --shell /usr/sbin/nologin mediaserver
sudo usermod -a -G www-data mediaserver
sudo mkdir -p /srv/mediaserver/app /srv/mediaserver/storage
```

Copy the extracted project contents into `/srv/mediaserver/app`. Replace the source path with the actual extracted folder:

```bash
sudo rsync -a --exclude=.venv --exclude=.env --exclude=storage --exclude='*.sqlite3*' /path/to/media_server/ /srv/mediaserver/app/
sudo chown -R mediaserver:www-data /srv/mediaserver/app
```

## 2. Mount the external drive

This implementation uses hard links for safe upload finalization. Use an **ext4** filesystem on the Pi. exFAT/FAT volumes are not supported as managed upload storage. Existing files on those volumes can be imported into a separate ext4 managed volume.

Inspect disks without modifying them:

```bash
lsblk -f
```

Identify your existing ext4 partition's UUID. Add an entry to `/etc/fstab`, substituting that actual UUID:

```fstab
UUID=YOUR-EXISTING-EXT4-UUID /srv/mediaserver/storage ext4 defaults,nofail 0 2
```

Then:

```bash
sudo mount /srv/mediaserver/storage
mountpoint /srv/mediaserver/storage
sudo chown mediaserver:www-data /srv/mediaserver/storage
sudo chmod 2750 /srv/mediaserver/storage
```

Do not run `initstorage` until `mountpoint` confirms the intended drive. `REQUIRE_MOUNT=1` and the volume marker prevent automatic fallback to the SD card when the drive is missing.

## 3. Python environment and configuration

```bash
sudo -u mediaserver python3 -m venv /srv/mediaserver/app/.venv
sudo -u mediaserver /srv/mediaserver/app/.venv/bin/pip install -r /srv/mediaserver/app/requirements.txt
sudo -u mediaserver cp /srv/mediaserver/app/.env.example /srv/mediaserver/app/.env
sudo chmod 600 /srv/mediaserver/app/.env
```

Edit `.env`:

```ini
DEBUG=0
SECRET_KEY=GENERATE_A_UNIQUE_RANDOM_VALUE_AT_LEAST_50_CHARACTERS
ALLOWED_HOSTS=mediaserver.local,192.168.1.50
STORAGE_ROOT=/srv/mediaserver/storage
REQUIRE_MOUNT=1
USE_X_ACCEL=1
HTTPS=0
CSRF_TRUSTED_ORIGINS=
```

Replace the IP/hostname with your own. Generate and write a secret without displaying it:

```bash
sudo -u mediaserver /srv/mediaserver/app/.venv/bin/python - <<'PY'
from pathlib import Path
import secrets
p=Path('/srv/mediaserver/app/.env')
lines=p.read_text().splitlines()
lines=[('SECRET_KEY='+secrets.token_urlsafe(64)) if line.startswith('SECRET_KEY=') else line for line in lines]
p.write_text('\n'.join(lines)+'\n')
PY
```

Initialize:

```bash
cd /srv/mediaserver/app
sudo -u mediaserver .venv/bin/python manage.py migrate
sudo -u mediaserver .venv/bin/python manage.py initstorage
sudo -u mediaserver .venv/bin/python manage.py createsuperuser
sudo -u mediaserver .venv/bin/python manage.py collectstatic --noinput
sudo -u mediaserver .venv/bin/python manage.py checkstorage
```

## 4. Nginx and systemd

Edit `deploy/nginx.conf` so `server_name` contains your Pi hostname and/or IP. Do not add another location exposing `/srv/mediaserver/storage` publicly.

```bash
sudo cp deploy/nginx.conf /etc/nginx/sites-available/mediaserver
sudo ln -s /etc/nginx/sites-available/mediaserver /etc/nginx/sites-enabled/mediaserver
sudo nginx -t
sudo cp deploy/mediaserver.service deploy/mediaworker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now mediaserver mediaworker
sudo systemctl reload nginx
```

If Nginx still shows its default welcome page, use the configured hostname or adjust the default-site configuration deliberately. Do not delete unrelated site configurations.

Gunicorn listens only on loopback port 8001. Nginx handles external requests on port 80. Do not open port 8001 in the firewall. `USE_X_ACCEL=1` assumes this proxy topology and trusts `X-Real-IP` only from loopback for login throttling; Nginx overwrites this header.

Inspect status and logs:

```bash
sudo systemctl status mediaserver mediaworker nginx
sudo journalctl -u mediaserver -u mediaworker -n 80 --no-pager
```

Gunicorn logs go to journald; configure journald disk limits according to available storage. Nginx package logs are normally handled by the OS logrotate configuration; verify `/etc/logrotate.d/nginx` on your installation.

## 5. HTTPS and remote access

Local HTTP permits functional testing on a trusted network but does not encrypt passwords. For normal use with HTTPS, configure a certificate and TLS listener in Nginx, then set:

```ini
HTTPS=1
CSRF_TRUSTED_ORIGINS=https://your-media-hostname
```

Add the hostname to `ALLOWED_HOSTS`. Restart Django. Enable these settings only after TLS actually works; otherwise secure cookies and redirects prevent HTTP login.

Remote access is a separate network task. A private VPN is an option for accessing your own Pi remotely. Hosting for internet visitors requires a reachable hostname, valid TLS, network routing, backups, and deliberate registration/moderation policy. No tunnel, domain, certificate, or port forwarding is created by this ZIP.

Run `python manage.py check --deploy` with production settings and review its output. HTTP-only local settings will produce HTTPS/HSTS-related warnings. Decide HSTS only after the intended HTTPS hostname works reliably.

## 6. Backups and restoration

For a consistent full backup, stop services so media and database cannot change during copying:

```bash
sudo systemctl stop mediaserver mediaworker
cd /srv/mediaserver/app
sudo -u mediaserver .venv/bin/python manage.py backupdb /srv/mediaserver/backup-2026-09-07.sqlite3
```

Copy the snapshot, original media, derived assets, avatars, and `.env` to a separate backup device. Example with a backup directory you have already prepared:

```bash
sudo rsync -a /srv/mediaserver/storage/ /path/to/SEPARATE-BACKUP-DRIVE/media-storage/
sudo cp /srv/mediaserver/backup-2026-09-07.sqlite3 /path/to/SEPARATE-BACKUP-DRIVE/
sudo cp /srv/mediaserver/app/.env /path/to/SEPARATE-BACKUP-DRIVE/mediaserver.env
sudo systemctl start mediaserver mediaworker
```

Use a new snapshot filename each time. Protect the backed-up `.env` because it contains secrets. A second directory on the same failing drive is not a backup.

To restore: stop services, preserve the current state, restore the snapshot as `app/db.sqlite3`, restore the media tree to the correct mount, restore configuration, correct ownership to `mediaserver:www-data`, run migrations/checkstorage, then restart services. Keep database and media backups from the same snapshot window together. Derived thumbnails can be regenerated with processing, but avatars and originals should be backed up.

## 7. Updates

Back up first, stop both application services, replace source files while preserving `.env`, `db.sqlite3`, and storage, update dependencies, run migrations/tests/collectstatic, then restart. Do not blindly extract a new ZIP over live runtime data.

## Troubleshooting

| Symptom | Check |
|---|---|
| Uploads remain Queued | Start `mediaworker`; inspect its journal |
| Storage unavailable | Actual mount, marker file, permissions, free space |
| Invalid Host header | Add the exact hostname/IP to `ALLOWED_HOSTS` |
| 403 CSRF | Matching hostname, HTTPS configuration, trusted origins |
| Videos download but do not play | Browser codec support; inspect file with ffprobe |
| Nginx returns 404 for authorized media | Internal alias and STORAGE_ROOT must match |
| Upload waiting for a slot | Other uploads active; abandoned sessions expire after 2 hours |
| SQLite locked | Check that long-running custom jobs are not holding transactions; reduce activity |
| Private files visible from a raw path | Remove unintended public Nginx aliases immediately |

Performance depends on Pi RAM, drive speed, network, codecs, and bitrates. The default two Gunicorn workers and one processing worker are starting settings, not a measured capacity guarantee.
