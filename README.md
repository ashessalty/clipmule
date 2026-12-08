# ClipMule

**Send a link. Pick a quality. Get the file.**

ClipMule is a public Telegram bot that resolves post links from **X/Twitter, TikTok, Instagram, Reddit, and Facebook** using custom HTTP scrapers, then lets the user pick a quality and sends the file through Telegram. Python + FastAPI + `python-telegram-bot`, designed for a VPS or home server with ffmpeg available.

Inspired by the feature set of SnapInsta (Instagram downloader): posts, Reels, Stories, profiles, carousels, photo/video quality choice, public-only/no-login use, no stored history, free usage, multilingual UI, and a share button. The Android/PWA app parts don't apply to a Telegram bot.

## How it works

1. User sends a post URL to the bot.
2. `app/resolvers/*` scrapes the platform's public page/JSON endpoint and returns a `ResolvedMedia` with available variants (label, dimensions, URL, size when known).
3. The bot stores the result in memory for 30 minutes and replies with inline quality buttons. Callback data only holds a short token (Telegram limits callback data to 64 bytes).
4. On a button press, `app/downloader.py` streams the media from a **strict host allowlist** to a temp file, enforces a size cap, then uploads it with `send_video` / `send_photo` / `send_animation` / `send_audio`.
5. Instagram links can return multiple items (carousel/sidecar, Story, profile) and multiple quality/size variants per item. Live streams are rejected with a clear message.

## Commands

| Command | What it does |
|---|---|
| `/start` | Intro and supported sites. |
| `/help` | Rate limit, file cap, and command list. |
| `/privacy` | Data policy: no accounts, no download history, 30-minute in-memory previews, files deleted after sending. |
| `/language` | Switch between English, Español, हिन्दी, Français, Deutsch, Português, Русский. New users default to their Telegram language. |

There is also a small HTTP API (`/api/resolve`, `/api/proxy`, `/api/health`, `/telegram/webhook`) useful for debugging or a future Telegram Mini App.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```

Create a bot with [@BotFather](https://t.me/BotFather), then set `BOT_TOKEN` in `.env`.

Run locally (polling works behind NAT, no public URL needed):

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

For webhook mode set `TELEGRAM_MODE=webhook`, `WEBHOOK_URL=https://your.domain/telegram/webhook`, and a random `WEBHOOK_SECRET`. Put Caddy/nginx in front with HTTPS.

Production example with systemd is straightforward: run the uvicorn command as a service, set `WorkingDirectory` to this folder, and keep `.env` out of git.

## Configuration

See `.env.example`. Important values:

| Variable | Default | Purpose |
|---|---|---|
| `BOT_TOKEN` | empty | BotFather token. No bot starts without it. |
| `TELEGRAM_MODE` | `polling` | `polling` or `webhook`. |
| `MAX_DOWNLOAD_MB` | `45` | Stay under Telegram's ~50 MB upload cap. |
| `RATE_LIMIT_PER_MINUTE` | `6` | Per-user sliding window (public bot safeguard). |
| `MAX_CONCURRENT_DOWNLOADS` | `4` | Reserved cap; add a semaphore if you scale up. |
| `TIKTOK_COOKIES`, `INSTAGRAM_COOKIES` | empty | Cookie header for posts hidden behind login. |
| `STEALTH_FALLBACK` | `false` | Use Scrapling's stealth browser for Instagram pages behind Cloudflare/login walls. |

## Stealth browser (d4vinci / Scrapling)

For pages protected by Cloudflare Turnstile, the optional `app/stealth.py` wrapper uses [Scrapling](https://github.com/D4Vinci/Scrapling)'s `StealthyFetcher(solve_cloudflare=True)`. Install it separately:

```bash
pip install "scrapling[fetchers]==0.5.3"
scrapling install           # downloads Chromium
```

Set `STEALTH_FALLBACK=true` to route Instagram fetches through it. It's off by default because launching a browser per request is far heavier than plain HTTP.

`tools/probe_snapinsta.py` uses the same browser to drive SnapInsta's page and record its API traffic:

```bash
python tools/probe_snapinsta.py "https://www.instagram.com/p/<shortcode>/"
```

Verified results from that probe: Cloudflare is solved, the page returns 200, and `POST /api/ajaxSearch` returns `{"status":"ok","p":"instagram","v":"v2","data":"<obfuscated JS>"}`. The rendered result contains signed links like `https://dl.snapcdn.app/get?token=<JWT>` whose JWT payload is `{"url": "<original Instagram CDN URL>"}`. Photo carousels render directly; the two-stage `download.ig-12-data.xyz/api/json/convert` + WebSocket path is used for media needing conversion. Those signed third-party links expire, so the bot does not use them as a permanent resolver.

## Limits and honest caveats

- **Custom scrapers are fragile.** X's syndication endpoint currently returns full MP4 variants; TikTok/Instagram/Reddit/Facebook can change their markup or block datacenter IPs at any time. Expect to patch `app/resolvers/*` when a site changes. If you'd rather trade fragility for reliability, `yt-dlp` is the usual alternative.
- **Public bot = abuse surface.** Rate limiting and a media-host allowlist are included, but add a reverse-proxy-level limit and monitoring before exposing it widely. Only public posts are supported.
- **Instagram modes**: `/p/`, `/reel/`, `/tv/`, carousels, `/stories/user/<id>/`, and profile URLs are recognized. Instagram serves media JSON only to logged-in sessions, so without `INSTAGRAM_COOKIES` you'll get a clear login-walled error. With cookies, the resolver extracts `video_versions`, `image_versions2` candidates (multiple sizes), sidecar carousels, and falls back to Open Graph tags. Live streams are rejected.
- **Private/age-restricted posts won't work** without cookies, and even then results vary.
- **Telegram file cap** is ~50 MB. Pick a lower quality if a file is rejected.
- Downloading other people's content may infringe copyright; use responsibly.
- Admin/authentication features from the site we studied were intentionally **not** copied.

## Tests

```bash
pip install pytest
python -m pytest tests -q
```

These are offline parser tests; no bot token or network needed.
