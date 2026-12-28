#!/usr/bin/env bash
set -euo pipefail

# PU Media Safe Updater
# Preserves: database, uploaded media, external storage, .env, .venv, and Wi-Fi hotspot.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${1:-}"

detect_target() {
  if [[ -n "$TARGET_DIR" ]]; then
    echo "$TARGET_DIR"
    return
  fi
  local found=()
  for d in "/srv/mediaserver/app" "$HOME/media_server"; do
    if [[ -f "$d/manage.py" && -f "$d/core/models.py" && "$d" != "$SCRIPT_DIR" ]]; then
      found+=("$d")
    fi
  done
  if [[ "${#found[@]}" -eq 1 ]]; then
    echo "${found[0]}"
  elif [[ "${#found[@]}" -gt 1 ]]; then
    echo "ERROR: Multiple existing installations found: ${found[*]}" >&2
    echo "Specify the exact target path: ./update.sh /path/to/media_server" >&2
    exit 1
  else
    echo "ERROR: Could not automatically detect an existing PU Media installation." >&2
    echo "Specify the target path: ./update.sh /path/to/existing/media_server" >&2
    exit 1
  fi
}

TARGET_DIR="$(detect_target)"
TARGET_DIR="$(cd "$TARGET_DIR" && pwd)"

if [[ "$TARGET_DIR" == "$SCRIPT_DIR" ]]; then
  echo "ERROR: Run update.sh from the extracted ZIP folder, not from inside the live installation." >&2
  exit 1
fi

VENV_PY="$TARGET_DIR/.venv/bin/python"
if [[ ! -x "$VENV_PY" ]]; then
  echo "ERROR: Virtual environment not found at $VENV_PY." >&2
  echo "Cannot run safely offline without an existing .venv. Aborting without changes." >&2
  exit 1
fi

# Detect active systemd services without touching hotspot services
WEB_SVC=""
WORKER_SVC=""
for s in mediaserver pu-mediaserver; do
  if systemctl list-unit-files "${s}.service" --no-legend 2>/dev/null | grep -q "^${s}.service"; then
    WEB_SVC="$s"
    break
  fi
done
for s in mediaworker pu-mediaworker; do
  if systemctl list-unit-files "${s}.service" --no-legend 2>/dev/null | grep -q "^${s}.service"; then
    WORKER_SVC="$s"
    break
  fi
done

echo "========================================="
echo " PU Media Safe Update (v$(cat "$SCRIPT_DIR/VERSION" 2>/dev/null || echo '3.4.0'))"
echo " Target:  $TARGET_DIR"
echo " Web Svc: ${WEB_SVC:-none detected}"
echo " Worker:  ${WORKER_SVC:-none detected}"
echo " Hotspot: UNTOUCHED (preserved)"
echo "========================================="

APP_OWNER="$(stat -c '%U' "$TARGET_DIR/manage.py" 2>/dev/null || id -un)"
run_as_owner() {
  if [[ "$(id -un)" == "$APP_OWNER" ]]; then
    "$@"
  else
    sudo -u "$APP_OWNER" "$@"
  fi
}

# 1. Stop only media services (never touch hostapd/dnsmasq/NetworkManager/nginx)
if [[ -n "$WORKER_SVC" ]]; then sudo systemctl stop "$WORKER_SVC" || true; fi
if [[ -n "$WEB_SVC" ]]; then sudo systemctl stop "$WEB_SVC" || true; fi

# 2. Apply update (creates automatic code + SQLite online backup in update-backups/)
run_as_owner "$VENV_PY" "$SCRIPT_DIR/apply_update.py" "$TARGET_DIR"

# Copy operational helper scripts into target directory
for helper in rollback_update.sh backup.sh health_check.sh; do
  if [[ -f "$SCRIPT_DIR/$helper" ]]; then
    run_as_owner cp "$SCRIPT_DIR/$helper" "$TARGET_DIR/$helper"
    run_as_owner chmod +x "$TARGET_DIR/$helper"
  fi
done

# 3. Validate Django, run migrations, collectstatic, checkstorage
cd "$TARGET_DIR"
echo "Running Django system checks..."
if ! run_as_owner "$VENV_PY" manage.py check; then
  echo "ERROR: Django check failed! Roll back with:" >&2
  echo "  $TARGET_DIR/rollback_update.sh $TARGET_DIR" >&2
  exit 1
fi

echo "Applying database migrations (preserves all existing data)..."
run_as_owner "$VENV_PY" manage.py migrate --noinput

echo "Collecting static assets..."
run_as_owner "$VENV_PY" manage.py collectstatic --noinput

echo "Verifying storage volume (will never format or overwrite media)..."
run_as_owner "$VENV_PY" manage.py checkstorage

# 4. Validate Nginx if installed (never modifies existing working Nginx config automatically)
if command -v nginx >/dev/null 2>&1 && systemctl is-active --quiet nginx 2>/dev/null; then
  sudo nginx -t
fi

# 5. Restart detected media services
if [[ -n "$WEB_SVC" ]]; then sudo systemctl start "$WEB_SVC"; fi
if [[ -n "$WORKER_SVC" ]]; then sudo systemctl start "$WORKER_SVC"; fi

echo ""
echo "Update completed successfully!"
echo "Run ./health_check.sh $TARGET_DIR to verify services."
echo "If anything looks wrong, roll back with: ./rollback_update.sh $TARGET_DIR"
