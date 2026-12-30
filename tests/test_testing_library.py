"""Offline checks for the shared installer. All updates run in temporary installations."""
import base64
import hashlib
import io
import json
import shutil
import subprocess
import sys
import zipfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

import recover
from modules.misc import testing_library as library, update


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "ROOT", tmp_path)
    write(tmp_path, "src/webapp/version.txt", "1.5.1")
    write(tmp_path, "src/main.py", "# main")
    write(tmp_path, "src/modules/misc/update.py", "# update")
    write(tmp_path, "src/modules/misc/testing_library.py", "# library")
    write(tmp_path, "settings/profiles/main/settings.txt", "my profile")
    write(tmp_path, "settings/profiles/main/.migration_version", "1")
    write(tmp_path, "settings/patterns/custom.py", "# customized")
    library.active.cache_clear()
    yield tmp_path
    library.active.cache_clear()
    sys.modules.pop("_fuzzy_feature_sample", None)


def item(name, **options):
    return dict(id=name, code=name.upper() + "-1", name=name.title(), api=1, **options)


@pytest.mark.parametrize("left,right,reason", [
    ({"conflicts": ["b"]}, {}, "conflicts"),
    ({}, {"conflicts": ["a"]}, "conflicts"),
    ({"requires": ["c"]}, {}, "requires"),
    ({"requires": ["b"]}, {"requires": ["a"]}, "Circular"),
    ({"exclusive": ["gather"]}, {"exclusive": ["gather"]}, "conflicts"),
    ({"withdrawn": True}, {}, "withdrawn"),
    ({"min_version": "1.5.1"}, {}, "newer"),
    ({"min_python": "3.99"}, {}, "Python"),
    ({"platforms": ["other"]}, {}, "operating system"),
])
def test_bad_selection(left, right, reason):
    data = {"tests": [item("a", **left), item("b", **right)]}
    with pytest.raises(ValueError, match=reason):
        library.resolve(data, ["A-1", "B-1"], "1.5.1b")


def test_dependency_order_and_blocked_triples():
    data = {"tests": [item("a", requires=["b"]), item("b"), item("c")], "blocked": [["a", "b", "c"]]}
    assert [t["id"] for t in library.resolve(data, ["A-1", "B-1"], "1.0.0")] == ["b", "a"]
    with pytest.raises(ValueError, match="cannot run together"):
        library.resolve(data, ["A-1", "C-1", "B-1"], "1.0.0")
    with pytest.raises(ValueError, match="only one"):
        library.resolve(data, ["B-1", "B-1"], "1.0.0")


def archive(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, payload in files.items():
            z.writestr(name, payload)
    return buf.getvalue()


@pytest.fixture
def sign(monkeypatch):
    key = Ed25519PrivateKey.generate()
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    monkeypatch.setattr(library, "PUBLIC_KEY", base64.b64encode(raw).decode())

    def signed(tests, sequence=1):
        payload = json.dumps(dict(library.EMPTY, sequence=sequence, tests=tests)).encode()
        return json.dumps({"payload": base64.b64encode(payload).decode(),
                           "signature": base64.b64encode(key.sign(payload)).decode()}).encode()

    return signed


def sample():
    t = item("sample")
    payload = archive({"sample/entry.py": "ACTIONS = {'ping': lambda: 42}",
                       "sample/feature.json": json.dumps(t), "sample/panel.js": "// panel"})
    t.update(commit="a" * 40, size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
    return t, payload


def test_signed_install_and_cached_toggles(root, sign, monkeypatch):
    t, payload = sample()
    requests = []

    def fetch(name, limit):
        requests.append(name)
        return sign([t]) if name == "catalog.json" else payload

    monkeypatch.setattr(library, "_get", fetch)
    assert library.library(True)["tests"][0]["cached"] is False
    library.apply(["SAMPLE-1"], 1, [], "beta")
    assert recover.begin_launch(root)
    assert library.active()["sample"].ACTIONS["ping"]() == 42
    assert library.panels() == [{"id": "sample", "js": "// panel"}]
    assert library.report()["tests"][0]["commit"] == "a" * 40
    recover.ready(root)
    assert requests == ["catalog.json", "catalog.json", "packages/" + t["sha256"] + ".zip"]
    requests.clear()
    with pytest.raises(ValueError, match="selection changed"):
        library.apply([], 1, [], "stable")
    library.apply([], 1, ["SAMPLE-1"], "stable")
    recover.begin_launch(root)
    recover.ready(root)
    library.apply(["SAMPLE-1"], 1, [], "stable")
    assert library.channel() == "beta"
    assert not requests


def test_authenticity_and_replay(root, sign, monkeypatch):
    t, payload = sample()
    path = recover.folder(root) / "catalog.json"
    recover.write(path, sign([t], 2))
    bad = json.loads(sign([t], 3))
    bad["payload"] = json.loads(sign([], 3))["payload"]
    for data in (json.dumps(bad).encode(), sign([], 1), sign([dict(t, commit="c"*40)], 3)):
        monkeypatch.setattr(library, "_get", lambda *args: data)
        with pytest.raises(ValueError):
            library.catalog(True)
        assert library.catalog()["sequence"] == 2
    monkeypatch.setattr(library, "_get", lambda *args: payload[:-1] + b"x")
    with pytest.raises(ValueError, match="verification failed"):
        library.package(t, True)
    assert not library.cached(t).exists()
    assert recover.state(root) == {"enabled": []}


@pytest.mark.parametrize("name", ["other/module.py", "sample/../main.py", "sample/entry.pyc",
                                  "sample/a\\b", "sample/c:foo", "sample/.git/config"])
def test_package_stays_in_its_folder(root, name):
    # ZipFile normalizes backslashes on Windows when writing. Keep the actual
    # malformed name in both the local header and the central directory.
    safe_name = name.replace("\\", "~")
    payload = archive({safe_name: ""}).replace(safe_name.encode(), name.encode())
    with pytest.raises(ValueError):
        library.unpack(item("sample"), payload, root)


def test_interrupted_launch_restores_and_keeps_edits(root):
    recover.prepare(root, {"enabled": ["X-1"]})
    assert recover.begin_launch(root)
    name = "settings/profiles/main/settings.txt"
    write(root, name, "changed")
    write(root, "settings/profiles/new/settings.txt", "new")
    assert not recover.begin_launch(root)
    assert recover.state(root)["enabled"] == []
    assert (root / name).read_text() == "my profile"
    saved = next(recover.folder(root).glob("preserved-*"))
    assert (saved / name).read_text() == "changed"
    assert (saved / "settings/profiles/new/settings.txt").read_text() == "new"


def test_downgrade_uses_compatible_snapshot_and_restores_newer_profile(root, monkeypatch):
    recover.prepare(root, {"enabled": [], "channel": "nightly"})
    recover.begin_launch(root)
    recover.ready(root)
    name = "settings/profiles/main/settings.txt"
    write(root, name, "newer")
    write(root, "settings/profiles/main/.migration_version", "2")
    update._create_backup(str(root), str(root / "backup_macro.zip"), [], [".git"])
    with zipfile.ZipFile(root / "backup_macro.zip") as z:
        assert not any("data/user/updates" in entry for entry in z.namelist())
    target = root / "download"
    write(target, "src/modules/misc/testing_library.py", "# library")
    write(target, "src/modules/misc/macro_profile.py", "class Store:\n    MIGRATIONS = ('one',)")
    monkeypatch.setattr(update, "msgBoxOkCancel", lambda *args: True)
    update._record_build(str(root), str(target), {"version": "1.5.0", "channel": "stable"})
    assert (root / name).read_text() == "my profile"
    write(root, "src/main.py", "broken")
    write(root, "src/modules/misc/macro_profile.py", "# added")
    assert not recover.begin_launch(root)
    assert (root / name).read_text() == "newer"
    assert (root / "src/main.py").read_text() == "# main"
    assert not (root / "src/modules/misc/macro_profile.py").exists()


def test_recovery_cli_survives_missing_app_and_respects_lock(root):
    recover.prepare(root, {"enabled": ["A-1"]})
    helper = recover.folder(root) / "recover.py"
    shutil.move(str(root / "src/main.py"), str(root / "unavailable"))
    command = [sys.executable, "-S", str(helper), "disable"]
    with recover.acquire(root):
        result = subprocess.run(command, capture_output=True)
        assert result.returncode and b"Close Fuzzy" in result.stderr
    subprocess.run(command, check=True)
    assert recover.state(root)["enabled"] == []
    subprocess.run(command[:-1] + ["restore"], check=True)
    assert recover.state(root) == {"enabled": []}


def test_channel_switch_and_first_install(root):
    write(root, "src/webapp/build.json", json.dumps({"commit": "b"*40}))
    assert library.initialize("beta")["build"]["commit"] == "b"*40
    assert library.initialize("stable")["channel"] == "beta"
    target = {"version": "1.5.0", "channel": "stable"}
    assert not update._available(root, target)
    assert update._available(root, target, switching=True)
    assert update._available(root, dict(target, channel="nightly", sha256="a"*64))
    releases = [{"tag_name": tag} for tag in ("1.4.2", "1.5.1c", "nightly", "1.5.1b", "1.5.0")]
    assert update._select_release(releases, "beta")["tag_name"] == "1.5.1c"
    assert update._select_release(releases, "stable")["tag_name"] == "1.5.0"


def test_graduated_feature_runs_once_without_a_download(root, sign, monkeypatch):
    t, payload = sample()
    write(root, "features/bundled.json", '["sample"]')
    write(root, "features/sample/feature.json", json.dumps(item("sample")))
    write(root, "features/sample/entry.py", "SOURCE = 'bundled'")
    recover.write(recover.folder(root) / "catalog.json", sign([t]))
    assert library.library()["tests"] == []
    assert library.active()["sample"].SOURCE == "bundled"
    with pytest.raises(ValueError, match="only one"):
        library.apply(["SAMPLE-1"], 1, [], "stable")
    assert not library.cached(t).exists()


def test_managed_install_waits_for_the_official_release_asset(root, monkeypatch):
    release = {"tag_name": "1.5.2", "assets": []}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return [release]

    monkeypatch.setattr(update.requests, "get", lambda *a, **kw: Response())
    with pytest.raises(ValueError, match="not ready"):
        update._target(root, "stable")
    name = "Fuzzy-Macro-1.5.2.zip"
    asset = {"name": name, "state": "uploaded", "digest": "sha256:" + "c"*64,
             "browser_download_url": update.RELEASE_DOWNLOAD_PREFIX + "1.5.2/" + name}
    release["assets"].append(asset)
    assert update._target(root, "stable")["sha256"] == "c"*64
    asset["browser_download_url"] = "https://example.com/" + name
    with pytest.raises(ValueError, match="not ready"):
        update._target(root, "stable")


def test_corrupt_cache_does_not_bypass_withdrawal_on_redownload(root, sign, monkeypatch):
    t, payload = sample()
    recover.write(recover.folder(root) / "catalog.json", sign([t]))
    recover.write(library.cached(t), b"damaged")
    assert not library.library()["tests"][0]["cached"]
    monkeypatch.setattr(library, "_get", lambda *args: sign([dict(t, withdrawn=True)], 2))
    with pytest.raises(ValueError, match="catalog changed"):
        library.apply(["SAMPLE-1"], 1, [], "stable")
    assert not recover.state(root)["enabled"]


def test_revision_notice_keeps_pins_and_excludes_unlisted_or_incompatible(root, sign):
    t, _ = sample()
    revisions = [t, dict(t, code="SAMPLE-2", visibility="public"),
                 dict(t, code="SAMPLE-3", visibility="unlisted"),
                 dict(t, code="SAMPLE-4", visibility="public", min_version="2.0.0")]
    recover.write(recover.folder(root) / "catalog.json", sign(revisions))
    recover.save(root, {"enabled": ["SAMPLE-1"]})
    assert library.selection_notice(False).endswith("SAMPLE-2")
    assert recover.state(root)["enabled"] == ["SAMPLE-1"]
    t["withdrawn"] = True
    recover.write(recover.folder(root) / "catalog.json", sign(revisions, 2))
    assert "withdrawn" in library.selection_notice(False)
