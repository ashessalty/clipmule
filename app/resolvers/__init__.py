from __future__ import annotations

from ..errors import NOT_SUPPORTED, ResolverError
from ..models import ResolvedMedia
from .base import BaseResolver, extract_url
from .facebook import FacebookResolver
from .instagram import InstagramResolver
from .reddit import RedditResolver
from .tiktok import TikTokResolver
from .twitter import TwitterResolver

RESOLVERS: list[BaseResolver] = [
    TwitterResolver(),
    TikTokResolver(),
    InstagramResolver(),
    RedditResolver(),
    FacebookResolver(),
]


async def resolve_media(raw: str) -> ResolvedMedia:
    url = extract_url(raw)
    for resolver in RESOLVERS:
        if resolver.can_handle(url):
            return await resolver.resolve(url)
    names = ", ".join(r.name for r in RESOLVERS)
    raise ResolverError(NOT_SUPPORTED, f"Unsupported site. I can handle: {names}.")


__all__ = ["RESOLVERS", "resolve_media", "extract_url"]
