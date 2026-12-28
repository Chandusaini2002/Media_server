#!/usr/bin/env bash
set -euo pipefail

# PU Media Professional Raspberry Pi Installer
# - Detects existing installations and safely upgrades them without deleting data.
# - Preserves database, uploaded media, external storage, .env, .venv, and Wi-Fi hotspot.
# - Stops cleanly if setup is ambiguous rather than making destructive changes.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${1:-}"

echo "=================================================="
echo " PU Media Appliance Installer v$(cat "$SCRIPT_DIR/VERSION" 2>/dev/null || echo '3.4.0')"
echo "=================================================="

EXISTING=""
if [[ -n "$TARGET_DIR" && -f "$TARGET_DIR/manage.py" && -f "$TARGET_DIR/core/models.py" ]]; then
  EXISTING="$TARGET_DIR"
elif [[ -z "$TARGET_DIR" ]]; then
  FOUND=()
  for d in "/srv/mediaserver/app" "$HOME/media_server"; do
    if [[ -f "$d/manage.py" && -f "$d/core/models.py" && "$d" != "$SCRIPT_DIR" ]]; then
      FOUND+=("$d")
    fi
  done
  if [[ "${#FOUND[@]}" -eq 1 ]]; then
    EXISTING="${FOUND[0]}"
  elif [[ "${#FOUND[@]}" -gt 1 ]]; then
    echo "STOP: Found multiple PU Media installations: ${FOUND[*]}" >&2
    echo "Run explicitly with the path you want to update:" >&2
    echo "  ./install.sh /srv/mediaserver/app   (or ./install.sh $HOME/media_server)" >&2
    exit 1
  fi
fi

if [[ -n "$EXISTING" ]]; then
  echo "Detected existing PU Media installation at: $EXISTING"
  echo "Preserving database, uploaded media, .env, .venv, external storage, and Wi-Fi hotspot."
  exec "$SCRIPT_DIR/update.sh" "$EXISTING"
fi

if [[ -z "$TARGET_DIR" ]]; then
  echo "STOP: No existing PU Media installation was detected automatically." >&2
  echo "To avoid making assumptions about your Raspberry Pi storage or paths:" >&2
  echo "  - To update an existing install: ./install.sh /path/to/existing/media_server" >&2
  echo "  - For a brand-new install:       ./install.sh /srv/mediaserver/app" >&2
  exit 1
fi

if [[ -e "$TARGET_DIR" && ! -d "$TARGET_DIR" ]]; then
  echo "ERROR: $TARGET_DIR exists and is not a directory." >&2
  exit 1
fi

echo "Preparing new installation at: $TARGET_DIR"
mkdir -p "$TARGET_DIR"
if command -v rsync >/dev/null 2>&1; then
  rsync -a --exclude='.venv' --exclude='.env' --exclude='storage' --exclude='*.sqlite3*' --exclude='update-backups' "$SCRIPT_DIR/" "$TARGET_DIR/"
else
  cp -a "$SCRIPT_DIR/." "$TARGET_DIR/"
fi

cd "$TARGET_DIR"
if [[ ! -x "$TARGET_DIR/.venv/bin/python" ]]; then
  python3 -m venv "$TARGET_DIR/.venv"
  if [[ -d "$SCRIPT_DIR/wheels" ]]; then
    "$TARGET_DIR/.venv/bin/pip" install --no-index --find-links="$SCRIPT_DIR/wheels" -r "$TARGET_DIR/requirements.txt"
  else
    echo "Installing Python dependencies (requires internet or local wheels/ folder)..."
    "$TARGET_DIR/.venv/bin/pip" install -r "$TARGET_DIR/requirements.txt"
  fi
fi

if [[ ! -f "$TARGET_DIR/.env" ]]; then
  PI_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
  cat <<ENVEOF > "$TARGET_DIR/.env"
DEBUG=0
SECRET_KEY=$("$TARGET_DIR/.venv/bin/python" -c "import secrets; print(secrets.token_urlsafe(64))")
ALLOWED_HOSTS=localhost,127.0.0.1,mediaserver.local,${PI_IP:-192.168.4.1}
STORAGE_ROOT=$TARGET_DIR/storage
REQUIRE_MOUNT=0
USE_X_ACCEL=0
HTTPS=0
ENVEOF
  chmod 600 "$TARGET_DIR/.env"
  echo "Created $TARGET_DIR/.env — edit STORAGE_ROOT and REQUIRE_MOUNT=1 if using an external ext4 drive."
fi

"$TARGET_DIR/.venv/bin/python" manage.py check
"$TARGET_DIR/.venv/bin/python" manage.py migrate --noinput
"$TARGET_DIR/.venv/bin/python" manage.py collectstatic --noinput

echo ""
echo "Fresh install staged at $TARGET_DIR."
echo "Next steps (never automated so external drives and hotspot are never touched blindly):"
echo "  1. Verify STORAGE_ROOT in $TARGET_DIR/.env (mount external ext4 drive first if used)."
echo "  2. Run: $TARGET_DIR/.venv/bin/python $TARGET_DIR/manage.py initstorage"
echo "  3. Run: $TARGET_DIR/.venv/bin/python $TARGET_DIR/manage.py createsuperuser"
echo "  4. Review deploy/mediaserver.service, deploy/mediaworker.service, and deploy/nginx.conf."
