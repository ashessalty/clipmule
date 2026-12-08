"""Offline parser tests. Run with: python -m pytest tests -q"""

import json

import pytest

from app.downloader import is_allowed_media_url
from app.errors import ResolverError
from app.i18n import t, normalize_lang
from app.resolvers import extract_url
from app.resolvers.base import label_for
from app.resolvers.instagram import balanced_json, json_after, node_to_item
from app.resolvers.tiktok import DATA_RE
from app.resolvers.twitter import RES_RE, STATUS_RE


def test_extract_url():
    assert extract_url("look at https://x.com/user/status/123?x=1 please") == "https://x.com/user/status/123?x=1"
    with pytest.raises(ResolverError):
        extract_url("no link here")


def test_label_for():
    assert label_for(2176000) == "2176k"
    assert label_for(None, 1080) == "1080p"


def test_twitter_regexes():
    assert STATUS_RE.search("https://x.com/u/status/123456").group(1) == "123456"
    assert RES_RE.search("https://video.twimg.com/a/vid/avc1/1354x720/x.mp4").groups() == ("1354", "720")


def test_tiktok_data_extraction():
    payload = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"statusCode": 0}}}
    page = f'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{json.dumps(payload)}</script>'
    assert DATA_RE.search(page).group(1) == json.dumps(payload)


def test_instagram_balanced_json():
    raw = '{"video_versions":[{"url":"https://cdninstagram.com/v.mp4","height":1080}]}'
    assert balanced_json(raw, 0) == raw
    page = 'prefix "image_versions2": {"candidates": [{"url": "https://x/y.jpg"}]} suffix'
    assert json_after(page, "image_versions2") == {
        "candidates": [{"url": "https://x/y.jpg"}]
    }


def test_instagram_node_to_item():
    node = {
        "video_versions": [{"url": "https://cdninstagram.com/v.mp4", "height": 1080, "width": 608}],
        "image_versions2": {
            "candidates": [
                {"url": "https://cdninstagram.com/a.jpg", "width": 640, "height": 640},
                {"url": "https://cdninstagram.com/b.jpg", "width": 1080, "height": 1080},
            ]
        },
        "display_url": "https://cdninstagram.com/a.jpg",
    }
    item = node_to_item(node, 1)
    assert item.kind == "video"
    assert [v.label for v in item.variants] == ["1080p", "640x640", "1080x1080"]


def test_i18n():
    assert normalize_lang("es-ES") == "es"
    assert t("es", "saved", label="1080p") == "Guardado 1080p ✅"
    assert t("xx", "saved", label="hd") == "Saved hd ✅"


def test_media_allowlist():
    assert is_allowed_media_url("https://video.twimg.com/a/b.mp4")
    assert is_allowed_media_url("https://v16.tiktokcdn.com/video.mp4")
    assert not is_allowed_media_url("https://example.com/video.mp4")
    assert not is_allowed_media_url("http://video.twimg.com/video.mp4")
