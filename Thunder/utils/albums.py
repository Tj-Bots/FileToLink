"""Album mode: /batch collects several files and answers with one link.

A session lives in memory while the user is sending files (it is dropped after
half an hour of silence, or on restart). Each file is stored the usual way
(the shared canonical copy in the storage channel); the finished album is one
record in the links collection, so it expires, lists, extends and revokes like
any other personal link.
"""

import asyncio
import time
from typing import Any

from pyrogram.enums import ButtonStyle
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from Thunder.utils.bot_i18n import tr
from Thunder.utils.human_readable import humanbytes
from Thunder.vars import Var

SESSION_TTL = 1800        # seconds of silence before an unfinished album is dropped
WAIT_FOR_FILES = 45       # seconds Done waits for files still being stored
EDIT_EVERY = 1.5          # seconds between counter updates, to stay clear of flood limits
MAX_TITLE = 80

B = InlineKeyboardButton

DONE_TEXT = "✅ Done"          # the reply-keyboard buttons; their text is what arrives as a message
CANCEL_TEXT = "✖️ Cancel"


def keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup([[KeyboardButton(DONE_TEXT), KeyboardButton(CANCEL_TEXT)]], resize_keyboard=True,
                               is_persistent=True)


class Session:
    def __init__(self, user_id: int, status_msg: Any = None):
        self.user_id = user_id
        self.status_msg = status_msg
        self.items: dict[int, dict[str, Any]] = {}   # message id -> file, so order survives parallel uploads
        self.pending = 0
        self.title: str | None = None
        self.touched = time.monotonic()
        self._last_edit = 0.0

    @property
    def count(self) -> int:
        return len(self.items) + self.pending

    def full(self) -> bool:
        return self.count >= Var.MAX_BATCH_FILES

    def ordered(self) -> list[dict[str, Any]]:
        return [self.items[k] for k in sorted(self.items)]


_sessions: dict[int, Session] = {}


def get(user_id: int) -> Session | None:
    session = _sessions.get(user_id)
    if session and time.monotonic() - session.touched > SESSION_TTL:
        _sessions.pop(user_id, None)
        return None
    return session


def start(user_id: int, status_msg: Any = None) -> Session:
    session = Session(user_id, status_msg)
    _sessions[user_id] = session
    return session


def cancel(user_id: int) -> None:
    _sessions.pop(user_id, None)


def clean_title(text: str) -> str:
    """A name the user typed, made safe to show inside Markdown code."""
    text = " ".join(text.replace("`", "'").split())
    return text[:MAX_TITLE]


def item_from_record(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "public_hash": record["public_hash"],
        "file_name": str(record.get("file_name") or "file"),
        "file_size": int(record.get("file_size") or 0),
        "mime_type": record.get("mime_type") or "application/octet-stream",
    }


def default_title(items: list[dict[str, Any]]) -> str:
    first = items[0]["file_name"].rsplit(".", 1)[0] if items else "Album"
    first = clean_title(first) or "Album"
    return first if len(items) == 1 else f"{first} (+{len(items) - 1})"


async def wait_idle(session: Session, timeout: float = WAIT_FOR_FILES) -> None:  # noqa: ASYNC109
    """Let files that are still being stored finish before the album is built."""
    deadline = time.monotonic() + timeout
    while session.pending > 0 and time.monotonic() < deadline:  # noqa: ASYNC110
        await asyncio.sleep(0.4)


def status_view(session: Session):
    """The counter text. The Done / Cancel buttons live on the reply keyboard, not on this message."""
    title = session.title or tr("en", "album_untitled")
    return tr("en", "album_status", n=session.count, max=Var.MAX_BATCH_FILES, title=title), None


async def refresh_status(session: Session, force: bool = False) -> None:
    """Update the counter message, at most every EDIT_EVERY seconds."""
    if session.status_msg is None:
        return
    now = time.monotonic()
    if not force and now - session._last_edit < EDIT_EVERY:
        return
    session._last_edit = now
    try:
        text, _ = status_view(session)
        await session.status_msg.edit_text(text, disable_web_page_preview=True)
    except Exception:
        pass  # an unchanged text, a deleted message or a flood wait must not break an upload


def validity(doc: dict[str, Any]) -> str:
    expires_at, ttl = doc.get("expires_at"), doc.get("ttl")
    if expires_at and ttl:
        return tr("en", "v_until", ttl=tr("en", f"ttl_{ttl}"), when=expires_at.strftime("%d.%m.%Y %H:%M"))
    return tr("en", "v_forever")


def ready_view(doc: dict[str, Any], url: str):
    text = tr("en", "album_ready", title=doc["file_name"].replace("`", "'"), n=len(doc.get("items") or []),
              size=humanbytes(doc.get("file_size") or 0), validity=validity(doc), url=url)
    return text, InlineKeyboardMarkup([
        [B(tr("en", "b_open_album"), url=url, style=ButtonStyle.SUCCESS)],
        [B(tr("en", "b_revoke"), callback_data=f"ml:d:{doc['code']}:0", style=ButtonStyle.DANGER)],
    ])
