#!/usr/bin/env bash
set -euo pipefail

# PU Media Safe Rollback Script
# Restores source files and SQLite database snapshot from update-backups/<timestamp>/
# Never touches uploaded media files, external storage, .env, .venv, or Wi-Fi hotspot.

TARGET_DIR="${1:-}"
BACKUP_NAME="${2:-}"

if [[ -z "$TARGET_DIR" ]]; then
  for d in "/srv/mediaserver/app" "$HOME/media_server"; do
    if [[ -d "$d/update-backups" ]]; then
      TARGET_DIR="$d"
      break
    fi
  done
fi

if [[ -z "$TARGET_DIR" || ! -d "$TARGET_DIR/update-backups" ]]; then
  echo "ERROR: Could not find update-backups/ directory." >&2
  echo "Usage: ./rollback_update.sh /path/to/media_server [backup-timestamp]" >&2
  exit 1
fi

if [[ -z "$BACKUP_NAME" ]]; then
  BACKUP_DIR="$(ls -1dt "$TARGET_DIR/update-backups"/* 2>/dev/null | head -n 1 || true)"
else
  BACKUP_DIR="$TARGET_DIR/update-backups/$BACKUP_NAME"
fi

if [[ -z "$BACKUP_DIR" || ! -d "$BACKUP_DIR" ]]; then
  echo "ERROR: Backup directory not found: ${BACKUP_DIR:-none}" >&2
  echo "Available backups:"
  ls -1 "$TARGET_DIR/update-backups" 2>/dev/null || true
  exit 1
fi

echo "========================================="
echo " PU Media Rollback"
echo " Target: $TARGET_DIR"
echo " Backup: $BACKUP_DIR"
echo "========================================="

WEB_SVC=""
WORKER_SVC=""
for s in mediaserver pu-mediaserver; do
  if systemctl list-unit-files "${s}.service" --no-legend 2>/dev/null | grep -q "^${s}.service"; then
    WEB_SVC="$s"; break
  fi
done
for s in mediaworker pu-mediaworker; do
  if systemctl list-unit-files "${s}.service" --no-legend 2>/dev/null | grep -q "^${s}.service"; then
    WORKER_SVC="$s"; break
  fi
done

if [[ -n "$WORKER_SVC" ]]; then sudo systemctl stop "$WORKER_SVC" || true; fi
if [[ -n "$WEB_SVC" ]]; then sudo systemctl stop "$WEB_SVC" || true; fi

if command -v rsync >/dev/null 2>&1; then
  rsync -a --exclude='database.sqlite3' "$BACKUP_DIR/" "$TARGET_DIR/"
else
  python3 -c "import shutil, pathlib, sys; src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]); [shutil.copy2(p, dst / p.relative_to(src)) for p in src.rglob('*') if p.is_file() and p.name != 'database.sqlite3' and (dst / p.relative_to(src)).parent.mkdir(parents=True, exist_ok=True) is None]" "$BACKUP_DIR" "$TARGET_DIR"
fi

if [[ -f "$BACKUP_DIR/database.sqlite3" ]]; then
  DB_PATH="$TARGET_DIR/db.sqlite3"
  if [[ -f "$DB_PATH" ]]; then
    cp -p "$DB_PATH" "${DB_PATH}.pre-rollback-$(date +%Y%m%d-%H%M%S)"
  fi
  cp -p "$BACKUP_DIR/database.sqlite3" "$DB_PATH"
  echo "Restored SQLite database from $BACKUP_DIR/database.sqlite3"
fi

if [[ -x "$TARGET_DIR/.venv/bin/python" ]]; then
  (cd "$TARGET_DIR" && "$TARGET_DIR/.venv/bin/python" manage.py check)
fi

if [[ -n "$WEB_SVC" ]]; then sudo systemctl start "$WEB_SVC"; fi
if [[ -n "$WORKER_SVC" ]]; then sudo systemctl start "$WORKER_SVC"; fi

echo "Rollback complete! Uploaded media and Wi-Fi hotspot were not modified."
