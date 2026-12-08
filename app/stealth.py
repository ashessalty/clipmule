"""Optional Scrapling-powered stealth browser (d4vinci) with Turnstile solving.

Not imported at module load by the bot: install only if you need it.
    pip install "scrapling[fetchers]==0.5.3"
    scrapling install     # browser binaries
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable


def available() -> bool:
    try:
        import scrapling.fetchers  # noqa: F401

        return True
    except ImportError:
        return False


async def fetch(
    url: str,
    *,
    solve_cloudflare: bool = True,
    timeout: int = 90_000,
    page_action: Callable[[Any], None] | None = None,
    page_setup: Callable[[Any], None] | None = None,
    **kwargs: Any,
) -> Any:
    """Fetch a page in a stealth browser; returns Scrapling's Response."""
    if not available():
        raise RuntimeError("Scrapling is not installed")
    from scrapling.fetchers import StealthyFetcher

    return await asyncio.to_thread(
        StealthyFetcher.fetch,
        url,
        solve_cloudflare=solve_cloudflare,
        timeout=timeout,
        page_action=page_action,
        page_setup=page_setup,
        google_search=False,
        **kwargs,
    )


def text_of(page: Any) -> str:
    body = page.body
    return body.decode(page.encoding or "utf-8", errors="replace") if isinstance(body, bytes) else str(body)
