from __future__ import annotations

import json
import re

from ..config import get_settings
from ..errors import NO_MEDIA, NOT_FOUND, PRIVATE, UPSTREAM_ERROR, ResolverError
from ..http import cookie_header, fetch_text, get_client
from ..models import MediaItem, ResolvedMedia, Variant
from .base import BaseResolver, clean_url, host_of, label_for

DATA_RE = re.compile(
    r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">(.*?)</script>',
    re.S,
)
VIDEO_RE = re.compile(r"(?:tiktok\.com)/@[^/]+/video/(\d+)")


class TikTokResolver(BaseResolver):
    name = "tiktok"
    hosts = (
        "tiktok.com",
        "vm.tiktok.com",
        "vt.tiktok.com",
        "m.tiktok.com",
    )

    async def resolve(self, url: str) -> ResolvedMedia:
        # Short links redirect to the canonical /@user/video/<id> page.
        if host_of(url) in ("vm.tiktok.com", "vt.tiktok.com"):
            try:
                response = await get_client().get(url)
                url = str(response.url)
            except Exception as exc:
                raise ResolverError(UPSTREAM_ERROR, "Couldn't open that TikTok link.") from exc

        match = VIDEO_RE.search(url)
        if not match:
            raise ResolverError(NOT_FOUND, "No TikTok video ID found in that link.")
        video_id = match.group(1)

        headers = cookie_header(get_settings().tiktok_cookies)
        try:
            page = await fetch_text(url, headers=headers)
        except Exception as exc:
            raise ResolverError(UPSTREAM_ERROR, "Couldn't reach TikTok. Try again shortly.") from exc

        match = DATA_RE.search(page)
        if not match:
            raise ResolverError(NOT_FOUND, "TikTok didn't return video data. It may be private.")
        try:
            scope = json.loads(match.group(1)).get("__DEFAULT_SCOPE__", {})
        except json.JSONDecodeError as exc:
            raise ResolverError(UPSTREAM_ERROR, "Couldn't parse TikTok's response.") from exc

        detail = scope.get("webapp.video-detail") or {}
        if detail.get("statusCode") not in (0, None, 200):
            raise ResolverError(PRIVATE, "This video is private, deleted, or unavailable.")
        item = (detail.get("itemInfo") or {}).get("itemStruct")
        if not item:
            raise ResolverError(NOT_FOUND, "This video is private, deleted, or unavailable.")

        video = item.get("video") or {}
        variants: list[Variant] = []
        for entry in video.get("bitrateInfo") or []:
            if isinstance(entry, str):
                try:
                    entry = json.loads(entry)
                except json.JSONDecodeError:
                    continue
            addr = entry.get("PlayAddr") or {}
            src = clean_url(addr.get("Src") or entry.get("Src"))
            if not src:
                continue
            bitrate = entry.get("BitRate")
            try:
                bitrate = int(bitrate) if bitrate else None
            except (TypeError, ValueError):
                bitrate = None
            variants.append(
                Variant(
                    label=label_for(bitrate, addr.get("Height")),
                    url=src,
                    width=addr.get("Width"),
                    height=addr.get("Height"),
                )
            )

        for key in ("playAddr", "downloadAddr"):
            addr = video.get(key) or {}
            src = clean_url(addr.get("Src"))
            if src and not any(v.url == src for v in variants):
                variants.append(Variant(label="original", url=src, width=addr.get("Width"), height=addr.get("Height")))

        if not variants:
            raise ResolverError(NO_MEDIA, "No downloadable video found in this TikTok post.")

        author = item.get("author") or {}
        return ResolvedMedia(
            id=video_id,
            author=author.get("nickname") or author.get("uniqueId") or "unknown",
            handle=author.get("uniqueId") or "unknown",
            platform=self.name,
            text=(item.get("desc") or "").strip(),
            avatar_url=clean_url(author.get("avatarLarger")) or None,
            items=[
                MediaItem(
                    index=1,
                    kind="gif" if item.get("imagePost") else "video",
                    thumbnail=clean_url(video.get("cover")) or None,
                    duration_seconds=video.get("duration"),
                    variants=variants,
                )
            ],
        )
