from __future__ import annotations

import re
from urllib.parse import urlparse

from ..errors import NO_MEDIA, NOT_FOUND, UPSTREAM_ERROR, ResolverError
from ..http import fetch_json
from ..models import MediaItem, ResolvedMedia, Variant
from .base import BaseResolver, clean_url

POST_RE = re.compile(r"/comments/([a-z0-9]+)")
SHORT_RE = re.compile(r"redd\.it/([a-z0-9]+)")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp")


class RedditResolver(BaseResolver):
    name = "reddit"
    hosts = ("reddit.com", "www.reddit.com", "old.reddit.com", "redd.it")

    async def resolve(self, url: str) -> ResolvedMedia:
        post_id = None
        if short := SHORT_RE.search(url):
            post_id = short.group(1)
        elif match := POST_RE.search(url):
            post_id = match.group(1)
        if not post_id:
            raise ResolverError(NOT_FOUND, "No Reddit post ID found in that link.")

        api = f"https://www.reddit.com/comments/{post_id}.json?raw_json=1"
        try:
            payload = await fetch_json(api, headers={"User-Agent": "tg-media-bot/1.0 (media downloader)"})
        except Exception as exc:
            raise ResolverError(UPSTREAM_ERROR, "Reddit blocked or couldn't be reached. Try again later.") from exc

        try:
            data = payload[0]["data"]["children"][0]["data"]
        except (IndexError, KeyError, TypeError) as exc:
            raise ResolverError(NOT_FOUND, "This post doesn't exist or was deleted.") from exc

        items: list[MediaItem] = []

        video = (data.get("media") or {}).get("reddit_video") or (data.get("secure_media") or {}).get("reddit_video")
        if not video:
            video = (data.get("preview") or {}).get("reddit_video_preview")
        if video:
            src = clean_url(video.get("fallback_url") or video.get("hls_url"))
            if src and ".m3u8" not in src:
                items.append(
                    MediaItem(
                        index=1,
                        kind="gif" if data.get("is_gif") else "video",
                        thumbnail=clean_url((data.get("preview") or {}).get("images", [{}])[0].get("source", {}).get("url")) or None,
                        duration_seconds=video.get("duration"),
                        variants=[
                            Variant(
                                label=f"{video.get('height')}p" if video.get("height") else "video",
                                url=src,
                                width=video.get("width"),
                                height=video.get("height"),
                            )
                        ],
                    )
                )

        if not items:
            metadata = data.get("media_metadata") or {}
            for index, entry in enumerate(metadata.values(), start=1):
                source = entry.get("s") or {}
                src = clean_url(source.get("gif") or source.get("u"))
                if src:
                    items.append(
                        MediaItem(
                            index=index,
                            kind="image",
                            variants=[Variant(label="image", url=src)],
                        )
                    )

        if not items:
            direct = clean_url(data.get("url_overridden_by_dest") or "")
            if direct.lower().split("?")[0].endswith(IMAGE_EXT):
                items.append(MediaItem(index=1, kind="image", variants=[Variant(label="image", url=direct)]))

        if not items:
            raise ResolverError(NO_MEDIA, "No downloadable media in this Reddit post.")

        return ResolvedMedia(
            id=post_id,
            author=data.get("author") or "unknown",
            handle=data.get("author") or "unknown",
            platform=self.name,
            text=(data.get("title") or "") + (("\n\n" + data["selftext"][:500]) if data.get("selftext") else ""),
            items=items,
        )
