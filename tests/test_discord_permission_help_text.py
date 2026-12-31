import ast
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
CONFIG = ROOT / "src/webapp/htmlImports/tabs/config.html"
DEFAULTS = ROOT / "src/modules/misc/settings_defaults.py"

# The settings page is the only place a user sees the permission boxes, so the text above them has to say
# that a blank Public Info box still allows /help and /ping, and that any other blank box denies the
# category. The boxes themselves list only their commands; repeating the warning under each one made
# the page hard to read.
WARNINGS = ("public info", "blank", "deny")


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


def permission_section_heading():
    page = CONFIG.read_text(encoding="utf-8")
    # The heading is the text between the section title and the code that draws the boxes.
    return page.split('"Bot Command Permissions",', 1)[1].split("discordPermissionCategories.map", 1)[0]


def test_the_permission_heading_says_that_blank_public_info_stays_open_and_other_blank_categories_deny():
    lowered = permission_section_heading().lower()
    for phrase in WARNINGS:
        assert phrase in lowered, f"the permission heading does not mention {phrase!r}"
    assert "user ids" in lowered


def test_the_boxes_do_not_repeat_the_blank_warning():
    # The first box has said "Leave blank" since before this test existed; the others stay short.
    for setting, desc in permission_entries().items():
        if setting == "discord_permission_public_info_ids":
            continue
        assert "leave blank" not in desc.lower(), f"{setting} repeats the heading: {desc}"
        assert "deny" not in desc.lower(), f"{setting} repeats the heading: {desc}"


def test_every_shipped_permission_setting_has_a_box_on_the_settings_page():
    assert shipped_permission_settings() == set(permission_entries())
