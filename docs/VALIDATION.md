# Verification record

## Executed in the build environment

- Python 3.12 with Django 5.2.17. Exact installed package versions are recorded in `requirements-tested.txt`; `requirements.txt` provides compatible installation ranges.
- Django system checks and generated database migrations.
- Backend integration test suite: **32 tests**.
- JavaScript syntax check using Node. Submit-handler regression test covers named action collisions, correct POST URL and submitter, password confirmation/cancel, and owner search URL.
- Actual upload scheduler code with mocked network/UI: 100 files complete with at most two active uploads, and a failed file does not stop the queue.
- FFmpeg/ffprobe processing of generated short video/audio fixtures, plus Pillow image validation/thumbnail generation, through backend tests.

Backend tests cover anonymous public viewing, private direct-URL isolation, owner mutations, file/folder rename and move rules, case-insensitive usernames, suspension, quotas and slot reservations, chunk offsets, photo upload processing, invalid media, CSRF, login throttling, safe post-login redirects, byte-range seeking, authorized Nginx handoff headers, playlists, Trash/restore, avatar privacy, and worker/concurrent-privacy updates.

## Not executed here

- Physical Raspberry Pi installation, drive disconnection, or measured throughput.
- Real Nginx/systemd deployment and browser seeking through that deployment.
- Interactive browser visual/accessibility QA, mobile swipe/codec compatibility, or persistent music navigation in an actual browser.
- TLS certificates, LAN discovery, internet routing, real disk-full conditions, or load testing with multiple physical clients.

The automated tests do not replace these checks.

## Manual acceptance on your Pi

1. Install, migrate, initialize the intended mount, and start both services.
2. Create two ordinary accounts, Alice and Bob, plus an administrator.
3. As Alice, upload a video, a Short, a music track, and a photo. Confirm all start private.
4. Copy each private item/thumbnail/file URL into Bob's browser and a logged-out window. Confirm access is denied.
5. Publish the video, Short, and music. Confirm visitors can play all three without login and cannot upload.
6. Rename a file, edit its public title, and move it into a private folder. Verify its original playback URL still works with the same visibility.
7. Publish one file from a folder and verify adjacent files remain private.
8. Unpublish and verify a new guest playback request is denied.
9. Select 100 small files. Confirm only two upload at a time, cancel one, and retry a failed upload. Close the page only after transfers complete; confirm server processing continues.
10. Open a music playlist, start a track, navigate through Home/Library/Favorites, and verify one audio player continues. Test back/forward, shuffle, repeat, next, and queue selection.
11. Scroll Shorts on phone and desktop. Confirm only one video plays, off-screen audio stops, and Next loads a new page. Test sound, pause, and browser autoplay behavior.
12. Seek a long video through Nginx and inspect byte-range responses in browser developer tools.
13. Verify Trash counts toward quota and restore returns an item as private.
14. Suspend Alice. Confirm her public files disappear and her old session cannot upload.
15. Stop the services before unmounting the drive; restart and confirm startup refuses the missing mount without creating media on the SD card.
16. Test quota exhaustion, worker errors, and backup/restore with disposable test data.
17. Check phone/tablet/desktop layouts, keyboard focus, contrast, and reduced-motion behavior.

## Useful commands

```bash
python manage.py check
python manage.py test core
node --check static/app.js
node tests/upload_queue.test.cjs
python manage.py checkstorage
python manage.py mediaworker --once
```

## v1.1 regression checks

Added public/owner single-character suggestion isolation, inactive/deleted/queued exclusions, password-protected Trash and deletion, password throttling, seeded pagination, and public-only next-video selection. All 32 backend tests passed. The cloud browser could not open the local server (ERR_BLOCKED_BY_CLIENT); browser playback and visual QA remain unverified.


## v1.5 automatic video preparation
46 Django tests passed. Added real FFmpeg H.264 reserved-metadata repair and HEVC conversion, original-byte preservation, range playback, private access, quota rejection, and playback deletion checks. Updater and migrations checked against the previous ZIP. Pi/browser testing remains required.

The v1.5 entry is historical. Current processing inspects video metadata and generates thumbnails while preserving the original for direct playback; it does not transcode to H.264 or create a playback derivative. See the README for current codec guidance.
