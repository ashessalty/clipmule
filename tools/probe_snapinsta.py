"""Drive SnapInsta through Scrapling's stealth browser and record its API traffic.

Run: python tools/probe_snapinsta.py "https://www.instagram.com/p/<shortcode>/"
Requires: pip install "scrapling[fetchers]==0.5.3" and the browser install.
"""

from __future__ import annotations

import sys

from scrapling.fetchers import StealthySession

TARGET = sys.argv[1] if len(sys.argv) > 1 else "https://www.instagram.com/p/C2VFqJMtui4/"
HOME = "https://snapinsta.to/en46"
ws_messages: list[str] = []


def setup_ws(page):
    def on_socket(socket):
        ws_messages.append(f"WS OPEN {socket.url}")
        socket.on("framereceived", lambda data: ws_messages.append(f"RECV {str(data)[:400]}"))
        socket.on("framesent", lambda data: ws_messages.append(f"SENT {str(data)[:200]}"))

    page.on("websocket", on_socket)


def drive(page):
    # Cookie-consent overlay intercepts clicks; remove it before interacting.
    page.evaluate(
        "() => { document.querySelectorAll('.fc-consent-root, .fc-dialog-overlay')"
        ".forEach(e => e.remove()); }"
    )
    page.locator("#s_input").fill(TARGET)
    page.locator("button.btn-default").first.click(force=True)
    try:
        page.wait_for_function(
            "() => (document.querySelector('#search-result')?.innerHTML || '').length > 60",
            timeout=60000,
        )
    except Exception as exc:
        print("wait_for_result:", str(exc)[:120])
    page.wait_for_timeout(5000)


def main() -> None:
    with StealthySession(
        headless=True,
        solve_cloudflare=True,
        record_requests=True,
        max_recorded_requests=200,
        timeout=90000,
        disable_resources=True,
        google_search=False,
        page_setup=setup_ws,
    ) as session:
        page = session.fetch(HOME, page_action=drive, timeout=90000)
        print("page status:", page.status)
        result = page.css("#search-result")
        if result:
            from pathlib import Path

            Path("tools/last_result.html").write_text(str(result[0]), encoding="utf-8")
            print("result html (first 400):", str(result[0])[:400])
            for link in result[0].css("a"):
                print("LINK:", (link.attrib.get("href") or "")[:300], "|", link.text[:80])
        print("\n--- recorded API traffic ---")
        for response in session.network.search(limit=None, include_static=False):
            url = response.url or ""
            if any(k in url for k in ("ajaxSearch", "get-url", "userverify", "convert", "/sub/")):
                print(f"\n[{response.method}] {response.status} {url[:180]}")
                if response.meta.get("request_body"):
                    print("REQ:", response.meta["request_body"][:400])
                if response.body:
                    from pathlib import Path

                    if "ajaxSearch" in url:
                        Path("tools/last_ajax.json").write_bytes(response.body)
                    print("RES:", response.body[:800].decode("utf-8", "replace"))
        print("\n--- websocket frames ---")
        for message in ws_messages[:40]:
            print(message)


if __name__ == "__main__":
    main()
