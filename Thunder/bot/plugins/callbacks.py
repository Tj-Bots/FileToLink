"""Inline keyboard handlers: help, about, broadcast cancel and panel close.

Callback data is the only trusted input here, since the message it arrives on
was sent by the bot.
"""



from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle
from pyrogram.errors import MessageDeleteForbidden, MessageNotModified, QueryIdInvalid
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from Thunder import __version__
from Thunder.bot import StreamBot
from Thunder.utils import user_links
from Thunder.utils.bot_i18n import tr
from Thunder.utils.bot_utils import about_keyboard, build_welcome, help_keyboard
from Thunder.utils.broadcast import broadcast_ids
from Thunder.utils.decorators import owner_only
from Thunder.utils.flood_wait import with_flood_retry
from Thunder.utils.force_channel import get_force_info
from Thunder.utils.logger import logger
from Thunder.utils.messages import (
    MSG_BROADCAST_CANCEL,
    MSG_BUTTON_CLOSE,
    MSG_BUTTON_GET_HELP,
    MSG_BUTTON_JOIN_CHANNEL,
    MSG_ERROR_BROADCAST_INSTRUCTION,
    MSG_ERROR_BROADCAST_RESTART,
    MSG_ERROR_CALLBACK_UNSUPPORTED,
)
from Thunder.vars import Var


def _message(callback_query: CallbackQuery) -> Message:
    """An inline-mode callback carries no message to edit or delete."""
    message = callback_query.message
    if message is None:
        raise ValueError("Callback query has no message")
    return message


async def _answer_error(callback_query: CallbackQuery) -> None:
    """Best-effort error alert when a callback fails."""
    try:
        await with_flood_retry(
            lambda: callback_query.answer("An error occurred. Please try again.", show_alert=True)
        )
    except Exception as e:
        logger.error(f"Error sending callback error alert: {e}", exc_info=True)


async def get_force_channel_button(client: Client):
    link, title = await get_force_info(client)
    if link:
        return [InlineKeyboardButton(
            MSG_BUTTON_JOIN_CHANNEL.format(channel_title=title),
            url=link,
            style=ButtonStyle.SUCCESS
        )]
    return None

@StreamBot.on_callback_query(filters.regex(r"^back_to_start$"))
async def back_to_start_callback(client: Client, callback_query: CallbackQuery):
    try:
        message = _message(callback_query)
        await with_flood_retry(lambda: callback_query.answer())
        user = callback_query.from_user
        lang = await user_links.lang_for(user)
        txt, markup = await build_welcome(client, user, lang)
        await with_flood_retry(lambda: message.edit_text(text=txt, reply_markup=markup))
    except MessageNotModified:
        pass
    except Exception as e:
        logger.error(f"Error in back to start callback: {e}", exc_info=True)
        await _answer_error(callback_query)


@StreamBot.on_callback_query(filters.regex(r"^help_command$"))
async def help_callback(client: Client, callback_query: CallbackQuery):
    try:
        message = _message(callback_query)
        await with_flood_retry(lambda: callback_query.answer())
        lang = await user_links.lang_for(callback_query.from_user)
        markup = help_keyboard(await get_force_channel_button(client), lang)
        await with_flood_retry(lambda: message.edit_text(
            text=tr(lang, "help", max=Var.MAX_BATCH_FILES),
            reply_markup=markup,
            disable_web_page_preview=True
        ))
    except MessageNotModified:
        pass
    except Exception as e:
        logger.error(f"Error in help callback: {e}", exc_info=True)
        await _answer_error(callback_query)


@StreamBot.on_callback_query(filters.regex(r"^about_command$"))
async def about_callback(client: Client, callback_query: CallbackQuery):
    try:
        message = _message(callback_query)
        await with_flood_retry(lambda: callback_query.answer())
        lang = await user_links.lang_for(callback_query.from_user)
        await with_flood_retry(lambda: message.edit_text(
            text=tr(lang, "about", version=__version__),
            reply_markup=about_keyboard(lang),
            disable_web_page_preview=True
        ))
    except MessageNotModified:
        pass
    except Exception as e:
        logger.error(f"Error in about callback: {e}", exc_info=True)
        await _answer_error(callback_query)


@StreamBot.on_callback_query(filters.regex(r"^restart_broadcast$"))
async def restart_broadcast_callback(client: Client, callback_query: CallbackQuery):
    if not await owner_only(client, callback_query):
        return
    try:
        message = _message(callback_query)
        await with_flood_retry(lambda: callback_query.answer(MSG_ERROR_BROADCAST_RESTART, show_alert=True))
        buttons = [
            [
                InlineKeyboardButton(MSG_BUTTON_GET_HELP, callback_data="help_command", style=ButtonStyle.PRIMARY),
                InlineKeyboardButton(MSG_BUTTON_CLOSE, callback_data="close_panel", style=ButtonStyle.DANGER)
            ]
        ]
        await with_flood_retry(lambda: message.edit_text(
            MSG_ERROR_BROADCAST_INSTRUCTION,
            reply_markup=InlineKeyboardMarkup(buttons),
            disable_web_page_preview=True
        ))
    except MessageNotModified:
        pass
    except Exception as e:
        logger.error(f"Error in restart broadcast callback: {e}", exc_info=True)
        await _answer_error(callback_query)

@StreamBot.on_callback_query(filters.regex(r"^close_panel$"))
async def close_panel_callback(client: Client, callback_query: CallbackQuery):
    try:
        await with_flood_retry(lambda: callback_query.answer())
        message = _message(callback_query)
        try:
            await with_flood_retry(lambda: message.delete())
        except MessageDeleteForbidden:
            logger.debug(f"Failed to delete callback query message due to permissions. Message ID: {message.id}")
        except Exception as e:
            logger.error(f"Error deleting callback query message: {e}", exc_info=True)

        if message.reply_to_message:
            try:
                reply_msg = message.reply_to_message
                await with_flood_retry(lambda: reply_msg.delete())
            except MessageDeleteForbidden:
                logger.debug(f"Failed to delete replied message due to permissions. Message ID: {reply_msg.id}")
            except Exception as e:
                logger.error(f"Error deleting replied message: {e}", exc_info=True)
    except Exception as e:
        logger.error(f"General error in close panel callback: {e}", exc_info=True)

@StreamBot.on_callback_query(filters.regex(r"^cancel_"))
async def cancel_broadcast(client: Client, callback_query: CallbackQuery):
    if not await owner_only(client, callback_query):
        return
    answered = False
    try:
        data = callback_query.data
        if not isinstance(data, str) or "_" not in data:
            raise ValueError(f"Unexpected callback data: {data!r}")
        broadcast_id = data.split("_", 1)[1]
        if broadcast_id in broadcast_ids:
            message = _message(callback_query)
            broadcast_ids[broadcast_id]["cancelled"] = True
            answered = True
            try:
                await with_flood_retry(lambda: callback_query.answer())
            except QueryIdInvalid:
                logger.debug(f"Callback query expired while cancelling broadcast {broadcast_id}.")
            except Exception as answer_err:
                logger.error(
                    f"Failed to acknowledge cancel callback for broadcast {broadcast_id}: {answer_err}",
                    exc_info=True,
                )
            await with_flood_retry(lambda: message.edit_text(
                MSG_BROADCAST_CANCEL.format(broadcast_id=broadcast_id)
            ))
        else:
            answered = True
            await with_flood_retry(lambda: callback_query.answer(
                f"Broadcast {broadcast_id} is no longer active.",
                show_alert=True
            ))
    except MessageNotModified:
        pass
    except Exception as e:
        logger.error(f"Error in cancel broadcast callback: {e}", exc_info=True)
        if not answered:
            await _answer_error(callback_query)

@StreamBot.on_callback_query()
async def fallback_callback(client: Client, callback_query: CallbackQuery):
    try:
        await with_flood_retry(lambda: callback_query.answer(MSG_ERROR_CALLBACK_UNSUPPORTED, show_alert=True))
    except Exception as e:
        logger.error(f"Error in fallback callback: {e}", exc_info=True)
