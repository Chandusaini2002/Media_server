# v3.3 — Global Icon Telemetry Bar, Music Cover Art Upload & Professional Settings / Messages / Library Polish

- **Global Live Icon Telemetry Pill Bar (`base.html`, `videos.html`, `music.html`, `photos.html`, `apps.html`)**:
  - Compact icon-only live status pill right beside the search box on every page: `🌡 Temp` · `⚡ CPU%` · `🧠 RAM%` · `💾 Disk%` · `📡 RX/TX` · `⏱ Uptime` (auto-refreshes every 2 seconds from `/api/system/stats/`).
- **Music Cover Art / Thumbnail Upload (`core/views.py`, `config/urls.py`, `templates/detail.html`, `templates/music.html`)**:
  - Added `POST /media/<uuid:pk>/thumbnail/upload/` so you can upload a JPG/PNG/WebP cover thumbnail from **My Library → ⋮ → ✎ Edit & Manage**.
  - Uploaded music cover art automatically displays in My Library, Home, and inside the existing Music page covers (**without redesigning the Music page**).
- **Full Professional Design for Settings, Messages, Edit Studio, and My Library**:
  - Upgraded `/settings/` with a profile summary banner, left-side live telemetry panel, and polished cards.
  - Upgraded `/messages/` with a modern two-pane chat workspace, contact filter, online indicator, and gradient message bubbles.
  - Polished My Library cards, storage bar, and Edit Studio layout.
