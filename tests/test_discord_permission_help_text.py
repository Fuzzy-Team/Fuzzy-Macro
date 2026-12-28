import ast
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
CONFIG = ROOT / "src/webapp/htmlImports/tabs/config.html"
DEFAULTS = ROOT / "src/modules/misc/settings_defaults.py"

# The settings page is the only place a user sees the permission boxes, so each one has to say
# that leaving it empty is not a restriction. The bot reads an empty box as "everyone".
WARNINGS = ("blank", "everyone who can message the bot")


def permission_entries():
    page = CONFIG.read_text(encoding="utf-8")
    section = page.split("const discordPermissionCategories = [", 1)[1].split("];", 1)[0]
    entries = re.findall(r'\[\s*"(discord_permission_\w+)",\s*"[^"]*",\s*"((?:[^"\\]|\\.)*)",?\s*\]', section)
    assert entries, "could not find the permission category list on the settings page"
    return dict(entries)


def shipped_permission_settings():
    tree = ast.parse(DEFAULTS.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "DEFAULT_GENERAL_SETTINGS" for t in node.targets):
            return {key.value for key in node.value.keys if str(key.value).startswith("discord_permission_")}
    raise AssertionError("DEFAULT_GENERAL_SETTINGS was not found in " + DEFAULTS.name)


def test_every_permission_box_says_that_blank_allows_everyone():
    for setting, desc in permission_entries().items():
        lowered = desc.lower()
        for word in WARNINGS:
            assert word in lowered, f"{setting} description does not mention {word!r}: {desc}"


def test_every_shipped_permission_setting_has_a_box_on_the_settings_page():
    assert shipped_permission_settings() == set(permission_entries())


def test_the_permission_section_heading_also_names_the_shared_server_risk():
    page = CONFIG.read_text(encoding="utf-8")
    heading = page.split('"Bot Command Permissions",', 1)[1].split("discordPermissionCategories.map", 1)[0]
    assert "everyone who can message the bot" in heading
    assert "user IDs" in heading
