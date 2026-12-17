"""/batch: send several files, press Done, get one album link.

Files sent while a session is open are handled in stream.py (it owns the
storage code); this plugin starts and ends sessions and takes the album's name.
"""

import asyncio
import time

from pyrogram import Client, filters
from pyrogram.errors import FloodWait
from pyrogram.types import CallbackQuery, Message, ReplyKeyboardRemove

from Thunder.bot import StreamBot
from Thunder.utils import albums, user_links
from Thunder.utils.bot_i18n import tr
from Thunder.utils.bot_utils import _build_links, log_newusr
from Thunder.utils.decorators import check_banned
from Thunder.utils.force_channel import force_channel_check
from Thunder.utils.logger import logger
from Thunder.vars import Var


async def _send_status(msg: Message, session: albums.Session) -> None:
    text, _ = albums.status_view(session)
    try:
        session.status_msg = await msg.reply_text(text, reply_markup=albums.keyboard(), quote=True,
                                                  disable_web_page_preview=True)
    except FloodWait as e:
        await asyncio.sleep(e.value)
        session.status_msg = await msg.reply_text(text, reply_markup=albums.keyboard(), quote=True,
                                                  disable_web_page_preview=True)


@StreamBot.on_message(filters.command("batch") & filters.private)
async def batch_command(bot: Client, msg: Message):
    if not msg.from_user or not await check_banned(bot, msg) or not await force_channel_check(bot, msg):
        return
    await log_newusr(bot, msg.from_user.id, msg.from_user.first_name or "")
    session = albums.get(msg.from_user.id)
    if session is None:
        session = albums.start(msg.from_user.id)
    session.touched = time.monotonic()
    await _send_status(msg, session)   # an open album just gets its counter shown again


_BUTTONS = {albums.DONE_TEXT, albums.CANCEL_TEXT}


def _naming(_, __, msg: Message) -> bool:
    return bool(msg.from_user and msg.text and not msg.text.startswith("/") and msg.text not in _BUTTONS
                and albums.get(msg.from_user.id))


def _is_button(_, __, msg: Message) -> bool:
    return bool(msg.from_user and msg.text in _BUTTONS)


async def drop_keyboard(client: Client, chat_id: int) -> None:
    """Close the reply keyboard. Telegram needs a message to carry that, so it is sent and deleted at once.
    Called even when no album is open: the app can keep showing a keyboard that no longer exists."""
    try:
        gone = await client.send_message(chat_id, "✔️", reply_markup=ReplyKeyboardRemove())
        await gone.delete()
    except FloodWait as e:
        await asyncio.sleep(e.value)
    except Exception as e:
        logger.debug(f"Could not close the album keyboard: {e}")


async def _tidy(msg: Message) -> None:
    try:
        await msg.delete()
    except Exception:
        pass


@StreamBot.on_message(filters.private & filters.text & filters.create(_is_button), group=-4)
async def keyboard_buttons(client: Client, msg: Message):
    """✅ Done / ✖️ Cancel from the reply keyboard. The tapped text is removed right away."""
    user = msg.from_user
    await _tidy(msg)
    session = albums.get(user.id)
    if session is None:                      # a leftover keyboard: just close it
        await drop_keyboard(client, msg.chat.id)
    elif msg.text == albums.CANCEL_TEXT:
        albums.cancel(user.id)
        await drop_keyboard(client, msg.chat.id)
        await _show(client, session, msg.chat.id, tr("en", "album_cancelled"), None)
    else:
        await _finish(client, user, session, msg.chat.id)
    msg.stop_propagation()


async def _show(client: Client, session: albums.Session, chat_id: int, text: str, markup) -> None:
    """Write into the album's status message, or send a new one if it is gone."""
    try:
        if session.status_msg is None:
            raise ValueError("no status message")
        await session.status_msg.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        try:
            await client.send_message(chat_id, text, reply_markup=markup, disable_web_page_preview=True)
        except Exception as e:
            logger.warning(f"Could not show the album status: {e}")


async def _finish(client: Client, user, session: albums.Session, chat_id: int) -> None:
    """Build the album from what was sent. Shows a 'creating' state, then the finished link."""
    if not session.items and session.pending == 0:
        await client.send_message(chat_id, tr("en", "album_empty"))
        return
    await _show(client, session, chat_id, tr("en", "album_creating", n=session.count), None)
    await albums.wait_idle(session)
    items = session.ordered()
    if not items:
        await _show(client, session, chat_id, tr("en", "album_skip"), None)
        return
    settings = await user_links.get_settings(user.id)
    title = session.title or albums.default_title(items)
    doc = await user_links.create_album(user.id, title, items, settings)
    albums.cancel(user.id)
    await drop_keyboard(client, chat_id)
    links = await _build_links(download_path=f"/a/{doc['code']}", stream_path=f"/a/{doc['code']}",
                               media_name=title, media_size="", shortener=False)
    text, markup = albums.ready_view(doc, links["stream_link"])
    await _show(client, session, chat_id, text, markup)
    await _log_album(client, user, doc, links["stream_link"])


@StreamBot.on_message(filters.private & filters.text & filters.create(_naming), group=-3)
async def name_album(bot: Client, msg: Message):
    """A plain text message while an album is open names it."""
    session = albums.get(msg.from_user.id)
    if session is None:
        return
    session.title = albums.clean_title(msg.text) or None
    session.touched = time.monotonic()
    await albums.refresh_status(session, force=True)
    msg.stop_propagation()


async def _log_album(client: Client, user, doc: dict, url: str) -> None:
    """Tell the storage channel, like single links do, with how long the link lasts."""
    try:
        name = (user.first_name or user.username or "User").replace("[", "").replace("]", "")
        text = (
            f"> 👤 **Source:** [{name}](tg://user?id={user.id})\n"
            f"> 🆔 **ID:** `{user.id}`\n"
            f"> 📁 **Album:** `{doc['file_name']}` · {len(doc['items'])} files\n"
            f"> ⏳ **Valid for:** `{albums.validity(doc)}`\n\n"
            f"🖥️ **Open:**\n> {url}"
        )
        await client.send_message(Var.BIN_CHANNEL, text, disable_web_page_preview=True)
    except Exception as e:
        logger.warning(f"Could not log album {doc.get('code')}: {e}")


@StreamBot.on_callback_query(filters.regex(r"^ab:"), group=-1)
async def album_callback(client: Client, cq: CallbackQuery):
    """Buttons on messages from before the keyboard existed still work."""
    try:
        user = cq.from_user
        session = albums.get(user.id)
        action = cq.data.split(":")[1] if ":" in cq.data else ""
        await cq.answer()
        if session is None:
            await drop_keyboard(client, cq.message.chat.id)
            await cq.message.edit_text(tr("en", "album_gone"))
        elif action == "cancel":
            albums.cancel(user.id)
            await drop_keyboard(client, cq.message.chat.id)
            await _show(client, session, cq.message.chat.id, tr("en", "album_cancelled"), None)
        elif action == "done":
            await _finish(client, user, session, cq.message.chat.id)
    except Exception as e:
        logger.error(f"Album callback error: {e}", exc_info=True)
    cq.stop_propagation()
