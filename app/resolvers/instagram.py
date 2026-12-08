from __future__ import annotations

import html
import json
import re

from .. import stealth
from ..config import get_settings
from ..errors import LIVE, NO_MEDIA, NOT_FOUND, PRIVATE, UPSTREAM_ERROR, ResolverError
from ..http import cookie_header, fetch_text
from ..models import MediaItem, ResolvedMedia, Variant
from .base import BaseResolver, clean_url

TAG_RE = re.compile(r"<meta\b[^>]*>", re.I)
PROP_RE = re.compile(r'property\s*=\s*["\']([^"\']+)["\']', re.I)
CONTENT_RE = re.compile(r'content\s*=\s*["\']([^"\']*)["\']', re.I)
SCRIPT_RE = re.compile(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', re.S | re.I)
SJS_RE = re.compile(r'\bdata-sjs[^>]*>(.*?)</script>', re.S | re.I)
POST_RE = re.compile(r"instagram\.com/(?:p|reel|reels|tv)/([^/?#]+)")
STORY_RE = re.compile(r"instagram\.com/stories/([^/?#]+)/(\d+)")
PROFILE_RE = re.compile(r"instagram\.com/([A-Za-z0-9_.]+)/?(?:\?|#|$)")
RESERVED = {"p", "reel", "reels", "tv", "stories", "explore", "accounts", "about", "legal"}

JSON_KEYS = (
    "xdt_api__v1__media__shortcode__web_info",
    "xdt_shortcode_media",
    "PolarisPostRootQuery",
    "edge_sidecar_to_children",
    "timeline_media",
    "xdt_api__v1__feed__user_timeline_graphql_query",
    "story_media",
)


def parse_meta(page: str) -> dict[str, str]:
    """Linear meta-tag scan: bounded per tag, no cross-tag backtracking."""
    meta: dict[str, str] = {}
    for tag in TAG_RE.findall(page):
        prop = PROP_RE.search(tag)
        content = CONTENT_RE.search(tag)
        if prop and content:
            meta.setdefault(prop.group(1).lower(), clean_url(content.group(1)))
    return meta


def balanced_json(text: str, start: int) -> str | None:
    """Extract a balanced {...} or [...] starting at `start`."""
    opening = text[start]
    closing = {"{": "}", "[": "]"}[opening]
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        char = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
            if depth == 0 and char == closing:
                return text[start : i + 1]
    return None


def json_after(text: str, key: str) -> object | None:
    match = re.search(r'"' + re.escape(key) + r'"\s*:\s*([\[{])', text)
    if not match:
        return None
    raw = balanced_json(text, match.start(1))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def walk_nodes(value: object):
    if isinstance(value, dict):
        if "video_versions" in value or "image_versions2" in value:
            yield value
        for child in value.values():
            yield from walk_nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_nodes(child)


def node_to_item(node: dict, index: int) -> MediaItem | None:
    variants: list[Variant] = []
    for entry in node.get("video_versions") or []:
        url = clean_url(entry.get("url"))
        if not url or ".m3u8" in url:
            continue
        height, width = entry.get("height"), entry.get("width")
        variants.append(
            Variant(
                label=f"{height}p" if height else "video",
                url=url,
                width=width,
                height=height,
            )
        )

    candidates = (node.get("image_versions2") or {}).get("candidates") or []
    for entry in candidates:
        url = clean_url(entry.get("url"))
        if not url:
            continue
        width, height = entry.get("width"), entry.get("height")
        label = f"{width}x{height}" if width and height else (f"{height}p" if height else "image")
        if not any(v.url == url for v in variants):
            variants.append(Variant(label=label, url=url, width=width, height=height))

    display = clean_url(node.get("display_url"))
    if display and not any(v.url == display for v in variants):
        variants.append(Variant(label="original", url=display))

    if not variants:
        return None

    has_video = bool(node.get("video_versions"))
    return MediaItem(
        index=index,
        kind="video" if has_video else "image",
        thumbnail=display or (variants[0].url if not has_video else None),
        duration_seconds=node.get("video_duration") or node.get("duration"),
        variants=variants,
    )


class InstagramResolver(BaseResolver):
    name = "instagram"
    hosts = ("instagram.com", "www.instagram.com", "instagr.am")

    async def resolve(self, url: str) -> ResolvedMedia:
        post = POST_RE.search(url)
        story = STORY_RE.search(url)
        profile = PROFILE_RE.search(url) if not (post or story) else None
        username = None
        post_id = None

        if post:
            post_id = post.group(1)
        elif story:
            username, post_id = story.group(1), story.group(2)
        elif profile:
            username = profile.group(1)
            if username.lower() in RESERVED:
                raise ResolverError(NOT_FOUND, "No Instagram post ID found in that link.")
            post_id = username
        else:
            raise ResolverError(NOT_FOUND, "No Instagram post ID found in that link.")

        settings = get_settings()
        headers = cookie_header(settings.instagram_cookies)
        try:
            if settings.stealth_fallback and stealth.available():
                page = stealth.text_of(await stealth.fetch(url, timeout=90_000))
            else:
                page = await fetch_text(url, headers=headers)
        except Exception as exc:
            raise ResolverError(UPSTREAM_ERROR, "Couldn't reach Instagram. Try again shortly.") from exc

        if re.search(r'"is_live"\s*:\s*true', page):
            raise ResolverError(LIVE, "This is a live stream. Try again after it ends.")

        meta = parse_meta(page)

        roots: list[object] = []
        for match in list(SCRIPT_RE.findall(page))[:20] + list(SJS_RE.findall(page))[:20]:
            try:
                roots.append(json.loads(html.unescape(match)))
            except json.JSONDecodeError:
                continue
        for key in JSON_KEYS:
            parsed = json_after(page, key)
            if parsed is not None:
                roots.append(parsed)

        nodes: list[dict] = []
        seen: set[str] = set()
        for root in roots:
            for node in walk_nodes(root):
                marker = clean_url(node.get("display_url")) or str(node.get("id") or id(node))
                if marker not in seen:
                    seen.add(marker)
                    nodes.append(node)

        items: list[MediaItem] = []
        for node in nodes:
            item = node_to_item(node, len(items) + 1)
            if item and not any(v.url == item.variants[0].url for old in items for v in old.variants):
                items.append(item)

        # Fallback for pages that only expose Open Graph tags.
        if not items:
            pseudo: dict = {}
            for key in ("og:video:secure_url", "og:video:url", "og:video"):
                if meta.get(key):
                    pseudo["video_versions"] = [{"url": meta[key], "height": 0}]
                    break
            if not pseudo and meta.get("og:image"):
                pseudo = {"display_url": meta["og:image"]}
            if pseudo:
                item = node_to_item(pseudo, 1)
                if item:
                    items.append(item)

        if not items:
            raise ResolverError(
                PRIVATE,
                "Instagram hid this post behind a login. Public posts work; set INSTAGRAM_COOKIES for your own content.",
            )

        if story:
            title = f"Story @{username}"
        elif profile:
            title = f"@{username}"
            items = items[:12]
        else:
            title = meta.get("og:title", "instagram").split(" on Instagram")[0].strip() or "instagram"

        return ResolvedMedia(
            id=str(post_id),
            author=title,
            handle=username or title,
            platform=self.name,
            text=meta.get("og:description", ""),
            items=items,
        )
