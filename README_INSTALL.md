# PU Media — Raspberry Pi Professional Appliance (v3.4.0)

This package updates or installs **PU Media** on your Raspberry Pi while preserving your existing:
- Wi-Fi hotspot configuration (`hostapd`, `dnsmasq`, `NetworkManager`, DHCP, routing)
- External storage drive and all uploaded media files
- SQLite database and user accounts
- `.env` settings and `.venv` virtual environment (works **100% offline**)

---

## Quick Update (Existing Raspberry Pi Setup)

1. Copy `PU-Media-Raspberry-Pi-Professional.zip` to your Raspberry Pi:
   ```bash
   scp ~/Downloads/PU-Media-Raspberry-Pi-Professional.zip <user>@<PI_IP>:~/
   ```
2. Extract into a separate temporary folder and run `install.sh` (detects your existing install and upgrades it safely):
   ```bash
   rm -rf ~/pu_release && unzip -q ~/PU-Media-Raspberry-Pi-Professional.zip -d ~/pu_release
   cd ~/pu_release/media_server
   chmod +x install.sh update.sh rollback_update.sh backup.sh health_check.sh
   ./install.sh
   ```
3. Verify health:
   ```bash
   ./health_check.sh
   ```

---

## Included Operational Scripts

| Script | Purpose |
|---|---|
| `install.sh` | Detects an existing install and delegates to `update.sh`, or stages a new install without touching hotspot/drives. |
| `update.sh` | Stops only media services, creates code + SQLite backups in `update-backups/`, applies updates, runs `check` / `migrate` / `collectstatic` / `checkstorage`, and restarts services. |
| `rollback_update.sh` | Restores source files and the SQLite snapshot from `update-backups/<timestamp>/` if an update fails. |
| `backup.sh` | Creates an online SQLite backup, protected `.env` copy, and optional `--include-media` rsync to an external backup drive. |
| `health_check.sh` | Read-only check of Django, storage mount safety, active services, local HTTP response, disk, and RAM. |

---

## Administrator Server Status Page

Log in with a **staff / superuser** account and open **`/server-status/`** (or click the topbar telemetry pill) to view:
- Raspberry Pi online/offline status, CPU %, CPU temperature (°C), RAM/Swap, Disk, Network RX/TX, and Uptime
- External drive mount verification (`REQUIRE_MOUNT` & marker file)
- Wi-Fi hotspot status & connected client count (read-only, no secrets exposed)
- Systemd status for Django/Gunicorn, Media Worker, Nginx, and `dnsmasq`

Ordinary (non-staff) users receive `403 Forbidden` on `/server-status/` and `/api/system/stats/`.
