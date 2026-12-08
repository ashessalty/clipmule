"""Find a public Instagram reel URL using the stealth browser."""

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.stealth import fetch, text_of

async def main():
    for profile in ("https://www.instagram.com/instagram/", "https://www.instagram.com/meteorology/"):
        page = await fetch(profile, timeout=90_000)
        html = text_of(page)
        links = sorted(set(re.findall(r"/(?:reel|p|tv)/([A-Za-z0-9_-]+)/?", html)))
        print(profile, "status", page.status, "shortcodes", len(links), links[:10])
        if links:
            print("REEL_URL", f"https://www.instagram.com/reel/{links[0]}/")
            return

asyncio.run(main())
