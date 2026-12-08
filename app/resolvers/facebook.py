from __future__ import annotations

import re

from ..errors import NO_MEDIA, NOT_FOUND, UPSTREAM_ERROR, ResolverError
from ..http import fetch_text
from ..models import MediaItem, ResolvedMedia, Variant
from .base import BaseResolver, clean_url

TAG_RE = re.compile(r"<meta\b[^>]*>", re.I)
PROP_RE = re.compile(r'property\s*=\s*["\']([^"\']+)["\']', re.I)
CONTENT_RE = re.compile(r'content\s*=\s*["\']([^"\']*)["\']', re.I)
PLAYABLE_RE = re.compile(r'"playable_url(?:_quality_hd)?":"(.*?)"')
ID_RE = re.compile(r"/(?:videos|reel|watch)/(\d+)")


def parse_meta(page: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for tag in TAG_RE.findall(page):
        prop = PROP_RE.search(tag)
        content = CONTENT_RE.search(tag)
        if prop and content:
            meta.setdefault(prop.group(1).lower(), clean_url(content.group(1)))
    return meta


class FacebookResolver(BaseResolver):
    name = "facebook"
    hosts = ("facebook.com", "www.facebook.com", "fb.com", "m.facebook.com")

    async def resolve(self, url: str) -> ResolvedMedia:
        match = ID_RE.search(url)
        if not match:
            raise ResolverError(NOT_FOUND, "No Facebook video ID found in that link.")
        video_id = match.group(1)

        try:
            page = await fetch_text(url)
        except Exception as exc:
            raise ResolverError(UPSTREAM_ERROR, "Couldn't reach Facebook. Try again shortly.") from exc

        meta = parse_meta(page)

        variants: list[Variant] = []
        candidates = [
            meta.get("og:video:secure_url"),
            meta.get("og:video:url"),
            meta.get("og:video"),
        ]
        candidates += [clean_url(x) for x in PLAYABLE_RE.findall(page)]
        for src in candidates:
            if src and not any(v.url == src for v in variants):
                variants.append(Variant(label="original", url=src))

        if not variants:
            raise ResolverError(NO_MEDIA, "No downloadable video found. Facebook often hides videos behind a login.")

        return ResolvedMedia(
            id=video_id,
            author=meta.get("og:title", "facebook").split(" on Facebook")[0].strip() or "facebook",
            handle="facebook",
            platform=self.name,
            text=meta.get("og:description", ""),
            avatar_url=None,
            items=[
                MediaItem(
                    index=1,
                    kind="video",
                    thumbnail=meta.get("og:image"),
                    variants=variants,
                )
            ],
        )
