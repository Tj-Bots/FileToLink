"""Escape and layout checks for the player page.

MiniJinja has no contextual autoescaping, so the template depends on |tojson
for the config blob and attribute autoescaping for markup.
"""
import html
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import minijinja
import pytest
from aiohttp import web

from Thunder.server.exceptions import InvalidHash
from Thunder.utils import render_template

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "Thunder" / "template"

BREAKOUT = 'x" onload="alert(1)</script><script>alert(1)</script>'
URL_WITH_AMPERSAND = "https://example.invalid/f/abc123/clip.mp4?disposition=inline&token=xyz"


@pytest.fixture(autouse=True)
def _template_dir(monkeypatch):
    """Resolve templates from the repo, not the process working directory."""
    monkeypatch.setattr(
        render_template.template_env,
        "loader",
        render_template.minijinja.load_from_path([str(TEMPLATE_DIR)]),
    )


def _config_blob(page: str) -> dict:
    """Extract and parse window.__CINEMA_CONFIG__ from a rendered page."""
    match = re.search(r"window\.__CINEMA_CONFIG__ = (\{.*?\});\n", page, re.DOTALL)
    assert match, "config blob not found"
    return json.loads(match.group(1))


async def test_video_page_embeds_explicit_download_url_without_query():
    stream_url = "https://example.invalid/s/abc123/clip.mp4"
    download_url = "https://example.invalid/d/abc123/clip.mp4"
    page = await render_template.render_media_page(
        "clip.mp4", stream_url, download_url=download_url, mime_type="video/mp4", file_size=1024
    )

    assert _config_blob(page)["src"] == stream_url
    hrefs = [html.unescape(h) for h in re.findall(r'href="([^"]+)"', page)]
    assert download_url in hrefs
    assert stream_url not in hrefs


async def test_render_fallback_page_embeds_d_and_s_and_checks_tag(monkeypatch):
    from types import SimpleNamespace

    from Thunder.server.exceptions import InvalidHash
    from Thunder.utils.bot_utils import build_fallback_tag, build_fallback_token
    from Thunder.vars import Var

    monkeypatch.setattr(Var, "URL", "https://example.invalid/", raising=False)
    monkeypatch.setattr(Var, "BIN_CHANNEL", -100123, raising=False)
    media = SimpleNamespace(
        file_unique_id="uniq-xyz",
        file_name="My Clip (HD).mp4",
        mime_type="video/mp4",
        file_size=2048,
    )
    msg = SimpleNamespace(
        id=77,
        empty=False,
        video=media,
        audio=None, document=None, photo=None, sticker=None, animation=None, voice=None, video_note=None,
    )

    async def fake_fetch(_cli, _chat_id, _msg_id, deadline=None):
        return msg

    monkeypatch.setattr(render_template, "fetch_message", fake_fetch)

    token = build_fallback_token(77, "uniq-xyz")
    tag = build_fallback_tag(77, "uniq-xyz")
    page = await render_template.render_fallback_page(77, tag)
    assert _config_blob(page)["src"] == f"https://example.invalid/s/{token}/My-Clip-HD.mp4"
    hrefs = [html.unescape(h) for h in re.findall(r'href="([^"]+)"', page)]
    assert f"https://example.invalid/d/{token}/My-Clip-HD.mp4" in hrefs
    assert "disposition=inline" not in page

    with pytest.raises(InvalidHash):
        await render_template.render_fallback_page(77, "00000000")


@pytest.mark.parametrize(
    ("media_attr", "mime_type", "expected_name", "expects_video"),
    [
        ("video", None, "file_uniq-xyz.mp4", True),
        ("video", "application/octet-stream", "file_uniq-xyz.mp4", True),
        ("sticker", "application/octet-stream", "file_uniq-xyz.webp", False),
    ],
)
async def test_render_fallback_page_preserves_media_kind_extension(
    monkeypatch, media_attr, mime_type, expected_name, expects_video
):
    from types import SimpleNamespace

    from Thunder.utils.bot_utils import build_fallback_tag, build_fallback_token
    from Thunder.vars import Var

    monkeypatch.setattr(Var, "URL", "https://example.invalid/", raising=False)
    monkeypatch.setattr(Var, "BIN_CHANNEL", -100123, raising=False)
    media = SimpleNamespace(
        file_unique_id="uniq-xyz",
        file_name=None,
        mime_type=mime_type,
        file_size=2048,
    )
    msg_fields = {
        "id": 78,
        "empty": False,
        "audio": None,
        "document": None,
        "photo": None,
        "sticker": None,
        "animation": None,
        "video": None,
        "voice": None,
        "video_note": None,
    }
    msg_fields[media_attr] = media
    msg = SimpleNamespace(**msg_fields)

    async def fake_fetch(_cli, _chat_id, _msg_id, deadline=None):
        return msg

    monkeypatch.setattr(render_template, "fetch_message", fake_fetch)

    token = build_fallback_token(78, "uniq-xyz")
    tag = build_fallback_tag(78, "uniq-xyz")
    page = await render_template.render_fallback_page(78, tag)
    cfg = _config_blob(page)
    assert cfg["fileName"] == expected_name
    assert cfg["src"] == f"https://example.invalid/s/{token}/{expected_name}"
    assert cfg["isVideo"] is expects_video
    hrefs = [html.unescape(h) for h in re.findall(r'href="([^"]+)"', page)]
    assert f"https://example.invalid/d/{token}/{expected_name}" in hrefs


async def test_video_page_embeds_stream_and_download_urls():
    page = await render_template.render_media_page(
        "clip.mp4", URL_WITH_AMPERSAND, mime_type="video/mp4", file_size=1024
    )

    assert "clip.mp4" in page
    # The stream URL reaches the player through the JSON config, escaped for JS.
    assert _config_blob(page)["src"] == URL_WITH_AMPERSAND
    # The download link drops the inline disposition query. Unescape first: the
    # engine writes "/" as &#x2f;, which the browser decodes but Python does not.
    download_hrefs = [html.unescape(h) for h in re.findall(r'href="([^"]+)"', page)]
    assert "https://example.invalid/f/abc123/clip.mp4" in download_hrefs
    assert not any("disposition=inline" in h for h in download_hrefs), \
        "the download link must not carry the inline disposition"
    assert "1.0 KB" in page


async def test_unknown_size_renders_a_placeholder():
    page = await render_template.render_media_page("clip.mp4", URL_WITH_AMPERSAND, mime_type="video/mp4")
    assert "Unknown" in page


async def test_config_blob_is_json_parseable_and_preserves_the_url():
    page = await render_template.render_media_page("clip.mp4", URL_WITH_AMPERSAND, mime_type="video/mp4")
    config = _config_blob(page)

    assert config["src"] == URL_WITH_AMPERSAND
    assert config["fileName"] == "clip.mp4"
    assert config["mimeType"] == "video/mp4"
    assert config["isVideo"] is True
    assert config["isAudio"] is False


async def test_script_context_does_not_break_out_of_the_script_tag():
    page = await render_template.render_media_page(BREAKOUT, URL_WITH_AMPERSAND, mime_type="video/mp4")

    assert "</script><script>alert(1)" not in page, "filename broke out of the script block"

    config = _config_blob(page)
    assert config["fileName"] == BREAKOUT, "escaping must round-trip, not mangle"


async def test_ampersand_is_escaped_per_context():
    page = await render_template.render_media_page("clip.mp4", URL_WITH_AMPERSAND, mime_type="video/mp4")

    # In <script> it must be the JS escape, never the HTML entity.
    assert "\\u0026token=xyz" in page
    # In an attribute it must be HTML-escaped; unescape to compare.
    srcs = [html.unescape(v) for v in re.findall(r'src="([^"]+)"', page)]
    assert URL_WITH_AMPERSAND in srcs


async def test_attribute_context_escapes_quotes_and_angles():
    page = await render_template.render_media_page(BREAKOUT, URL_WITH_AMPERSAND, mime_type="video/mp4")

    assert 'onload="alert(1)' not in page, "filename escaped the title attribute"
    title_tags = re.findall(r'<h1 class="title"[^>]*>.*?</h1>', page, re.DOTALL)
    assert title_tags, "title element missing"
    assert "<script>" not in title_tags[0]


async def test_audio_page_uses_the_player():
    page = await render_template.render_media_page("song.mp3", URL_WITH_AMPERSAND, mime_type="audio/mpeg")

    assert '<movi-player id="player"' in page
    assert "watch--audio" in page


async def test_image_page_renders_an_image_viewer_and_no_player():
    page = await render_template.render_media_page(
        "photo.jpg", "https://example.invalid/f/abc/photo.jpg", mime_type="image/jpeg"
    )

    assert 'class="image-viewer"' in page
    assert '<movi-player id="player"' not in page
    assert "watch--file" in page


async def test_svg_page_offers_download_instead_of_inline_image():
    page = await render_template.render_media_page(
        "vector.svg",
        "https://example.invalid/f/abc/vector.svg?disposition=inline",
        mime_type="image/svg+xml",
    )

    assert 'class="non-media"' in page
    assert 'class="image-viewer"' not in page
    assert "<img " not in page


async def test_non_media_page_offers_a_download():
    page = await render_template.render_media_page(
        "doc.pdf", "https://example.invalid/f/abc/doc.pdf", mime_type="application/pdf"
    )

    assert 'class="non-media"' in page
    assert "application/pdf" in page
    assert '<movi-player id="player"' not in page


async def test_player_page_has_the_player_and_its_scripts():
    page = await render_template.render_media_page("clip.mkv", URL_WITH_AMPERSAND, mime_type="video/x-matroska")

    assert '<movi-player id="player"' in page
    assert 'id="playerStage"' in page
    assert "/assets/i18n.js?v=" in page


@pytest.mark.parametrize(
    ("file_name", "mime_type", "expected"),
    [
        # The extension decides, because Telegram labels documents inconsistently.
        ("Fear.Street.1994.480p.WEB-DL.mkv", "application/octet-stream", "video"),
        ("clip.mkv", "application/x-matroska", "video"),
        ("clip.mkv", "", "video"),
        ("clip.MKV", "application/octet-stream", "video"),
        ("clip.ts", "application/octet-stream", "video"),
        ("song.flac", "application/octet-stream", "audio"),
        ("track.mka", "", "audio"),
        ("photo.webp", "application/octet-stream", "image"),
        # No usable extension, so the MIME type decides.
        ("noext", "video/mp4", "video"),
        ("noext", "audio/mpeg", "audio"),
        ("noext", "image/png", "image"),
        ("vector.svg", "image/svg+xml", "other"),
        ("noext", "image/svg+xml; charset=utf-8", "other"),
        ("noext", "image/x-svg+xml", "other"),
        ("noext", "video/foo+xml", "other"),
        ("noext", "audio/foo+xml", "other"),
        ("doc.pdf", "application/pdf", "other"),
        ("archive.zip", "application/zip", "other"),
        ("noext", "application/octet-stream", "other"),
        # A dot that is not an extension must not be read as one.
        ("../etc/passwd", "application/octet-stream", "other"),
        ("file.", "application/octet-stream", "other"),
        ("a.b/c", "application/octet-stream", "other"),
    ],
)
def test_classify_media(file_name, mime_type, expected):
    assert render_template.classify_media(file_name, mime_type) == expected


async def test_octet_stream_mkv_still_gets_the_player():
    """Most real MKV traffic arrives labelled octet-stream."""
    page = await render_template.render_media_page(
        "Fear.Street.1994.480p.WEB-DL.mkv",
        URL_WITH_AMPERSAND,
        mime_type="application/octet-stream",
    )

    assert '<movi-player id="player"' in page
    assert 'class="non-media"' not in page
    assert _config_blob(page)["isVideo"] is True


async def test_non_media_copy_does_not_claim_the_browser_cannot_play_it():
    page = await render_template.render_media_page(
        "doc.pdf", "https://example.invalid/f/abc/doc.pdf", mime_type="application/pdf"
    )

    assert "can&#x27;t be played in the browser" not in page
    assert "nothing to play" in page


async def test_assets_are_served_locally_not_from_the_cdn():
    page = await render_template.render_media_page("clip.mp4", URL_WITH_AMPERSAND, mime_type="video/mp4")

    assert "/assets/player.css" in page
    assert "/assets/player.js" in page
    assert "cdn.jsdelivr.net/gh/Tj-Bots/FileToLink@" not in page


async def test_asset_urls_are_fingerprinted():
    """The assets are cached immutably, so their URL must change with content."""
    page = await render_template.render_media_page("clip.mp4", URL_WITH_AMPERSAND, mime_type="video/mp4")

    version = render_template.ASSET_VERSION
    assert version
    assert len(version) == 12
    assert f'/assets/player.css?v={version}' in page
    assert f'/assets/player.js?v={version}' in page


async def test_unknown_template_variable_fails_loudly():
    """undefined_behavior="strict" must raise, not render an empty slot."""
    with pytest.raises(minijinja.TemplateError):
        render_template.template_env.render_template("req.html", file_name="x")


def _run_player_js(body: str, *, config: dict | None = None, user_agent: str = "Mozilla/5.0 (Windows NT 10.0)"):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")

    cfg = config or {
        "src": "https://example.invalid/f/abc123/clip.mp4?disposition=inline",
        "mimeType": "video/mp4",
        "fileName": "clip.mp4",
        "isVideo": True,
        "isAudio": False,
    }
    harness = f"""
const fs = require("node:fs");
const vm = require("node:vm");
const noop = () => {{}};
const makeEl = (text = "") => {{
  const listeners = {{}};
  const span = {{ textContent: text }};
  return {{
    span,
    listeners,
    attrs: {{}},
    classList: {{ add: noop, remove: noop }},
    querySelector: (s) => (s === "span" ? span : null),
    querySelectorAll: () => [],
    setAttribute(k, v) {{ this.attrs[k] = v; }},
    getAttribute(k) {{ return this.attrs[k] ?? null; }},
    removeAttribute(k) {{ delete this.attrs[k]; }},
    addEventListener(ev, fn) {{ listeners[ev] = fn; }},
    remove: noop,
  }};
}};
const timers = new Map();
let nextTimerId = 1;
const el = makeEl();
let links = [];
const byId = {{}};
const context = {{
  URL,
  console,
  setTimeout: (fn) => {{ const id = nextTimerId++; timers.set(id, fn); return id; }},
  clearTimeout: (id) => timers.delete(id),
  navigator: {{
    userAgent: {json.dumps(user_agent)},
    maxTouchPoints: {"5" if "Android" in user_agent else "0"},
    clipboard: {{ writeText: () => Promise.resolve() }},
  }},
  customElements: {{ get: () => true, whenDefined: () => Promise.resolve() }},
  window: {{
    __CINEMA_CONFIG__: {json.dumps(cfg)},
    location: {{ href: "https://example.invalid/watch/abc123" }},
    matchMedia: () => ({{ matches: false, addEventListener: noop }}),
  }},
  document: {{
    title: {json.dumps(cfg["fileName"])},
    documentElement: el,
    getElementById: (id) => byId[id] || el,
    querySelectorAll: (sel) => (sel === ".player-link[data-player]" ? links : []),
    addEventListener: noop,
    removeEventListener: noop,
  }},
}};
const run = () => vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), context);
(async () => {{
{body}
}})();
"""
    res = subprocess.run(
        [node, "-e", harness, str(TEMPLATE_DIR / "player.js")],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout)


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _css_block(css: str, header: str) -> str:
    """Return the body of the first CSS block matching header."""
    pattern = re.escape(header) + r"\s*\{"
    match = re.search(pattern, css)
    assert match, f"missing CSS block: {header}"
    depth = 1
    idx = match.end()
    while idx < len(css) and depth > 0:
        if css[idx] == "{":
            depth += 1
        elif css[idx] == "}":
            depth -= 1
        idx += 1
    assert depth == 0, f"unclosed CSS block: {header}"
    return css[match.end() : idx - 1]


def _css_blocks(css: str, selector: str) -> list[tuple[int, str]]:
    pattern = re.escape(selector) + r"\s*\{([^{}]*)\}"
    return [(m.start(), m.group(1)) for m in re.finditer(pattern, css)]


async def test_a_dead_fallback_page_costs_one_telegram_lookup(monkeypatch):
    """Regression: every visit to a dead /w/ link asked Telegram again."""
    from Thunder.server import stream_routes

    lookups = []

    async def missing(message_id, _tag):
        lookups.append(message_id)
        raise InvalidHash("Message not found")

    monkeypatch.setattr(stream_routes, "render_fallback_page", missing)
    request = cast(web.Request, SimpleNamespace(match_info={"token": "77-deadbeef"}))
    for _ in range(3):
        with pytest.raises(web.HTTPNotFound):
            await stream_routes.media_preview_page(request)
    assert lookups == [77]
