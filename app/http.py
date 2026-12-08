"""Shared async HTTP client for scrapers and media downloads."""

from __future__ import annotations

import httpx

from .config import get_settings

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        settings = get_settings()
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.request_timeout),
            follow_redirects=True,
            headers={
                "User-Agent": UA,
                "Accept-Language": "en-US,en;q=0.9",
            },
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


async def fetch_json(url: str, *, headers: dict[str, str] | None = None) -> dict:
    response = await get_client().get(url, headers=headers)
    response.raise_for_status()
    return response.json()


async def fetch_text(url: str, *, headers: dict[str, str] | None = None) -> str:
    response = await get_client().get(url, headers=headers)
    response.raise_for_status()
    return response.text


def cookie_header(raw: str) -> dict[str, str]:
    """Turn a pasted cookie string into a header dict."""
    return {"Cookie": raw.strip()} if raw.strip() else {}
