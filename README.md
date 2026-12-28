# Media Server — Raspberry Pi edition

A Django media server with public video, Shorts, and music playback, plus a private library for every account. Includes a responsive charcoal-and-blue interface, 100-file upload selection, two concurrent uploads per user, rename/move controls, publishing, Trash, playlists, favorites, and playback history.

**Start here:** extract this ZIP, open a terminal in `media_server`, and follow Quick start below. The ZIP is source code; it does not contain a preinstalled Python environment or personal media.

## What works

- Visitors immediately see public media. No login is required to watch/listen.
- Signup/login/logout, case-insensitive unique usernames, password change, public profile avatars and bios.
- Every upload starts private. Publish individual ready videos, Shorts, or music; unpublish at any time.
- Private folders and media ownership checks, including direct streaming/thumbnail/download URLs.
- Select up to **100 files per queue**. Two uploads per user, four server-wide by default. Files upload in 4 MiB chunks with progress and bounded chunk retries.
- Cancel uploads and retry failed uploads without stopping the rest of the queue.
- Background metadata/thumbnails, three processing attempts, manual processing retry.
- File rename preserves the extension and internal storage location; public title is independently editable.
- Create, rename, move, and delete empty folders. Move files between owned folders.
- Trash, restore privately, permanent delete, and configurable automatic expiry.
- Video seeking/speed/fullscreen; photo gallery/fullscreen; persistent music queue/shuffle/repeat/expanded view.
- Public Shorts with scroll snapping, one playing video, lazy sources, and bounded 12-item pages.
- Private playlists, favorites, account playback history.
- Admin user activation, quotas, registration settings, public-content unpublishing.
- Existing-file import command and consistent database backup command.

## Quick start: Raspberry Pi OS 64-bit

Use Python 3.10 or newer (the included validation used Python 3.12). Raspberry Pi OS packages supply FFmpeg and the Python virtual-environment tooling.

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip ffmpeg
cd media_server
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py initstorage
python manage.py createsuperuser
python manage.py runserver 0.0.0.0:8000
```

Before accessing from your phone, edit `.env` and add the Pi's IP to `ALLOWED_HOSTS`, e.g.:

```ini
ALLOWED_HOSTS=localhost,127.0.0.1,192.168.1.50
```

Restart the server after changing settings. Open `http://YOUR_PI_IP:8000` from a device on the same network. This development server is for initial testing. Use the production instructions for daily operation.

**Open a second terminal** in the same project directory:

```bash
source .venv/bin/activate
python manage.py mediaworker
```

Keep both terminals running. Without the worker, uploaded files remain queued.

The initial Home page is intentionally empty: it shows real published content, not sample media. Log in → Upload → choose the correct media type → select files → Start uploads. When processing says Ready, open My Library, use the three-dot menu, and choose Publish publicly. Open a private browser window to verify guest playback.

## Test on your Mac first

With Python 3.10+ installed, use the same virtual-environment and Django commands above. Install FFmpeg with `brew install ffmpeg` if you use Homebrew. The worker uses Unix file locking and supports macOS and Raspberry Pi OS; Windows is not a supported worker target in this release.

## Folder and file controls

- **Rename a file:** My Library → three-dot menu → edit filename → Rename. Keep its existing extension.
- **Edit the displayed media title:** open the item → Manage your media → Save details.
- **Create folder:** My Library → New folder. Create inside an opened folder to nest it.
- **Move:** three-dot menu → choose destination → Move. Root means the top of My Library.
- **Delete:** Move to Trash. Trash is still counted against your quota. Restore returns the item as private.
- **Publish:** only ready videos, Shorts, and music. Photos stay in the private library.
- Folder privacy never changes when a contained item is published.

## Upload behavior

The entire collection is not loaded into RAM. Only a 4 MiB chunk per active request is read into application memory. Disk reservations are created before upload; database transactions serialize quota and slot checks. The 10 GiB per-file default is configurable. The browser queues up to 100 selected files, rather than issuing 100 simultaneous uploads.

Keep the tab open until transfer completes. Navigation inside the application is blocked while the queue is waiting or uploading. Processing continues on the Pi after you leave. Incomplete uploads expire after two hours of inactivity. Browser restarts do **not** resume the queue in this release; reselect files and retry. Cancelling frees a slot when the current chunk finishes.

File extension checks happen before transfer, and actual content inspection happens in the worker before the item can become playable or public. Invalid content is marked Failed; it remains private and removable. Up to 1 MiB per pending item is reserved for its thumbnail, replaced with actual derived size after success. Avatar bytes also count toward quota.

## Media compatibility

- Video/Short extensions: MP4, WebM, MOV, MKV, M4V.
- Music: MP3, M4A, OGG, WAV, FLAC, AAC.
- Photos: JPEG, PNG, WebP, GIF (static gallery thumbnail; original may animate).

An accepted container is **not** a promise that every browser can play the codec inside. H.264/AAC MP4 and common MP3 files are practical starting formats; verify your target devices. Unsupported playback shows an error and offers download. No real-time transcoding or hardware acceleration is assumed. Convert unsupported files offline and upload the compatible copy.

## How files load

1. The database supplies a page of authorized media records.
2. The browser lazy-loads thumbnails, not full videos.
3. On Play, Django checks visibility, ownership, readiness, and account status.
4. In production, Django uses `X-Accel-Redirect` to an **internal** Nginx location.
5. Nginx streams the file and handles byte ranges for seeking.

The local development path includes a bounded streaming/range implementation. Neither path exposes storage as a public static directory.

Unpublishing blocks subsequent public requests; it cannot remove copies already downloaded or buffered. Administrators can moderate public items but cannot browse private media through the Django admin. Root access to the underlying Pi can read ordinary storage files.

## Production installation

Read [docs/RASPBERRY_PI.md](docs/RASPBERRY_PI.md) for external-drive mounting, Nginx, Gunicorn, systemd, HTTP/HTTPS, and backups. Do not expose the development server directly to the internet.

## Admin

Visit `/admin/` with the superuser created during setup.

- Users: activation, password reset through Django's admin password form, storage quota in bytes.
- Site settings: registration availability and Trash retention days.
- Media: public items only; uncheck Public to remove an item from public access.
- Private files, upload data, and user playlists are not registered for admin browsing.

Account deletion through the admin is disabled; suspend accounts instead so files are not orphaned by a database-only deletion.

## Existing media import

Import copies files into managed storage without changing the source. Run it as the service user in production. Start the worker afterward.

```bash
python manage.py importmedia /path/to/videos --username chandu --kind video --recursive
python manage.py importmedia /path/to/music --username chandu --kind music
```

Imported files start private and count against quota. Re-running import copies files again; duplicate detection and periodic folder rescanning are not implemented. Do not import the managed storage directory into itself. Select the correct kind; unsupported content fails validation.

## Project map

```text
config/                 Django settings, routes, WSGI
core/models.py          Accounts, media, folders, uploads, collections
core/views.py           Pages, permissions, uploads, streaming, actions
core/services.py        Storage checks, quotas, media inspection
core/management/        Worker, import, storage checks, database backup
core/migrations/        Reproducible database schema
core/tests.py           Backend integration and permission tests
templates/              Server-rendered application pages
static/                 Locally bundled CSS and JavaScript
tests/                  JavaScript upload scheduler tests
deploy/                 Nginx, Gunicorn, and systemd configuration
docs/                   Setup, verification, architecture notes
```

This release intentionally keeps related features in one Django `core` app to make installation and tracing ownership rules easier. It remains one modular application, not microservices.

## Run verification

```bash
python manage.py check
python manage.py test core
node tests/upload_queue.test.cjs
```

Node is only needed for the optional JavaScript test, not to run the media server. See [docs/VALIDATION.md](docs/VALIDATION.md) for actual execution results and checks still needed on your Pi.

## Current boundaries

- Raspberry Pi hardware throughput and browser visual interaction were not measured in the build environment.
- Shorts load 12 items per page with Previous/Next navigation; the feed does not auto-fetch endless pages.
- Music continues during in-app navigation. A full page reload clears the active player queue; saved playlists remain in the database.
- Avatars are resized public JPEGs; personal library photos stay private.
- Photos are private-only in this version. Individual recipient sharing and unlisted links are not included.
- No comments, subscriptions, recommendations algorithm, email delivery, real-time transcoding, or resumable uploads across browser restarts.
- Software is intended for a small trusted community; stronger abuse controls and isolated media processing are needed before operating an unrestricted public upload service.

The code implements a self-hosted media application, not YouTube's infrastructure scale.
