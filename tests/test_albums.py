"""Album mode: sessions, the stored album, its pages and file routes."""
import datetime
import re
from types import SimpleNamespace

import pytest
from test_user_links import FakeCollection

from Thunder.server import stream_routes
from Thunder.utils import albums, render_template, user_links
from Thunder.utils.database import db

FILES = [
    {"public_hash": "h1", "file_name": "Episode.01.mkv", "file_size": 100, "mime_type": "video/x-matroska"},
    {"public_hash": "h2", "file_name": "notes.pdf", "file_size": 20, "mime_type": "application/pdf"},
    {"public_hash": "h3", "file_name": "Episode.02.mkv", "file_size": 300, "mime_type": "video/x-matroska"},
]


@pytest.fixture
def fake_db(monkeypatch):
    links, settings = FakeCollection(), FakeCollection()
    monkeypatch.setattr(db, "links_col", links, raising=False)
    monkeypatch.setattr(db, "settings_col", settings, raising=False)
    albums._sessions.clear()
    return links


def test_files_keep_the_order_they_were_sent_in():
    session = albums.Session(1)
    for message_id, record in [(30, FILES[2]), (10, FILES[0]), (20, FILES[1])]:
        session.items[message_id] = albums.item_from_record(record)
    assert [i["file_name"] for i in session.ordered()] == ["Episode.01.mkv", "notes.pdf", "Episode.02.mkv"]


def test_an_album_is_full_at_the_batch_limit(monkeypatch):
    monkeypatch.setattr(albums.Var, "MAX_BATCH_FILES", 2)
    session = albums.Session(1)
    session.items[1] = albums.item_from_record(FILES[0])
    assert not session.full()
    session.pending = 1
    assert session.full(), "files still being stored count against the limit"


def test_a_quiet_session_is_dropped(monkeypatch):
    albums.start(5)
    assert albums.get(5) is not None
    monkeypatch.setattr(albums.time, "monotonic", lambda: 10**9)
    assert albums.get(5) is None


def test_the_default_title_comes_from_the_first_file():
    items = [albums.item_from_record(f) for f in FILES]
    assert albums.default_title(items) == "Episode.01 (+2)"
    assert albums.default_title(items[:1]) == "Episode.01"
    assert albums.clean_title("My `trip`\n pics") == "My 'trip' pics"


async def test_done_waits_for_files_that_are_still_arriving():
    session = albums.Session(1)
    session.pending = 1

    async def finish_later():
        import asyncio
        await asyncio.sleep(0.1)
        session.items[1] = albums.item_from_record(FILES[0])
        session.pending = 0

    import asyncio
    task = asyncio.ensure_future(finish_later())
    await albums.wait_idle(session, timeout=5)
    await task
    assert len(session.ordered()) == 1


async def test_an_album_is_one_listed_link_with_a_lifetime(fake_db):
    items = [albums.item_from_record(f) for f in FILES]
    settings = await user_links.get_settings(7)
    doc = await user_links.create_album(7, "Season 1", items, settings)

    assert user_links.is_album(doc)
    assert doc["file_size"] == 420
    assert doc["ttl"] == "24h"
    assert doc["expires_at"] is not None
    listed, total = await user_links.list_links(7, 0, 10)
    assert total == 1
    assert listed[0]["code"] == doc["code"]
    found, state = await user_links.resolve(doc["code"])
    assert state == "ok"
    assert len(found["items"]) == 3

    assert await user_links.revoke(7, doc["code"])
    assert (await user_links.resolve(doc["code"]))[1] == "revoked"


async def test_an_expired_album_is_gone(fake_db, monkeypatch):
    doc = await user_links.create_album(7, "t", [albums.item_from_record(FILES[0])], await user_links.get_settings(7))
    later = user_links._now() + datetime.timedelta(days=2)
    monkeypatch.setattr(user_links, "_now", lambda: later)
    page, gone = await stream_routes._album_doc(doc["code"])
    assert page is None
    assert gone.status == 410


async def test_an_album_code_is_not_a_single_file_link(fake_db):
    doc = await user_links.create_album(7, "t", [albums.item_from_record(FILES[0])], await user_links.get_settings(7))
    _, _, gone = await stream_routes._personal_file(doc["code"])
    assert gone is not None
    assert gone.status == 404


def test_next_and_previous_skip_files_that_cannot_play():
    items = [albums.item_from_record(f) for f in FILES]          # video, pdf, video
    assert stream_routes._neighbour(items, 0, +1) == 2
    assert stream_routes._neighbour(items, 2, -1) == 0
    assert stream_routes._neighbour(items, 2, +1) is None
    assert stream_routes._neighbour(items, 0, -1) is None


def _request(code, index):
    return SimpleNamespace(match_info={"code": code, "idx": str(index), "name": "x"})


async def test_a_bad_index_is_not_found(fake_db, monkeypatch):
    doc = await user_links.create_album(7, "t", [albums.item_from_record(FILES[0])], await user_links.get_settings(7))

    async def by_hash(h, raise_on_error=False):
        return dict(FILES[0], canonical_message_id=1)

    monkeypatch.setattr(stream_routes, "get_file_by_hash", by_hash)
    for index in (-1, 1, 99):
        *_, gone = await stream_routes._album_item(_request(doc["code"], index))
        assert gone is not None
        assert gone.status == 404
    album, index, record, gone = await stream_routes._album_item(_request(doc["code"], 0))
    assert gone is None
    assert index == 0
    assert record["public_hash"] == "h1"


async def test_the_album_page_lists_every_file_and_escapes_names():
    items = [
        {"index": 1, "name": "<b>x</b>.mkv", "size": "1 KB", "kind": "video",
         "download_url": "/a/c/0/x.mkv", "watch_url": "/watch/a/c/0/x.mkv"},
        {"index": 2, "name": "notes.pdf", "size": "2 KB", "kind": "other",
         "download_url": "/a/c/1/notes.pdf", "watch_url": None},
    ]
    page = await render_template.render_album_page("Trip", items, total_size=3072, expires=None)

    assert page.count('class="album-item"') == 2
    assert "<b>x</b>" not in page, "file names must be escaped"
    assert "watch&#x2f;a&#x2f;c&#x2f;0&#x2f;x.mkv" in page or "/watch/a/c/0/x.mkv" in page
    assert page.count("icon-btn--main") == 1, "only the playable file gets a Watch button"


async def test_a_watch_page_inside_an_album_has_the_bar_and_the_next_url():
    album = {"title": "Trip", "url": "/a/c", "index": 1, "total": 3,
             "prev_url": None, "next_url": "/watch/a/c/2/b.mkv"}
    page = await render_template.render_media_page(
        "a.mkv", "https://example.invalid/a/c/0/a.mkv?disposition=inline", mime_type="video/x-matroska", album=album)

    assert 'class="album-bar"' in page
    assert "1 / 3" in page
    assert 'id="albumNext"' in page
    assert "album-step--prev" not in page
    assert re.search(r'"nextUrl": "[^"]*b\.mkv"', page)

    plain = await render_template.render_media_page("a.mkv", "https://example.invalid/a.mkv",
                                                    mime_type="video/x-matroska")
    assert "album-bar" not in plain
    assert '"nextUrl": null' in plain


def test_done_and_cancel_live_on_the_reply_keyboard_not_on_the_message():
    text, markup = albums.status_view(albums.Session(1))
    assert markup is None
    assert "✅" in text
    labels = [b.text for row in albums.keyboard().keyboard for b in row]
    assert labels == [albums.DONE_TEXT, albums.CANCEL_TEXT]
