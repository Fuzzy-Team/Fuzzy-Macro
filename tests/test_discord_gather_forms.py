"""The gather forms in /settings must not write to a slot that no longer holds the field the form
was opened for. Opening a form for a field that is still there saves exactly what was typed."""
import asyncio
import sys
from types import SimpleNamespace

import pytest

from modules.misc import settingsManager


class _Message:
    def __init__(self, message_id):
        self.id = message_id
        self.edits = []

    async def edit(self, content=None, **kwargs):
        self.edits.append((content, kwargs))
        return self


class _Channel:
    def __init__(self, message):
        self.message = message

    async def fetch_message(self, message_id):
        return self.message


class _Client:
    def __init__(self, channel):
        self.channel = channel

    def get_channel(self, channel_id):
        return self.channel

    async def fetch_channel(self, channel_id):
        return self.channel


class _Response:
    def __init__(self):
        self.texts = []
        self.done = False
        self.modal = None

    def is_done(self):
        return self.done

    async def send_message(self, content=None, **kwargs):
        self.done = True
        self.texts.append(content)
        return _Message(1)

    async def edit_message(self, content=None, **kwargs):
        self.done = True
        self.texts.append(content)
        return _Message(1)

    async def send_modal(self, modal):
        self.done = True
        self.modal = modal


class _Followup:
    def __init__(self):
        self.texts = []

    async def send(self, content=None, **kwargs):
        self.texts.append(content)
        return _Message(2)


class _Interaction:
    """The Discord boundary only: no slash client, no connection, no real reply."""

    def __init__(self):
        self.user = SimpleNamespace(id=7, roles=[])
        self.channel_id = 42
        self.message = _Message(99)
        self.client = _Client(_Channel(self.message))
        self.response = _Response()
        self.followup = _Followup()

    @property
    def replies(self):
        return [text for text in self.response.texts + self.followup.texts if text]


@pytest.fixture
def bot(monkeypatch, tmp_path):
    """The real discordBot() closures over a throwaway profile, without logging in."""
    from modules.discord_bot import discordBot as module

    monkeypatch.setattr(settingsManager, "getProfilesDir", lambda: str(tmp_path / "profiles"))
    monkeypatch.setattr(settingsManager, "CURRENT_PROFILE_FILE", str(tmp_path / "current_profile.txt"))
    monkeypatch.setattr(settingsManager, "_macro_profile_store", None)
    monkeypatch.setattr(settingsManager, "profileName", "test")
    monkeypatch.setattr(settingsManager, "loadCurrentProfile", lambda: None)
    settingsManager._READ_CACHE.clear()
    settingsManager.initializeMacroProfile("test")

    monkeypatch.setattr(module, "_patch_discord_response_footers", lambda _response_class: None)
    closures = {}

    def run(self, token):
        # the closures live in discordBot()'s frame, so take them from there instead of a real login
        closures.update(sys._getframe(1).f_locals)

    monkeypatch.setattr(module.commands.Bot, "run", run)
    module.discordBot("token", None, None, None)
    module.clear_settings_cache()
    return closures


def _open_form(bot, label, modal_name, slot_index, section_key):
    """Press the real button of the /settings Fields panel and return the modal it sent."""
    interaction = _Interaction()
    button = bot["EditFormButton"](label, bot[modal_name], slot_index, section_key)
    asyncio.run(button.callback(interaction))
    assert interaction.response.modal is not None, "the button sent no form"
    return interaction.response.modal


def _submit(modal, **values):
    """Fill the form the way Discord does, from the submit payload, then run its real on_submit."""
    interaction = _Interaction()
    components = [
        {"type": 4, "custom_id": getattr(modal, key).custom_id, "value": value}
        for key, value in values.items()
    ]
    modal._refresh(interaction, components, {})
    asyncio.run(modal.on_submit(interaction))
    return interaction


def _slot(fields, index, **settings):
    settingsManager.saveProfileSetting("fields", list(fields))
    settingsManager.saveProfileSetting("fields_enabled", [True] * len(fields))
    settingsManager.saveGatherEntry(index, fields[index], {**settingsManager.loadGatherEntry(index), **settings})
    from modules.discord_bot import discordBot as module
    module.clear_settings_cache()


def test_until_form_refuses_when_the_slot_moved_to_another_field(bot):
    _slot(["rose"], 0, mins=7, backpack=85, use_whirlwig_fallback=True)
    modal = _open_form(bot, "Edit Until Form", "UntilFieldModal", 0, "until")

    settingsManager.setGatherEntryField(0, "clover")  # the desktop app moves the slot
    replacement = settingsManager.loadGatherEntry(0)

    interaction = _submit(modal, mins_input="17", backpack_input="42", whirl_fallback_input="true")

    assert settingsManager.loadSettings()["fields"] == ["clover"]
    assert settingsManager.loadGatherEntry(0) == replacement
    assert "Updated gather-until settings." not in interaction.replies
    assert any("no longer Rose" in text for text in interaction.replies), interaction.replies


def test_until_form_refuses_when_the_slot_no_longer_exists(bot):
    _slot(["rose", "clover", "dandelion", "pine tree"], 3, mins=7, backpack=85)
    modal = _open_form(bot, "Edit Until Form", "UntilFieldModal", 3, "until")

    settingsManager.removeGatherEntry(3, "pine tree")  # the Gather page removes the slot

    interaction = _submit(modal, mins_input="17", backpack_input="42", whirl_fallback_input="true")

    assert settingsManager.loadSettings()["fields"] == ["rose", "clover", "dandelion"]
    assert settingsManager.loadGatherEntry(2).get("mins") != 17
    assert "Updated gather-until settings." not in interaction.replies
    assert any("no longer exists" in text for text in interaction.replies), interaction.replies


def test_until_form_refuses_when_only_another_slot_still_holds_the_field(bot):
    _slot(["rose", "rose"], 0, mins=7, backpack=85)
    modal = _open_form(bot, "Edit Until Form", "UntilFieldModal", 0, "until")

    settingsManager.setGatherEntryField(0, "clover")
    replacement = settingsManager.loadGatherEntry(0)

    interaction = _submit(modal, mins_input="17", backpack_input="42", whirl_fallback_input="true")

    assert settingsManager.loadSettings()["fields"] == ["clover", "rose"]
    assert settingsManager.loadGatherEntry(0) == replacement
    assert "Updated gather-until settings." not in interaction.replies
    assert any("no longer Rose" in text for text in interaction.replies), interaction.replies


def test_goo_form_refuses_when_the_slot_moved_to_another_field(bot):
    _slot(["rose"], 0, goo=True, goo_interval=9)
    modal = _open_form(bot, "Edit Goo Form", "GooFieldModal", 0, "goo")

    settingsManager.setGatherEntryField(0, "clover")
    replacement = settingsManager.loadGatherEntry(0)

    interaction = _submit(modal, goo_input="false", interval_input="30")

    assert settingsManager.loadSettings()["fields"] == ["clover"]
    assert settingsManager.loadGatherEntry(0) == replacement
    assert "Updated goo settings." not in interaction.replies
    assert any("no longer Rose" in text for text in interaction.replies), interaction.replies


def test_pattern_flags_form_refuses_when_the_slot_moved_to_another_field(bot):
    _slot(["rose"], 0, invert_lr=True, invert_fb=True)
    modal = _open_form(bot, "Edit Pattern Form", "PatternFlagsModal", 0, "pattern")

    settingsManager.setGatherEntryField(0, "clover")
    replacement = settingsManager.loadGatherEntry(0)

    interaction = _submit(modal, invert_lr_input="false", invert_fb_input="false")

    assert settingsManager.loadSettings()["fields"] == ["clover"]
    assert settingsManager.loadGatherEntry(0) == replacement
    assert "Updated pattern flags." not in interaction.replies
    assert any("no longer Rose" in text for text in interaction.replies), interaction.replies


def test_a_refused_form_leaves_no_stale_settings_cache(bot):
    from modules.discord_bot import discordBot as module

    _slot(["rose"], 0, mins=7)
    modal = _open_form(bot, "Edit Until Form", "UntilFieldModal", 0, "until")
    assert module.get_cached_settings()["fields"] == ["rose"]

    settingsManager.setGatherEntryField(0, "clover")
    interaction = _submit(modal, mins_input="17", backpack_input="42", whirl_fallback_input="true")

    assert any("no longer Rose" in text for text in interaction.replies), interaction.replies
    # the next command must not be answered from the list the form was opened with
    assert module.get_cached_settings()["fields"] == ["clover"]


def test_a_refused_form_does_not_write_even_if_the_live_read_lies(bot, monkeypatch):
    """The slot can change again between the check and the save, so every save carries the field."""
    _slot(["rose"], 0, mins=7, backpack=85)
    modal = _open_form(bot, "Edit Until Form", "UntilFieldModal", 0, "until")

    settingsManager.setGatherEntryField(0, "clover")
    replacement = settingsManager.loadGatherEntry(0)
    stale = {"fields": ["rose"], "fields_enabled": [True]}
    monkeypatch.setattr(settingsManager, "loadSettings", lambda: stale)

    interaction = _submit(modal, mins_input="17", backpack_input="42", whirl_fallback_input="true")

    assert settingsManager.loadGatherEntry(0) == replacement
    assert "Updated gather-until settings." not in interaction.replies


def test_until_form_still_saves_a_slot_that_holds_the_same_field(bot):
    _slot(["rose"], 0, mins=7, backpack=85, use_whirlwig_fallback=False)
    modal = _open_form(bot, "Edit Until Form", "UntilFieldModal", 0, "until")

    interaction = _submit(modal, mins_input="12.5", backpack_input="42", whirl_fallback_input="true")

    saved = settingsManager.loadGatherEntry(0)
    assert (saved["mins"], saved["backpack"], saved["use_whirlwig_fallback"]) == (12.5, 42, True)
    assert settingsManager.loadSettings()["fields"] == ["rose"]
    assert any("Updated gather-until settings." in text for text in interaction.replies), interaction.replies


def test_until_form_still_creates_an_untouched_placeholder_slot(bot):
    _slot(["rose"], 0, mins=7)
    modal = _open_form(bot, "Edit Until Form", "UntilFieldModal", 2, "until")

    interaction = _submit(modal, mins_input="17", backpack_input="42", whirl_fallback_input="true")

    saved = settingsManager.loadSettings()
    assert saved["fields"] == ["rose", "sunflower", "sunflower"]
    assert settingsManager.loadGatherEntry(2)["mins"] == 17
    assert any("Updated gather-until settings." in text for text in interaction.replies), interaction.replies
