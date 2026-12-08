from __future__ import annotations

import asyncio
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .config import get_settings
from .errors import TOO_LARGE, UPSTREAM_ERROR, ResolverError
from .http import get_client
from .resolvers.base import is_host

# Only media from these hosts may be fetched. This stops a scraped page from
# turning the bot into an arbitrary URL fetcher.
ALLOWED_MEDIA_HOSTS = (
    "twimg.com",
    "tiktokcdn.com",
    "tiktokcdn-us.com",
    "tiktokcdn-eu.com",
    "tiktok.com",
    "fbcdn.net",
    "cdninstagram.com",
    "instagram.com",
    "redd.it",
    "redditmedia.com",
)


def is_allowed_media_url(url: str) -> bool:
    return urlparse(url).scheme == "https" and is_host(url, *ALLOWED_MEDIA_HOSTS)


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("_")[:64] or "media"


def make_filename(handle: str, post_id: str, label: str, index: int, kind: str) -> str:
    ext = "jpg" if kind == "image" else "m4a" if kind == "audio" else "mp4"
    name = f"{safe_name(handle)}_{safe_name(post_id)}_{safe_name(label)}"
    if index > 1:
        name += f"_{index}"
    return f"{name}.{ext}"


def temp_path(filename: str) -> Path:
    settings = get_settings()
    base = Path(settings.temp_dir or Path(tempfile.gettempdir()) / "tg-media-bot")
    base.mkdir(parents=True, exist_ok=True)
    return base / filename


async def download_to_file(url: str, dest: Path, max_bytes: int | None = None) -> Path:
    if not is_allowed_media_url(url):
        raise ResolverError(UPSTREAM_ERROR, "Blocked: media host isn't allowed.")

    limit = int((max_bytes or get_settings().max_download_mb) * 1024 * 1024)
    dest.parent.mkdir(parents=True, exist_ok=True)
    client: httpx.AsyncClient = get_client()
    last_exc: Exception | None = None

    # The host's proxy occasionally drops TLS mid-stream; retry transient errors.
    for attempt in range(3):
        dest.unlink(missing_ok=True)
        try:
            async with client.stream("GET", url) as response:
                if response.status_code >= 400:
                    raise ResolverError(UPSTREAM_ERROR, f"Media host returned {response.status_code}.")
                final = str(response.url)
                if not is_allowed_media_url(final):
                    raise ResolverError(UPSTREAM_ERROR, "Blocked: redirect left the allowed host list.")
                declared = response.headers.get("content-length")
                if declared and int(declared) > limit:
                    raise ResolverError(
                        TOO_LARGE,
                        f"File is too big for Telegram (limit {get_settings().max_download_mb:g} MB). Pick a lower quality.",
                    )

                total = 0
                with dest.open("wb") as handle:
                    async for chunk in response.aiter_bytes(64 * 1024):
                        total += len(chunk)
                        if total > limit:
                            raise ResolverError(
                                TOO_LARGE,
                                f"File is too big for Telegram (limit {get_settings().max_download_mb:g} MB). Pick a lower quality.",
                            )
                        handle.write(chunk)
                if total == 0:
                    raise ResolverError(UPSTREAM_ERROR, "Media host returned an empty file.")
                return dest
        except ResolverError:
            dest.unlink(missing_ok=True)
            raise
        except (httpx.RequestError, OSError) as exc:
            last_exc = exc
            dest.unlink(missing_ok=True)
            if attempt < 2:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise ResolverError(UPSTREAM_ERROR, "Couldn't download the media. Try another quality.") from exc

    raise ResolverError(UPSTREAM_ERROR, "Couldn't reach the media host. Try again.") from last_exc


async def mux_audio(video: Path, audio: Path, dest: Path) -> Path:
    """Combine separate video/audio streams (used by some TikTok/IG posts)."""
    process = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-y", "-loglevel", "error",
        "-i", str(video), "-i", str(audio),
        "-c:v", "copy", "-c:a", "aac", "-shortest",
        "-movflags", "+faststart", str(dest),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    if process.returncode != 0:
        raise ResolverError(UPSTREAM_ERROR, f"ffmpeg failed: {stderr.decode(errors='replace')[:200]}")
    return dest
