from __future__ import annotations

import html
import re
from urllib.parse import unquote, urlparse

from ..errors import INVALID_URL, ResolverError
from ..models import ResolvedMedia

URL_RE = re.compile(r"https?://[^\s<>\[\]()\"']+")


def extract_url(text: str) -> str:
    text = (text or "").strip()
    match = URL_RE.search(text)
    if not match:
        raise ResolverError(INVALID_URL, "That doesn't look like a link. Send a post URL.")
    url = match.group(0).rstrip(".,;:!?")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ResolverError(INVALID_URL, "That doesn't look like a valid link.")
    return url


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def is_host(url: str, *hosts: str) -> bool:
    host = host_of(url)
    return any(host == h or host.endswith("." + h) for h in hosts)


def clean_url(raw: str | None) -> str:
    if not raw:
        return ""
    value = html.unescape(str(raw))
    value = value.replace("\\/", "/").replace("\\u0026", "&")
    return unquote(value).strip()


def label_for(bitrate: int | None, height: int | None = None) -> str:
    if bitrate:
        return f"{max(1, int(bitrate) // 1000)}k"
    if height:
        return f"{height}p"
    return "mp4"


class BaseResolver:
    name = "base"
    hosts: tuple[str, ...] = ()

    def can_handle(self, url: str) -> bool:
        return is_host(url, *self.hosts)

    async def resolve(self, url: str) -> ResolvedMedia:  # pragma: no cover
        raise NotImplementedError
