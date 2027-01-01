import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from modules.misc import settingsManager, update

ROOT = Path(__file__).parents[1]


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


@pytest.fixture
def folders(tmp_path):
    installed, shipped = tmp_path / "installed", tmp_path / "shipped"
    names = ("run_macro.command", "src/main.py", "src/modules/misc/update.py", "src/webapp/version.txt",
             "src/webapp/z.js")
    write(installed, {name: "old" for name in names})
    write(shipped, {name: "new" for name in names})
    return installed, shipped


def apply(folders):
    installed, shipped = folders
    update._apply_update_files(str(shipped), str(installed), [], [])


def test_an_update_that_stops_partway_is_offered_again(folders, monkeypatch):
    installed, _ = folders
    copy, copied = shutil.copy2, []

    def fail_at_the_end(src, dst):
        if len(copied) == 4:
            raise OSError("disk full")
        copied.append(dst)
        return copy(src, dst)

    monkeypatch.setattr(update.shutil, "copy2", fail_at_the_end)
    with pytest.raises(OSError):
        apply(folders)
    assert (installed / "src/webapp/version.txt").read_text() == "old"

    monkeypatch.setattr(update.shutil, "copy2", copy)
    apply(folders)
    assert {path.read_text() for path in installed.rglob("*") if path.is_file() and path.suffix != ".json"} == {"new"}


@pytest.fixture
def standalone_update(folders, monkeypatch):
    def no_network(*args, **kwargs):
        raise update.requests.ConnectionError("offline")

    monkeypatch.setattr(update.requests, "get", no_network)
    for root in folders:
        (root / ".gitignore").write_text("")
    return folders


@pytest.fixture
def exported_profile():
    """A profile export as earlier versions wrote it: people still have these files."""
    content = json.dumps({
        "profile_name": "Saved Profile", "export_date": "2026-01-01T00:00:00", "version": "1.5.0",
        "settings": {"movespeed": 29}, "fields": {"sunflower": {"gather_time": 5}}, "generalsettings": {},
    }, indent=2)
    return "Saved Profile.json", content


def test_update_preserves_preset_exports_beside_launcher(standalone_update, storage):
    installed, _ = standalone_update
    assert settingsManager.createItem("preset", "Saved Preset")[0]
    ok, content, filename = settingsManager.exportPreset("saved_preset")
    assert ok, content
    export = installed / filename
    export.write_bytes(content.encode("utf-8"))

    apply(standalone_update)

    assert export.read_bytes() == content.encode("utf-8")


@pytest.mark.parametrize("rename", [None, "my profile copy.json", "my profile copy.JSON"],
                         ids=["download-name", "renamed", "uppercase-extension"])
def test_update_preserves_profile_exports_beside_launcher(standalone_update, exported_profile, rename):
    installed, _ = standalone_update
    filename, content = exported_profile
    export = installed / (rename or filename)
    export.write_bytes(content.encode("utf-8"))

    apply(standalone_update)

    assert export.is_file()
    assert export.read_bytes() == content.encode("utf-8")


def test_update_preserves_a_profile_export_resaved_with_a_byte_order_mark(standalone_update, exported_profile):
    installed, _ = standalone_update
    filename, content = exported_profile
    export = installed / filename
    export.write_bytes(content.encode("utf-8-sig"))

    apply(standalone_update)

    assert export.read_bytes() == content.encode("utf-8-sig")


def test_update_preserves_the_original_profile_export_format(standalone_update):
    installed, _ = standalone_update
    # The first exporter (2572c5e9) wrote version 1.0 without generalsettings.
    original = {
        "profile_name": "a", "export_date": "2025-02-10T15:05:00", "version": "1.0",
        "settings": {"movespeed": 29}, "fields": {"sunflower": {"gather_time": 5}},
    }
    export = installed / "Legacy.json"
    content = json.dumps(original).encode("utf-8")
    export.write_bytes(content)

    apply(standalone_update)

    assert export.is_file()
    assert export.read_bytes() == content


def test_update_leaves_json_it_cannot_classify_within_the_budget(standalone_update, exported_profile, monkeypatch):
    installed, _ = standalone_update
    filename, content = exported_profile
    original = content.encode("utf-8")
    monkeypatch.setattr(update, "_PROFILE_EXPORT_READ_LIMIT", len(original) - 1, raising=False)
    export = installed / filename
    export.write_bytes(original)
    notes = installed / "notes.json"
    notes.write_bytes(b'{"notes":"' + b'a' * len(original) + b'"}')
    write(installed, {"src/obsolete.txt": "retired"})

    apply(standalone_update)

    assert export.read_bytes() == original
    assert notes.is_file()
    assert not (installed / "src/obsolete.txt").exists()


@pytest.mark.parametrize("case", ["unrelated-json", "invalid-json", "invalid-metadata", "invalid-section",
                                  "missing-modern-section", "invalid-legacy-section", "nested"])
def test_update_still_removes_other_obsolete_files(standalone_update, exported_profile, case):
    installed, _ = standalone_update
    filename, content = exported_profile
    if case == "unrelated-json":
        content = '{"feature_enabled": true}'
    elif case == "invalid-json":
        content = '{"feature_enabled":'
    elif case != "nested":
        data = json.loads(content)
        if case == "invalid-metadata":
            data["version"] = 1
        elif case == "invalid-section":
            data["fields"] = []
        elif case == "missing-modern-section":
            del data["generalsettings"]
        else:
            data.update(version="1.0", generalsettings=[])
        content = json.dumps(data)
    else:
        filename = f"src/{filename}"
    write(installed, {filename: content, "src/obsolete.txt": "retired"})

    apply(standalone_update)

    assert not (installed / filename).exists()
    assert not (installed / "src/obsolete.txt").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell")
def test_the_running_launcher_is_not_changed_under_the_shell(folders):
    installed, shipped = folders
    launcher = installed / "run_macro.command"
    launcher.write_text("echo ready\nread -r _\necho finished\n")
    (shipped / "run_macro.command").write_text("# a longer first line\necho wrong\n" * 9)
    shell = subprocess.Popen(["/bin/bash", str(launcher)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
    try:
        assert shell.stdout.readline() == "ready\n"
        apply(folders)
        output, _ = shell.communicate("go\n", timeout=10)
    finally:
        shell.kill()
    assert output == "finished\n"
    assert not list(installed.glob("*.new"))
    # The unzipped file isn't executable, and Terminal won't open one that isn't.
    assert os.access(launcher, os.X_OK)


def test_an_older_windows_launcher_stops_in_the_new_file():
    """cmd reopens a batch file after each command and goes on at the byte it had reached."""
    text = (ROOT / "run_macro.bat").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    guard = text.index(b"if not defined FUZZY_LAUNCHER_STARTED exit /b")
    start = text.index(b'"%PYTHON_EXE%" main.py')
    assert text.index(b'set "FUZZY_LAUNCHER_STARTED=1"') < guard < start
    # Where 1.4.1, main between them, and 1.5.0a go on after main.py closes.
    assert max(1989, 1998, 2211) <= guard
    # They must land in a comment or at the start of a line. The rest of a cut command would run as one of its own.
    for offset in (1989, 1998, 2211):
        line = text.rindex(b"\n", 0, offset) + 1
        assert offset == line or text.startswith(b":: ", line)
    # Later versions are safe because the last line holds everything this copy still has to do.
    assert re.fullmatch(rb'"%PYTHON_EXE%" main\.py & \(if errorlevel 1 pause\) & \(if not errorlevel 0 pause\) & exit /b\r\n', text[start:])


def test_the_backup_stores_ai_models_without_compressing_them(tmp_path):
    installed, backup = tmp_path / "installed", tmp_path / "backup.zip"
    models = {"src/data/models/bee.onnx", "src/data/models/token.mlmodelc/weights/weight.bin"}
    write(installed, {name: "a" * 1000 for name in models | {"src/main.py"}})

    update._create_backup(str(installed), str(backup), [], [])

    with zipfile.ZipFile(backup) as archive:
        stored = {item.filename for item in archive.infolist() if item.compress_type == zipfile.ZIP_STORED}
        assert {name.replace(os.sep, "/") for name in stored} == models
        assert all(archive.read(item) == b"a" * 1000 for item in archive.infolist())
