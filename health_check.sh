#!/usr/bin/env bash
set -euo pipefail

# PU Media Read-Only Health Check
TARGET_DIR="${1:-}"
if [[ -z "$TARGET_DIR" ]]; then
  for d in "/srv/mediaserver/app" "$HOME/media_server"; do
    if [[ -f "$d/manage.py" ]]; then TARGET_DIR="$d"; break; fi
  done
fi

echo "========================================="
echo " PU Media Appliance Health Check"
echo "========================================="

if [[ -n "$TARGET_DIR" && -x "$TARGET_DIR/.venv/bin/python" ]]; then
  echo "[1] Django System Check ($TARGET_DIR):"
  (cd "$TARGET_DIR" && "$TARGET_DIR/.venv/bin/python" manage.py check)
  echo "[2] Storage Verification:"
  (cd "$TARGET_DIR" && "$TARGET_DIR/.venv/bin/python" manage.py checkstorage)
else
  echo "[1-2] Skipping Django checks (target .venv not found)"
fi

echo "[3] Systemd Services (read-only):"
for svc in mediaserver mediaworker pu-mediaserver pu-mediaworker nginx hostapd dnsmasq NetworkManager; do
  st="$(systemctl is-active "$svc" 2>/dev/null || true)"
  if [[ -n "$st" && "$st" != "inactive" && "$st" != "unknown" ]]; then
    echo "  - $svc: $st"
  fi
done

echo "[4] HTTP Local Check:"
for url in "http://127.0.0.1:80/" "http://127.0.0.1:8001/" "http://127.0.0.1:8000/"; do
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "$url" 2>/dev/null || echo '000')"
  if [[ "$code" != "000" ]]; then
    echo "  - $url -> HTTP $code"
  fi
done

echo "[5] Disk & Memory Summary:"
df -h "$TARGET_DIR" 2>/dev/null || df -h /
free -h
