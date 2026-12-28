#!/usr/bin/env bash
set -euo pipefail

# PU Media Backup Utility
# Usage: ./backup.sh /path/to/media_server /path/to/backup-destination [--include-media]

TARGET_DIR="${1:-}"
BACKUP_DEST="${2:-}"
INCLUDE_MEDIA="${3:-}"

if [[ -z "$TARGET_DIR" || -z "$BACKUP_DEST" ]]; then
  echo "Usage: ./backup.sh /path/to/media_server /path/to/backup-destination [--include-media]" >&2
  exit 1
fi

VENV_PY="$TARGET_DIR/.venv/bin/python"
if [[ ! -x "$VENV_PY" ]]; then
  echo "ERROR: Virtual environment not found at $VENV_PY" >&2
  exit 1
fi

STAMP="$(date +%Y%m%d-%H%M%S)"
OUT_DIR="$BACKUP_DEST/pu-media-backup-$STAMP"
mkdir -p "$OUT_DIR"

echo "Creating consistent SQLite online backup..."
(cd "$TARGET_DIR" && "$VENV_PY" manage.py backupdb "$OUT_DIR/db-$STAMP.sqlite3")

if [[ -f "$TARGET_DIR/.env" ]]; then
  cp -p "$TARGET_DIR/.env" "$OUT_DIR/env.backup"
  chmod 600 "$OUT_DIR/env.backup"
  echo "Saved .env backup (chmod 600)."
fi

if [[ "$INCLUDE_MEDIA" == "--include-media" ]]; then
  STORAGE_PATH="$(cd "$TARGET_DIR" && "$VENV_PY" manage.py checkstorage)"
  echo "Syncing media storage from $STORAGE_PATH..."
  if command -v rsync >/dev/null 2>&1; then rsync -a "$STORAGE_PATH/" "$OUT_DIR/storage/"; else cp -a "$STORAGE_PATH/." "$OUT_DIR/storage/"; fi
fi

echo "Backup completed at: $OUT_DIR"
