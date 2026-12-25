"""Settings per group and channel: who may change them, and where they apply."""
from types import SimpleNamespace

import pytest
from pyrogram.enums import ChatMemberStatus, ChatType
from test_user_links import FakeCollection

from Thunder.utils import chat_settings, user_links
from Thunder.utils.database import db

ADMIN, MEMBER = ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.MEMBER
BOT_ID = 99


@pytest.fixture
def fake_db(monkeypatch):
    chats, links, settings = FakeCollection(), FakeCollection(), FakeCollection()
    monkeypatch.setattr(db, "chats_col", chats, raising=False)
    monkeypatch.setattr(db, "links_col", links, raising=False)
    monkeypatch.setattr(db, "settings_col", settings, raising=False)
    chat_settings._seen.clear()
    chat_settings._bot_admin.clear()
    return chats, links


class FakeClient:
    """get_chat_member answers from a table of (chat, user) -> status."""

    def __init__(self, roles):
        self.roles = roles
        self.me = SimpleNamespace(id=BOT_ID, username="TestBot")

    async def get_chat_member(self, chat_id, user_id):
        status = self.roles.get((chat_id, user_id))
        if status is None:
            raise RuntimeError("USER_NOT_PARTICIPANT")
        return SimpleNamespace(status=status)


def chat(chat_id, title, kind=ChatType.SUPERGROUP):
    return SimpleNamespace(id=chat_id, title=title, type=kind)


async def test_chats_are_remembered_once_and_typed(fake_db):
    chats, _ = fake_db
    await chat_settings.remember_chat(chat(-100, "My group"))
    await chat_settings.remember_chat(chat(-100, "Renamed"))      # within the hour: no second write
    await chat_settings.remember_chat(chat(-200, "News", ChatType.CHANNEL))
    await chat_settings.remember_chat(chat(5, "Private", ChatType.PRIVATE))  # not a group or channel

    by_id = {d["chat_id"]: d for d in chats.docs}
    assert set(by_id) == {-100, -200}
    assert by_id[-100]["type"] == "group"
    assert by_id[-100]["title"] == "My group"
    assert by_id[-200]["type"] == "channel"


async def test_only_chats_where_both_are_admins_are_listed(fake_db):
    for cid, title in [(-1, "both"), (-2, "bot only"), (-3, "user only"), (-4, "user not in it")]:
        await chat_settings.remember_chat(chat(cid, title))
    client = FakeClient({
        (-1, BOT_ID): ADMIN, (-1, 7): ADMIN,
        (-2, BOT_ID): ADMIN, (-2, 7): MEMBER,
        (-3, BOT_ID): MEMBER, (-3, 7): ADMIN,
        (-4, BOT_ID): ADMIN,
    })

    listed = await chat_settings.administered(client, 7, "group")

    assert [d["title"] for d in listed] == ["both"]


async def test_lifetime_is_stored_with_its_owner_and_can_be_cleared(fake_db):
    await chat_settings.remember_chat(chat(-1, "g"))
    assert await chat_settings.chat_ttl(-1) is None

    assert await chat_settings.set_chat_ttl(-1, "7d", owner_id=7)
    assert await chat_settings.chat_ttl(-1) == "7d"
    assert (await chat_settings.get_chat(-1))["owner_id"] == 7

    assert await chat_settings.set_chat_ttl(-1, None, owner_id=7)
    assert await chat_settings.chat_ttl(-1) is None
    assert not await chat_settings.set_chat_ttl(-1, "99y", owner_id=7), "unknown lifetimes are refused"


async def test_a_removed_chat_is_forgotten(fake_db):
    chats, _ = fake_db
    await chat_settings.remember_chat(chat(-1, "g"))
    await chat_settings.forget_chat(-1)
    assert chats.docs == []


class Query:
    def __init__(self, user_id, data):
        self.from_user = SimpleNamespace(id=user_id, language_code="en")
        self.data = data
        self.toasts = []
        self.screens = []
        self.message = SimpleNamespace(edit_text=self._edit)

    async def _edit(self, text, reply_markup=None, **kwargs):
        self.screens.append((text, reply_markup))

    async def answer(self, text="", show_alert=False):
        self.toasts.append((text, show_alert))

    def stop_propagation(self):
        pass


async def test_the_settings_button_checks_admin_rights_every_time(fake_db):
    from Thunder.bot.plugins import user_panel

    await chat_settings.remember_chat(chat(-1, "g"))
    client = FakeClient({(-1, BOT_ID): ADMIN, (-1, 7): ADMIN, (-1, 8): MEMBER})

    outsider = Query(8, "st:x:-1:30d")
    await user_panel.settings_callback(client, outsider)
    assert await chat_settings.chat_ttl(-1) is None, "a non-admin must not change a chat's settings"
    assert outsider.toasts[-1][1] is True, "and is told why"

    admin = Query(7, "st:x:-1:30d")
    await user_panel.settings_callback(client, admin)
    assert await chat_settings.chat_ttl(-1) == "30d"
    assert (await chat_settings.get_chat(-1))["owner_id"] == 7


async def test_a_forged_chat_id_opens_nothing(fake_db):
    from Thunder.bot.plugins import user_panel

    client = FakeClient({})
    for data in ("st:o:-123", "st:o:abc", "st:x:-123:7d", "st:x::7d"):
        query = Query(7, data)
        await user_panel.settings_callback(client, query)
        assert query.screens, data


async def test_the_chooser_offers_private_groups_and_channels(fake_db):
    from Thunder.bot.plugins import user_panel

    query = Query(7, "st")
    await user_panel.settings_callback(FakeClient({}), query)
    data = [b.callback_data for row in query.screens[-1][1].inline_keyboard for b in row]
    assert {"st:p", "st:g:0", "st:c:0"} <= set(data)


async def test_a_groups_lifetime_overrides_the_members_own(fake_db):
    file_record = {"public_hash": "abc", "file_name": "a.mkv", "file_size": 1}
    await user_links.set_setting(7, "link_ttl", "forever")

    own = await user_links.personal_links(7, file_record, shortener=False)
    in_group = await user_links.personal_links(7, file_record, shortener=False, ttl="24h")

    assert own["expires_at"] is None
    assert in_group["expires_at"] is not None
    assert in_group["ttl"] == "24h"


async def test_channel_links_stay_out_of_my_links(fake_db):
    file_record = {"public_hash": "abc", "file_name": "a.mkv", "file_size": 1}
    await user_links.personal_links(7, file_record, shortener=False, ttl="7d", listed=False)
    assert (await user_links.list_links(7, 0, 10))[1] == 0
