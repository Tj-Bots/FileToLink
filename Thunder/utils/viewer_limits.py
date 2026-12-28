"""How many streams one person may hold, so a single downloader cannot take every slot.

People are told apart by IP address, kept in memory only while they are connected.
"""

import asyncio
import ipaddress
import os
from collections import Counter

from aiohttp import web

from Thunder.bot import work_loads
from Thunder.vars import Var

DOWNLOADS_WHEN_FREE = 16
DOWNLOADS_WHEN_BUSY = 6
# The player reads two ranges at once, and a seek opens a new one before the old one closes.
WATCH_STREAMS = 4
# Busy once this share of all slots is taken.
BUSY_SHARE = 0.5
# A refused stream first waits this long for one of the person's own streams to end.
WAIT_SECONDS = 3.0
POLL_SECONDS = 0.1
SLOTS_PER_CLIENT = 8

_ON_HEROKU = bool(os.getenv("DYNO"))
# (address, watching) -> open streams
_open: Counter[tuple[str, bool]] = Counter()


def viewer_address(request: web.Request) -> str | None:
    """The viewer's IP, or None when it cannot be known (then nothing is limited)."""
    forwarded = request.headers.getall("X-Forwarded-For", [])
    # The nearest proxy appends the address it saw; anything before that can be forged.
    nearest = forwarded[-1].rsplit(",", 1)[-1].strip() if forwarded else ""
    try:
        peer = ipaddress.ip_address(request.remote or "")
        behind_proxy = _ON_HEROKU or peer.is_private or peer.is_loopback
        address = ipaddress.ip_address(nearest) if behind_proxy else peer
    except ValueError:
        return None
    if address.version == 6:
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        # One home usually owns a whole /64.
        return str(ipaddress.ip_network((address, 64), strict=False).network_address)
    return str(address)


def is_busy() -> bool:
    slots = SLOTS_PER_CLIENT * len(work_loads)
    if Var.MAX_CONCURRENT_STREAMS_TOTAL > 0:
        slots = min(slots, Var.MAX_CONCURRENT_STREAMS_TOTAL)
    return sum(work_loads.values()) >= BUSY_SHARE * slots


def limit_for(watching: bool) -> int:
    if watching:
        return WATCH_STREAMS
    return DOWNLOADS_WHEN_BUSY if is_busy() else DOWNLOADS_WHEN_FREE


async def acquire(request: web.Request, watching: bool) -> tuple[str, bool] | None:
    """Count one more stream for this person; raises ViewerLimitReached when they have enough."""
    address = viewer_address(request)
    if address is None:
        return None
    key = (address, watching)
    give_up = asyncio.get_running_loop().time() + WAIT_SECONDS
    while _open[key] >= (limit := limit_for(watching)):
        if asyncio.get_running_loop().time() >= give_up:
            raise ViewerLimitReached(limit)
        await asyncio.sleep(POLL_SECONDS)
    _open[key] += 1
    return key


def release(key: tuple[str, bool] | None) -> None:
    if key is None:
        return
    _open[key] -= 1
    if _open[key] <= 0:
        del _open[key]


def viewer_counts() -> tuple[int, int]:
    """(people connected, streams held by the one with the most)."""
    totals: Counter[str] = Counter()
    for (address, _), count in _open.items():
        if count > 0:
            totals[address] += count
    return len(totals), max(totals.values(), default=0)


class ViewerLimitReached(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(limit)
        self.limit = limit
