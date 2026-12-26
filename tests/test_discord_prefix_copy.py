import asyncio
from types import SimpleNamespace

import pytest

from modules.discord_bot import legacyCommands


@pytest.mark.parametrize("reply", ["view", "modal", "text"])
@pytest.mark.parametrize("legacy", [False, True])
def test_prefix_replies_explain_unavailable_controls(monkeypatch, reply, legacy):
    sent = []

    async def send(content, **kwargs):
        sent.append(content)

    monkeypatch.setattr(legacyCommands, "IS_LEGACY", legacy)
    response = legacyCommands.InteractionResponse(SimpleNamespace(send=send))
    if reply == "modal":
        asyncio.run(response.send_modal(object()))
    elif reply == "view":
        asyncio.run(response.send_message("Settings", view=object()))
    else:
        asyncio.run(response.send_message("Settings"))

    assert response.is_done()
    (text,) = sent
    if reply == "text":
        assert text == "Settings"
    else:
        assert "aren't available in Prefix mode" in text
        assert "macOS" not in text
        assert "GUI" in text and "`fuzz!help`" in text
        if reply == "view":
            assert text.startswith("Settings\n")
