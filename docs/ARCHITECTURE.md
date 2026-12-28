# Architecture and data flow

## Public and personal areas

The same website supports anonymous viewing and logged-in management. `allowed(user)` is the shared permission query for original streams, thumbnails, detail pages, and collection operations. It returns ready, non-deleted public media of active accounts, plus a signed-in active owner's non-deleted media. Playback additionally requires Ready.

Owner mutations use a separate `owner=request.user` lookup. Staff/superuser status never substitutes for ownership in these views. Private photos cannot be published through the media action endpoint. Avatars have their own explicit public upload and sanitized JPEG route.

## Request flow

Browser → Nginx → Gunicorn/Django → authorization/database.

Authorized original/thumbnail delivery → internal Nginx location → mounted media volume → browser byte-range playback.

Django returns paginated records and thumbnail references for list pages. Storage is not scanned during browsing. SQLite stores metadata, not file bytes.

## Upload flow

1. Client holds a maximum of 100 File references, with two active jobs.
2. Start endpoint validates ownership, extension, size, physical space, quota, and active slots.
3. SQLite IMMEDIATE transactions serialize reservations. Original size plus thumbnail allowance is reserved.
4. Each 4 MiB request is authorized and checked against its expected offset. The file is written at that offset, allowing retry after a rollback. The committed offset is the source of truth.
5. Finish hard-links the completed temporary file to its permanent generated key, creates a private queued Media row, and removes the upload reservation atomically in the database. The temporary link is removed after commit.
6. A repeated successful finish request returns the existing owner's media record.
7. The single worker probes content, extracts metadata and a thumbnail, then updates only processing fields. It cannot overwrite a concurrent unpublish or Trash action.
8. Ready items can be published explicitly. Invalid content stays private and becomes Failed after three attempts.

UUID-based keys are independent of display filenames and usernames. File rename does not move bytes. Virtual folder parent IDs are checked for same ownership and cycles.

## Quotas and concurrency

Quota includes originals, Trash, actual ready thumbnails, pending-thumbnail reservations, active upload reservations, and avatars. Limits default to two active uploads per user, four globally, 100 GiB per user, and 10 GiB per file. These are configurable starting policies, not device capacity guarantees.

Heavy media probing occurs outside database transactions. Chunk writes hold a short transaction for one bounded block. The worker holds a Unix advisory lock so only one processing loop runs. Long custom database operations should be avoided on SQLite.

## Playback interface

Django templates render full pages. JavaScript intercepts ordinary same-origin page navigation and replaces the main content region, leaving one audio element alive. Authentication/profile submissions that can change session state use normal page navigation. Back/forward navigation reloads the correct content region.

Video or Shorts playback pauses music. Shorts use IntersectionObserver, load the visible file, remove distant video sources, and pause off-screen playback. Pages are bounded at 12 items; explicit next-page navigation keeps the feed finite. Playback progress is saved every 15 seconds and on pause for signed-in users.

## Background work and deletion

Queued media is processed in creation order. Each external process has a timeout; FFmpeg protocols are limited to local file/pipe access. Processing is not an operating-system sandbox. Only permit uploads from people you trust until you add isolated processing and stronger abuse controls for a larger public service.

The worker requeues stale Processing records, expires inactive upload sessions after two hours, expires Trash after the configured number of days, and cleans old login throttle records. The physical volume marker and optional actual-mount check run before file access.

Trash is a database timestamp; files remain stored and count toward quota. Restore makes the file private. Permanent removal deletes stored original/thumbnail files and their record. Disk operations and SQLite cannot form a single filesystem-wide transaction: unexpected disk failure may require manual reconciliation against backups. No automatic destructive orphan scan is performed.

## Administration and deployment

Nginx and systemd examples use `/srv/mediaserver/app` for code and `/srv/mediaserver/storage` for the ext4 media mount. SQLite stays outside the removable media tree. Nginx reads media through an internal route and group permissions; Gunicorn binds only to loopback.

Admin exposes users, singleton site settings, and public content moderation. It does not expose private files. User deletion is disabled to avoid orphaning physical storage. Use account suspension.

Database backup uses SQLite's backup API. For a consistent database-plus-media backup, stop both application and worker services during the snapshot and copy to another device.
