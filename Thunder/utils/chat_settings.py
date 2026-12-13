"""Settings per group and channel.

The bot cannot list the chats it is in, so it remembers them as it meets them:
when it is added, when someone uses /link or /settings in a group, when a file
is posted in a channel. A chat shows up in a user's /settings only if both the
user and the bot are administrators there; that is checked again, with
Telegram, every time the list is opened and every time a value is changed.
"""

import asyncio
import datetime
import time
from typing import Any, Dict, List, Optional

from pyrogram.enums import ChatMemberStatus, ChatType
from pyrogram.errors import FloodWait

from Thunder.utils.database import db
from Thunder.utils.logger import logger
from Thunder.utils.user_links import TTL_CHOICES

KINDS = ("group", "channel")
_ADMIN = (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
MAX_CHECKED = 60          # chats looked at per list, so a huge bot cannot stall one tap
CONCURRENCY = 8
_REMEMBER_EVERY = 3600    # seconds between database writes for the same chat
_BOT_ADMIN_FOR = 120      # seconds a "the bot is an admin there" answer is reused

_seen: Dict[int, float] = {}
_bot_admin: Dict[int, tuple] = {}


def kind_of(chat_type) -> Optional[str]:
    if chat_type in (ChatType.GROUP, ChatType.SUPERGROUP):
        return "group"
    if chat_type == ChatType.CHANNEL:
        return "channel"
    return None


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


async def remember_chat(chat, force: bool = False) -> None:
    """Note that the bot is in this chat. Cheap to call on every message."""
    kind = kind_of(getattr(chat, "type", None))
    if not kind:
        return
    moment = time.monotonic()
    if not force and moment - _seen.get(chat.id, float("-inf")) < _REMEMBER_EVERY:
        return
    _seen[chat.id] = moment
    try:
        await db.chats_col.update_one(
            {"chat_id": chat.id},
            {"$set": {"type": kind, "title": chat.title or "", "seen_at": _now()},
             "$setOnInsert": {"added_at": _now(), "link_ttl": None, "owner_id": None}},
            upsert=True,
        )
    except Exception as e:
        _seen.pop(chat.id, None)
        logger.warning(f"Could not remember chat {chat.id}: {e}")


async def forget_chat(chat_id: int) -> None:
    _seen.pop(chat_id, None)
    _bot_admin.pop(chat_id, None)
    try:
        await db.chats_col.delete_one({"chat_id": chat_id})
    except Exception as e:
        logger.warning(f"Could not forget chat {chat_id}: {e}")


async def get_chat(chat_id: int) -> Optional[Dict[str, Any]]:
    try:
        return await db.chats_col.find_one({"chat_id": chat_id})
    except Exception as e:
        logger.warning(f"Could not read chat {chat_id}: {e}")
        return None


async def chat_ttl(chat_id: int) -> Optional[str]:
    """The chat's own link lifetime, or None when nobody set one."""
    doc = await get_chat(chat_id)
    ttl = (doc or {}).get("link_ttl")
    return ttl if ttl in TTL_CHOICES else None


async def set_chat_ttl(chat_id: int, ttl: Optional[str], owner_id: int) -> bool:
    if ttl is not None and ttl not in TTL_CHOICES:
        return False
    result = await db.chats_col.update_one(
        {"chat_id": chat_id},
        {"$set": {"link_ttl": ttl, "owner_id": owner_id if ttl else None}},
    )
    return result.modified_count > 0 or await get_chat(chat_id) is not None


async def _is_admin_of(client, chat_id: int, user_id: int) -> bool:
    for _ in range(2):
        try:
            member = await client.get_chat_member(chat_id, user_id)
            return getattr(member, "status", None) in _ADMIN
        except FloodWait as e:
            await asyncio.sleep(min(e.value, 5))
        except Exception:
            return False
    return False


async def bot_is_admin(client, chat_id: int) -> bool:
    cached = _bot_admin.get(chat_id)
    if cached and time.monotonic() - cached[0] < _BOT_ADMIN_FOR:
        return cached[1]
    ok = await _is_admin_of(client, chat_id, client.me.id)
    _bot_admin[chat_id] = (time.monotonic(), ok)
    return ok


async def both_admins(client, chat_id: int, user_id: int) -> bool:
    return await bot_is_admin(client, chat_id) and await _is_admin_of(client, chat_id, user_id)


async def administered(client, user_id: int, kind: str) -> List[Dict[str, Any]]:
    """Chats of this kind where the bot and the user are both administrators."""
    if kind not in KINDS:
        return []
    try:
        docs = [d async for d in db.chats_col.find({"type": kind}).sort("title", 1).limit(MAX_CHECKED)]
    except Exception as e:
        logger.warning(f"Could not list {kind} chats: {e}")
        return []
    gate = asyncio.Semaphore(CONCURRENCY)

    async def check(doc):
        async with gate:
            return doc if await both_admins(client, doc["chat_id"], user_id) else None

    return [d for d in await asyncio.gather(*(check(d) for d in docs)) if d]
