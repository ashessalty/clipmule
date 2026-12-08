from __future__ import annotations

import time
from collections import defaultdict, deque

from .config import get_settings

_hits: dict[int, deque[float]] = defaultdict(deque)


def allow(user_id: int) -> bool:
    """Sliding-window limiter. Enough for a public bot without a database."""
    limit = max(1, get_settings().rate_limit_per_minute)
    now = time.monotonic()
    window = _hits[user_id]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= limit:
        return False
    window.append(now)
    return True
