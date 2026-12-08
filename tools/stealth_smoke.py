from scrapling.fetchers import StealthyFetcher

page = StealthyFetcher.fetch(
    "https://snapinsta.to/en46",
    solve_cloudflare=True,
    timeout=90000,
    network_idle=False,
    disable_resources=True,
    google_search=False,
)
print("status", page.status)
print("title", page.css("title::text").get())
print("has form", bool(page.css("#search-form")))
print("html_len", len(page.body))
