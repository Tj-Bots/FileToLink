"""Per-person stream limits: who counts as one person, how many streams they get, and release."""

import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from multidict import CIMultiDict

from Thunder.bot import work_loads
from Thunder.server import stream_routes as sr
from Thunder.utils import viewer_limits as vl
from Thunder.vars import Var


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(vl, "_open", vl.Counter())
    monkeypatch.setattr(vl, "WAIT_SECONDS", 0.2)
    monkeypatch.setattr(vl, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(Var, "MAX_CONCURRENT_STREAMS_TOTAL", 54)
    work_loads.clear()
    work_loads.update(dict.fromkeys(range(9), 0))
    yield
    work_loads.clear()


class _Transport:
    def __init__(self, ip):
        self.ip = ip

    def get_extra_info(self, name, default=None):
        return (self.ip, 1) if name == "peername" else default


def request(forwarded=(), peer="10.0.0.1"):
    return make_mocked_request(
        "GET", "/", headers=CIMultiDict([("X-Forwarded-For", v) for v in forwarded]), transport=_Transport(peer))


@pytest.mark.parametrize(("forwarded", "peer", "expected"), [
    (["203.0.113.9"], "10.0.0.1", "203.0.113.9"),
    (["1.1.1.1, 8.8.8.8"], "10.0.0.1", "8.8.8.8"),
    (["1.1.1.1", "8.8.4.4"], "127.0.0.1", "8.8.4.4"),
    (["1.1.1.1"], "8.8.8.8", "8.8.8.8"),
    ([], "8.8.8.8", "8.8.8.8"),
    ([], "10.0.0.1", None),
    (["junk"], "10.0.0.1", None),
    (["2a02:ed0:1:2:3:4:5:6"], "10.0.0.1", "2a02:ed0:1:2::"),
    (["::ffff:8.8.8.8"], "10.0.0.1", "8.8.8.8"),
])
def test_viewer_address(forwarded, peer, expected):
    assert vl.viewer_address(request(forwarded, peer)) == expected


async def test_limits_follow_the_load_and_are_separate_per_kind():
    mine, other = request(["8.8.8.8"]), request(["9.9.9.9"])
    keys = [await vl.acquire(mine, False) for _ in range(16)]
    with pytest.raises(vl.ViewerLimitReached):
        await vl.acquire(mine, False)
    keys += [await vl.acquire(mine, True) for _ in range(4)]
    with pytest.raises(vl.ViewerLimitReached):
        await vl.acquire(mine, True)

    work_loads[0] = 26
    assert vl.limit_for(False) == 16
    work_loads[0] = 27
    keys += [await vl.acquire(other, False) for _ in range(6)]
    with pytest.raises(vl.ViewerLimitReached) as error:
        await vl.acquire(other, False)
    assert error.value.limit == 6
    assert vl.viewer_counts() == (2, 20)

    for key in keys:
        vl.release(key)
    assert vl.viewer_counts() == (0, 0)
    assert not vl._open


async def test_waits_for_an_ending_stream_instead_of_refusing():
    seek = request(["8.8.8.8"])
    keys = [await vl.acquire(seek, True) for _ in range(4)]
    waiting = asyncio.create_task(vl.acquire(seek, True))
    await asyncio.sleep(0.05)
    assert not waiting.done()
    vl.release(keys[0])
    assert await waiting == ("8.8.8.8", True)


async def test_unknown_address_is_never_limited():
    assert [await vl.acquire(request(), False) for _ in range(40)] == [None] * 40


async def until_streams(count):
    async with asyncio.timeout(5):
        while sum(work_loads.values()) < count:  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def test_route_refuses_only_the_extra_stream_and_frees_slots(monkeypatch):
    hold = asyncio.Event()
    monkeypatch.setattr(sr, "get_streamer", lambda cid: object())

    async def handler(req):
        async def serve(lease, deadline):
            await hold.wait()
            return web.Response(text="ok")
        return await sr._deliver_media(req, "test", serve, 1, req.query["d"])

    app = web.Application()
    app.router.add_get("/f", handler)
    async with TestClient(TestServer(app)) as client:
        def get(ip, kind, method="GET"):
            return client.request(method, f"/f?d={kind}", headers={"X-Forwarded-For": ip})

        held = [asyncio.create_task(get("8.8.8.8", "attachment")) for _ in range(16)]
        await until_streams(16)
        refused = await get("8.8.8.8", "attachment")
        assert refused.status == 429
        assert refused.headers["Retry-After"] == "2"
        held += [asyncio.create_task(get(*a)) for a in (
            ("8.8.8.8", "inline"), ("9.9.9.9", "attachment"), ("8.8.8.8", "attachment", "HEAD"))]
        await until_streams(19)
        hold.set()
        assert {r.status for r in await asyncio.gather(*held)} == {200}
    assert not vl._open
    assert set(work_loads.values()) == {0}
