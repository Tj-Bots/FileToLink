"""Registers the bot command list with Telegram, per audience.

Everyone sees the user commands in private chats, groups see only what works in a group, and the
admin commands are shown to the owner alone.
"""

from pyrogram.types import (
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    BotCommandScopeDefault,
)

from Thunder.bot import StreamBot
from Thunder.utils.logger import logger
from Thunder.vars import Var

USER_COMMANDS = {
    "start": "Start the bot and get a welcome message",
    "batch": "Send several files and get one album link",
    "mylinks": "See, extend or revoke your links",
    "settings": "Link lifetime and history",
    "help": "Show help and usage instructions",
    "about": "Get information about the bot",
    "dc": "Retrieve the data center (DC) information of a user or file",
    "ping": "Check the bot's status and response time",
}

GROUP_COMMANDS = {
    "link": "Generate a direct link for a file or batch",
    "settings": "Link lifetime for this group",
    "dc": "Retrieve the data center (DC) information of a user or file",
}

ADMIN_COMMANDS = {
    "status": "View bot details and current workload",
    "stats": "View usage statistics and resource consumption",
    "broadcast": "Send a message to all users",
    "ban": "Ban a user",
    "unban": "Unban a user",
    "log": "Send bot logs",
    "restart": "Update and restart the bot",
    "shell": "Execute a shell command",
    "speedtest": "Run network speed test",
    "users": "Show the total number of users",
    "authorize": "Grant permanent access to a user",
    "deauthorize": "Remove permanent access from a user",
    "listauth": "List all authorized users",
}


def _build(commands: dict) -> list:
    return [BotCommand(name, desc) for name, desc in commands.items()]


def get_commands():
    """Every command the bot answers to (the owner's list)."""
    merged = {**USER_COMMANDS, **GROUP_COMMANDS, **ADMIN_COMMANDS}
    return _build(merged)


async def set_commands():
    if not Var.SET_COMMANDS:
        return
    try:
        await StreamBot.set_bot_commands(_build(USER_COMMANDS), scope=BotCommandScopeDefault())
        await StreamBot.set_bot_commands(_build(USER_COMMANDS), scope=BotCommandScopeAllPrivateChats())
        await StreamBot.set_bot_commands(_build(GROUP_COMMANDS), scope=BotCommandScopeAllGroupChats())
        if Var.OWNER_ID:
            owner = {**USER_COMMANDS, **ADMIN_COMMANDS}
            await StreamBot.set_bot_commands(_build(owner), scope=BotCommandScopeChat(chat_id=Var.OWNER_ID))
    except Exception as e:
        logger.error(f"Failed to set bot commands: {e}", exc_info=True)
