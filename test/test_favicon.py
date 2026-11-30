"""Favicon: the dashboard and its static demo snapshot both carry a browser-tab icon."""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402

client = server.app.test_client()


def _icon_hrefs(html):
    return re.findall(r'<link rel="(?:icon|apple-touch-icon)"[^>]*href="([^"]+)"', html)


def test_page_links_svg_and_apple_touch_icons():
    html = client.get("/").get_data(as_text=True)
    assert '<link rel="icon" type="image/svg+xml" href="/static/favicon.svg"' in html
    assert '<link rel="apple-touch-icon" href="/static/apple-touch-icon.png"' in html


def test_every_linked_icon_is_served():
    html = client.get("/").get_data(as_text=True)
    hrefs = _icon_hrefs(html)
    assert hrefs
    for href in hrefs:
        r = client.get(href)
        assert r.status_code == 200, href
        assert r.mimetype.startswith("image/"), (href, r.mimetype)


def test_favicon_ico_route():
    r = client.get("/favicon.ico")
    assert r.status_code == 200
    assert r.mimetype in ("image/vnd.microsoft.icon", "image/x-icon")
    assert r.data[:4] == b"\x00\x00\x01\x00"  # ICO header


def test_apple_touch_icon_is_small_180px_png():
    png = Path(server.app.root_path, "static", "apple-touch-icon.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    assert (width, height) == (180, 180)
    assert len(png) < 10_000


def test_snapshot_assets_make_every_icon_resolve(tmp_path):
    with server.app.app_context():
        html = server.render_template("index.html")
    server.copy_snapshot_assets(str(tmp_path))
    hrefs = _icon_hrefs(html)
    assert hrefs
    for href in hrefs:
        assert (tmp_path / href.lstrip("/")).is_file(), href
    assert (tmp_path / "favicon.ico").is_file()
