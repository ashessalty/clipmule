from __future__ import annotations

import re
import secrets

from ..errors import NO_MEDIA, NOT_FOUND, UPSTREAM_ERROR, ResolverError
from ..http import fetch_json
from ..models import MediaItem, ResolvedMedia, Variant
from .base import BaseResolver, clean_url, label_for

STATUS_RE = re.compile(r"/(?:status|statuses)/(\d+)")
RES_RE = re.compile(r"/vid/avc1/(\d+)x(\d+)/")


class TwitterResolver(BaseResolver):
    name = "twitter"
    hosts = ("twitter.com", "x.com")

    async def resolve(self, url: str) -> ResolvedMedia:
        match = STATUS_RE.search(url)
        if not match:
            raise ResolverError(NOT_FOUND, "No post ID found in that link.")
        post_id = match.group(1)

        endpoint = (
            "https://cdn.syndication.twimg.com/tweet-result"
            f"?id={post_id}&lang=en&token={secrets.token_hex(4)}"
        )
        try:
            data = await fetch_json(endpoint)
        except Exception as exc:
            raise ResolverError(UPSTREAM_ERROR, "Couldn't reach X. Try again shortly.") from exc

        if data.get("__typename") != "Tweet" or str(data.get("id_str")) != post_id:
            raise ResolverError(NOT_FOUND, "This post doesn't exist or was deleted.")

        user = data.get("user") or {}
        items: list[MediaItem] = []

        for index, detail in enumerate(data.get("mediaDetails") or [], start=1):
            media_url = clean_url(detail.get("media_url_https"))
            kind = detail.get("type") or "photo"
            variants: list[Variant] = []

            if kind in ("video", "animated_gif"):
                info = detail.get("video_info") or {}
                for raw in info.get("variants") or []:
                    if raw.get("content_type") != "video/mp4":
                        continue  # HLS playlists can't be sent through Telegram
                    media = clean_url(raw.get("url"))
                    if not media:
                        continue
                    res = RES_RE.search(media)
                    variants.append(
                        Variant(
                            label=label_for(raw.get("bitrate"), int(res.group(2)) if res else None),
                            url=media,
                            width=int(res.group(1)) if res else None,
                            height=int(res.group(2)) if res else None,
                            size_bytes=raw.get("content_length"),
                        )
                    )
                kind = "gif" if kind == "animated_gif" else "video"
            elif kind == "photo":
                if media_url:
                    variants.append(Variant(label="photo", url=media_url))

            if not variants:
                continue

            duration_ms = (detail.get("video_info") or {}).get("duration_millis")
            items.append(
                MediaItem(
                    index=index,
                    kind=kind,
                    thumbnail=media_url or None,
                    duration_seconds=float(duration_ms) / 1000 if duration_ms else None,
                    variants=variants,
                )
            )

        if not items:
            raise ResolverError(NO_MEDIA, "No downloadable video or photo in this post.")

        text = re.sub(r"https://t\.co/\S+", "", data.get("text") or "").strip()
        return ResolvedMedia(
            id=post_id,
            author=user.get("name") or "unknown",
            handle=user.get("screen_name") or "unknown",
            platform=self.name,
            text=text,
            avatar_url=clean_url(user.get("profile_image_url_https")) or None,
            items=items,
        )
