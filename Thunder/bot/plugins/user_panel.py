"""User panels: /settings and /mylinks, in the user's language.

One short screen at a time: a heading and a line or two, with buttons doing
the work. Callbacks register in group -1 so they run before callbacks.py's
catch-all, and every query is scoped to the user who pressed the button.
"""

import asyncio
import datetime
import math

from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle, ChatMemberStatus
from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.types import (CallbackQuery, InlineKeyboardButton,
                            InlineKeyboardMarkup, Message)

from Thunder.bot import StreamBot
from Thunder.utils import chat_settings, user_links
from Thunder.utils.bot_i18n import tr
from Thunder.utils.bot_utils import _build_links, back_button, close_button, log_newusr
from Thunder.utils.database import db
from Thunder.utils.decorators import check_banned
from Thunder.utils.human_readable import humanbytes
from Thunder.utils.logger import logger

PER_PAGE = 8
B = InlineKeyboardButton


# ------------------------------------------------------------------ helpers

async def _send(msg: Message, text: str, markup: InlineKeyboardMarkup):
    try:
        await msg.reply_text(text, reply_markup=markup, quote=True, disable_web_page_preview=True)
    except FloodWait as e:
        await asyncio.sleep(e.value)
        await msg.reply_text(text, reply_markup=markup, quote=True, disable_web_page_preview=True)


async def _edit(cq: CallbackQuery, text: str, markup: InlineKeyboardMarkup):
    try:
        await cq.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except MessageNotModified:
        pass
    except FloodWait as e:
        await asyncio.sleep(e.value)
        await cq.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


async def _answer(cq: CallbackQuery, text: str = "", alert: bool = False):
    try:
        await cq.answer(text, show_alert=alert)
    except Exception:
        pass


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def _tick(label: str, on: bool) -> str:
    return f"✓ {label}" if on else label


def _left(lang: str, delta: datetime.timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes >= 2 * 24 * 60:
        return tr(lang, "d", n=minutes // (24 * 60))
    if minutes >= 60:
        return tr(lang, "h", n=minutes // 60)
    return tr(lang, "m", n=max(1, minutes))


def _short(name: str, n: int = 30) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


def _safe(name: str) -> str:
    return name.replace("`", "'")  # inside `code` only a backtick breaks the markup


def _ttl_name(lang: str, key: str) -> str:
    return tr(lang, f"ttl_{key}")


# ------------------------------------------------------------------ settings
#
# /settings opens a chooser: the private chat (your own links), or one of the
# groups / channels where you and the bot are both admins. Callback data:
#   st            chooser              st:p        private chat settings
#   st:ttl        private lifetime     st:t:<ttl>  set it      st:h  toggle history
#   st:g:<page>   groups list          st:c:<page> channels list
#   st:o:<chat>   one chat's settings  st:x:<chat>:<ttl|none>   set its lifetime

KIND_OF = {"g": "group", "c": "channel"}


def _home_view(lang: str):
    return tr(lang, "st_home"), InlineKeyboardMarkup([
        [B(tr(lang, "b_private"), callback_data="st:p")],
        [B(tr(lang, "b_groups"), callback_data="st:g:0"), B(tr(lang, "b_channels"), callback_data="st:c:0")],
        [back_button(), close_button()],
    ])


def _settings_view(lang: str, s: dict):
    hist = tr(lang, "on") if s["history"] else tr(lang, "off")
    text = tr(lang, "settings", ttl=_ttl_name(lang, s["link_ttl"]), hist=hist)
    rows = [
        [B(tr(lang, "s_ttl"), callback_data="st:ttl")],
        [B(_tick(tr(lang, "s_hist", v=hist).replace("💾 ", "", 1) if s["history"] else tr(lang, "s_hist", v=hist),
                 s["history"]), callback_data="st:h",
           style=ButtonStyle.SUCCESS if s["history"] else ButtonStyle.DEFAULT)],
        [back_button("st"), close_button()],
    ]
    return text, InlineKeyboardMarkup(rows)


def _ttl_view(lang: str, s: dict):
    keys = list(user_links.TTL_CHOICES)
    buttons = [B(_tick(_ttl_name(lang, k), s["link_ttl"] == k), callback_data=f"st:t:{k}",
                 style=ButtonStyle.SUCCESS if s["link_ttl"] == k else ButtonStyle.DEFAULT) for k in keys]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([back_button("st:p"), close_button()])
    return tr(lang, "ttl_title"), InlineKeyboardMarkup(rows)


def _plain_title(text: str) -> str:
    """A chat title made safe to drop into Markdown."""
    for ch in "*_`[]":
        text = text.replace(ch, "")
    return text.strip()[:60] or "?"


async def _chats_view(client: Client, lang: str, user_id: int, code: str, page: int):
    kind = KIND_OF[code]
    chats = await chat_settings.administered(client, user_id, kind)
    if not chats:
        return tr(lang, f"chats_empty_{kind}"), InlineKeyboardMarkup([[back_button("st"), close_button()]])
    pages = max(1, math.ceil(len(chats) / PER_PAGE))
    page = min(max(0, page), pages - 1)
    rows = [[B(_short(c.get("title") or str(c["chat_id"]), 32), callback_data=f"st:o:{c['chat_id']}")]
            for c in chats[page * PER_PAGE:(page + 1) * PER_PAGE]]
    if pages > 1:
        rows.append([
            B("‹", callback_data=f"st:{code}:{max(0, page - 1)}"),
            B(f"{page + 1} / {pages}", callback_data=f"st:{code}:{page}"),
            B("›", callback_data=f"st:{code}:{min(pages - 1, page + 1)}"),
        ])
    rows.append([back_button("st"), close_button()])
    return tr(lang, f"chats_{kind}"), InlineKeyboardMarkup(rows)


def _chat_view(lang: str, doc: dict):
    kind = doc.get("type", "group")
    current = doc.get("link_ttl") if doc.get("link_ttl") in user_links.TTL_CHOICES else None
    unset = tr(lang, "chat_ttl_unset" if kind == "group" else "chat_ttl_unset_channel")
    text = tr(lang, "chat_settings", title=_plain_title(doc.get("title") or str(doc["chat_id"])),
              kind=tr(lang, f"kind_{kind}"), ttl=_ttl_name(lang, current) if current else unset)
    chat_id = doc["chat_id"]
    buttons = [B(_tick(_ttl_name(lang, k), current == k), callback_data=f"st:x:{chat_id}:{k}",
                 style=ButtonStyle.SUCCESS if current == k else ButtonStyle.DEFAULT)
               for k in user_links.TTL_CHOICES]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    unset_label = tr(lang, "b_unset")
    rows.append([B(_tick(unset_label.replace("↩️ ", "", 1), True) if current is None else unset_label,
                   callback_data=f"st:x:{chat_id}:none",
                   style=ButtonStyle.SUCCESS if current is None else ButtonStyle.DEFAULT)])
    rows.append([back_button(f"st:{'g' if kind == 'group' else 'c'}:0"), close_button()])
    return text, InlineKeyboardMarkup(rows)


@StreamBot.on_message(filters.command("settings") & filters.private)
async def settings_command(bot: Client, msg: Message):
    if not await check_banned(bot, msg) or not msg.from_user:
        return
    await log_newusr(bot, msg.from_user.id, msg.from_user.first_name or "")
    lang = await user_links.lang_for(msg.from_user)
    await _send(msg, *_home_view(lang))


@StreamBot.on_message(filters.command("settings") & filters.group)
async def group_settings_command(bot: Client, msg: Message):
    """/settings in a group: list it under the admin's Groups, then point them to the private chat."""
    if not msg.from_user or not await check_banned(bot, msg):
        return
    lang = await user_links.lang_for(msg.from_user)
    try:
        if not await chat_settings.both_admins(bot, msg.chat.id, msg.from_user.id):
            await msg.reply_text(tr(lang, "not_admin"), quote=True)
            return
        await chat_settings.remember_chat(msg.chat, force=True)
        url = f"https://t.me/{bot.me.username}?start=start"
        await msg.reply_text(tr(lang, "group_listed"), quote=True, disable_web_page_preview=True,
                             reply_markup=InlineKeyboardMarkup([[B(tr(lang, "b_open"), url=url)]]))
    except FloodWait as e:
        await asyncio.sleep(e.value)
    except Exception as e:
        logger.error(f"Group settings command error: {e}", exc_info=True)


@StreamBot.on_chat_member_updated()
async def bot_membership_changed(client: Client, update):
    """The bot was added to, promoted in or removed from a chat: keep the known-chats list right."""
    try:
        new = update.new_chat_member
        if not new or not client.me or new.user.id != client.me.id:
            return
        if not chat_settings.kind_of(update.chat.type):
            return
        if new.status in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED):
            await chat_settings.forget_chat(update.chat.id)
        else:
            await chat_settings.remember_chat(update.chat, force=True)
    except Exception as e:
        logger.warning(f"Membership update ignored: {e}")


@StreamBot.on_callback_query(filters.regex(r"^st(:|$)"), group=-1)
async def settings_callback(client: Client, cq: CallbackQuery):
    lang = "en"
    try:
        user = cq.from_user
        lang = await user_links.lang_for(user)
        parts = cq.data.split(":")
        toast, alert = "", False
        text = markup = None

        if len(parts) == 1:
            text, markup = _home_view(lang)
        elif parts[1] == "p":
            text, markup = _settings_view(lang, await user_links.get_settings(user.id))
        elif parts[1:] == ["ttl"]:
            text, markup = _ttl_view(lang, await user_links.get_settings(user.id))
        elif len(parts) == 3 and parts[1] == "t" and parts[2] in user_links.TTL_CHOICES:
            await user_links.set_setting(user.id, "link_ttl", parts[2])
            toast = "saved"
            text, markup = _settings_view(lang, await user_links.get_settings(user.id))
        elif parts[1:] == ["h"]:
            current = await user_links.get_settings(user.id)
            await user_links.set_setting(user.id, "history", not current["history"])
            toast = "saved"
            text, markup = _settings_view(lang, await user_links.get_settings(user.id))
        elif len(parts) == 3 and parts[1] in KIND_OF:
            text, markup = await _chats_view(client, lang, user.id, parts[1], _page(parts[2]))
        elif parts[1] in ("o", "x") and len(parts) >= 3:
            try:
                chat_id = int(parts[2])
            except ValueError:
                chat_id = 0
            doc = await chat_settings.get_chat(chat_id) if chat_id else None
            # Re-checked on every tap: the data in a button is only a request.
            if not doc or not await chat_settings.both_admins(client, chat_id, user.id):
                toast, alert = "not_admin", True
                text, markup = _home_view(lang)
            else:
                if parts[1] == "x" and len(parts) == 4 and (parts[3] == "none" or parts[3] in user_links.TTL_CHOICES):
                    await chat_settings.set_chat_ttl(chat_id, None if parts[3] == "none" else parts[3], user.id)
                    doc = await chat_settings.get_chat(chat_id) or doc
                    toast = "saved"
                text, markup = _chat_view(lang, doc)
        else:
            text, markup = _home_view(lang)

        await _answer(cq, tr(lang, toast) if toast else "", alert=alert)
        await _edit(cq, text, markup)
    except Exception as e:
        logger.error(f"Settings callback error: {e}", exc_info=True)
        await _answer(cq, tr(lang, "error"), alert=True)
    cq.stop_propagation()


# ------------------------------------------------------------------ my links

def _label(lang: str, doc: dict) -> str:
    name = ("📁 " if user_links.is_album(doc) else "") + _short(doc["file_name"])
    if user_links.link_state(doc) != "ok":
        return f"🔴 {name}"
    if not doc.get("expires_at"):
        return f"🟢 {name} · ♾"
    return f"🟢 {name} · {_left(lang, doc['expires_at'] - _now())}"


def _status(lang: str, doc: dict) -> str:
    if user_links.link_state(doc) != "ok":
        return tr(lang, "st_expired")
    if not doc.get("expires_at"):
        return tr(lang, "st_forever")
    return tr(lang, "st_left", left=_left(lang, doc["expires_at"] - _now()),
              when=doc["expires_at"].strftime("%d.%m.%Y %H:%M"))


async def _list_view(lang: str, uid: int, page: int):
    query = {"user_id": uid, "hidden": {"$ne": True}, "revoked": {"$ne": True}}
    total = await db.links_col.count_documents(query)
    if total == 0:
        return tr(lang, "links_empty"), InlineKeyboardMarkup([[back_button(), close_button()]])
    pages = max(1, math.ceil(total / PER_PAGE))
    page = min(max(0, page), pages - 1)
    docs, _ = await user_links.list_links(uid, page, PER_PAGE)
    rows = [[B(_label(lang, d), callback_data=f"ml:v:{d['code']}:{page}")] for d in docs]
    if pages > 1:
        rows.append([
            B("‹", callback_data=f"ml:p:{max(0, page - 1)}"),
            B(f"{page + 1} / {pages}", callback_data=f"ml:p:{page}"),
            B("›", callback_data=f"ml:p:{min(pages - 1, page + 1)}"),
        ])
    expired = await db.links_col.count_documents(
        {**query, "expires_at": {"$ne": None, "$lte": _now()}})
    if expired:
        rows.append([B(tr(lang, "b_clear"), callback_data="ml:c")])
    rows.append([back_button(), close_button()])
    return tr(lang, "links", n=total), InlineKeyboardMarkup(rows)


async def _detail_view(lang: str, doc: dict, page: int):
    """The same card as the message a new link arrives in, plus extend / revoke."""
    live = user_links.link_state(doc) == "ok"
    album = user_links.is_album(doc)
    common = dict(size=humanbytes(doc.get("file_size") or 0), status=_status(lang, doc),
                  created=doc["created_at"].strftime("%d.%m.%Y"))
    if album:
        text = tr(lang, "detail_album", name=_safe(doc["file_name"]), n=len(doc.get("items") or []), **common)
    else:
        text = tr(lang, "detail", name=_safe(doc["file_name"]), **common)
    code = doc["code"]
    rows = []
    if live:
        download_path, stream_path = user_links.link_paths(doc)
        links = await _build_links(download_path=download_path, stream_path=stream_path,
                                   media_name=doc["file_name"], media_size="", shortener=False)
        if album:
            text += tr(lang, "detail_album_link", url=links["stream_link"])
            rows.append([B(tr(lang, "b_open_album"), url=links["stream_link"], style=ButtonStyle.SUCCESS)])
        else:
            text += tr(lang, "detail_links", download=links["online_link"], watch=links["stream_link"])
            rows.append([B(tr(lang, "b_watch"), url=links["stream_link"], style=ButtonStyle.SUCCESS),
                         B(tr(lang, "b_download"), url=links["online_link"], style=ButtonStyle.SUCCESS)])
    else:
        text += tr(lang, "dead")
    rows.append([B(tr(lang, "b_extend"), callback_data=f"ml:e:{code}:{page}"),
                 B(tr(lang, "b_delete"), callback_data=f"ml:d:{code}:{page}", style=ButtonStyle.DANGER)])
    rows.append([back_button(f"ml:p:{page}"), close_button()])
    return text, InlineKeyboardMarkup(rows)


def _extend_view(lang: str, doc: dict, page: int):
    code = doc["code"]
    buttons = [B(_ttl_name(lang, k), callback_data=f"ml:x:{code}:{k}:{page}") for k in user_links.TTL_CHOICES]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([back_button(f"ml:v:{code}:{page}"), close_button()])
    return tr(lang, "ext_title"), InlineKeyboardMarkup(rows)


def _delete_view(lang: str, doc: dict, page: int):
    code = doc["code"]
    return tr(lang, "del_q", name=_safe(doc["file_name"])), InlineKeyboardMarkup([[
        B(tr(lang, "b_yes_del"), callback_data=f"ml:D:{code}:{page}", style=ButtonStyle.DANGER),
        B(tr(lang, "b_cancel"), callback_data=f"ml:v:{code}:{page}", style=ButtonStyle.PRIMARY),
    ]])


@StreamBot.on_message(filters.command("mylinks") & filters.private)
async def mylinks_command(bot: Client, msg: Message):
    if not await check_banned(bot, msg) or not msg.from_user:
        return
    await log_newusr(bot, msg.from_user.id, msg.from_user.first_name or "")
    lang = await user_links.lang_for(msg.from_user)
    await _send(msg, *await _list_view(lang, msg.from_user.id, 0))


def _page(value: str) -> int:
    try:
        return max(0, int(value))
    except ValueError:
        return 0


@StreamBot.on_callback_query(filters.regex(r"^ml:"), group=-1)
async def mylinks_callback(client: Client, cq: CallbackQuery):
    lang = "en"
    try:
        user = cq.from_user
        uid = user.id
        lang = await user_links.lang_for(user)
        parts = cq.data.split(":")
        action = parts[1] if len(parts) > 1 else "p"

        if action == "p":
            await _answer(cq)
            await _edit(cq, *await _list_view(lang, uid, _page(parts[2]) if len(parts) > 2 else 0))
        elif action == "c":
            count = await user_links.purge_expired(uid)
            await _answer(cq, tr(lang, "cleared", n=count))
            await _edit(cq, *await _list_view(lang, uid, 0))
        elif action in ("v", "e", "x", "d", "D") and len(parts) >= 4:
            code, page = parts[2], _page(parts[-1])
            doc = await user_links.get_own(uid, code)
            if not doc or doc.get("revoked"):
                await _answer(cq, tr(lang, "gone"), alert=True)
                await _edit(cq, *await _list_view(lang, uid, page))
            elif action == "v":
                await _answer(cq)
                await _edit(cq, *await _detail_view(lang, doc, page))
            elif action == "e":
                await _answer(cq)
                await _edit(cq, *_extend_view(lang, doc, page))
            elif action == "x" and len(parts) == 5:
                doc = await user_links.extend(uid, code, parts[3]) or doc
                await _answer(cq, tr(lang, "extended"))
                await _edit(cq, *await _detail_view(lang, doc, page))
            elif action == "d":
                await _answer(cq)
                await _edit(cq, *_delete_view(lang, doc, page))
            elif action == "D":
                await user_links.revoke(uid, code)
                await _answer(cq, tr(lang, "deleted"))
                await _edit(cq, *await _list_view(lang, uid, page))
        else:
            await _answer(cq)
    except Exception as e:
        logger.error(f"My links callback error: {e}", exc_info=True)
        await _answer(cq, tr(lang, "error"), alert=True)
    cq.stop_propagation()
