"""Packaging and publishing for the Testing Library, against a local stand-in for the GitHub repository."""
import argparse
import base64
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".github/scripts"))
import publish  # noqa: E402

META = {"id": "red_ai", "prefix": "RED-AI", "name": "Red AI", "summary": "Plays the field.", "icon": "red_boost_token",
        "instructions": "Pick a field.", "issues": ["Quests keep their pattern."], "api": 1, "platforms": ["darwin", "win32"],
        "requires": [], "conflicts": [], "exclusive": ["movement"], "min_version": "1.5.1", "min_python": "3.7"}
APP = {".fuzzignore": "tests/\n.fuzzignore\nfeatures/*\n", ".gitignore": "*.pyc\n", ".gitattributes": "*.bat text eol=crlf\n",
       "beesmas.txt": "", "run_macro.command": "#!/bin/sh\n", "run_macro.bat": "@echo off\npause\n", "src/main.py": "",
       "src/modules/misc/update.py": "", "src/webapp/version.txt": "1.5.1\n", "tests/test_a.py": "",
       "src/webapp/assets/items/red_boost_token.png": "png"}


@pytest.fixture(scope="module")
def key(tmp_path_factory):
    path = tmp_path_factory.mktemp("key") / "key.pem"
    try:
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(path)],
                       check=True, capture_output=True)
        text = path.read_text()
        publish.sign(b"test", text)
    except (OSError, subprocess.CalledProcessError, publish.PublishError):
        pytest.skip("This OpenSSL can't sign with Ed25519")
    return text


class Repository:
    """A checkout whose origin is a bare repository that allows the same fetches as GitHub."""

    def __init__(self, folder, template=None):
        self.origin, self.work = folder / "origin.git", folder / "work"
        if template:
            shutil.copytree(str(template.origin), str(self.origin))
            shutil.copytree(str(template.work), str(self.work))
            self.git("remote", "set-url", "origin", self.origin.as_uri())
            return
        self.git("init", "-q", "--bare", "-b", "main", str(self.origin), cwd=folder)
        self.git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=self.origin)
        self.git("config", "uploadpack.allowFilter", "true", cwd=self.origin)
        self.git("init", "-q", "-b", "main", str(self.work), cwd=folder)
        self.git("remote", "add", "origin", self.origin.as_uri())
        self.commit(APP)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=str(cwd or self.work), check=True, capture_output=True).stdout

    def commit(self, files, branch="main"):
        for path, content in files.items():
            target = self.work / path
            if content is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                 "commit", "-q", "--allow-empty", "-m", "change")
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return self.git("rev-parse", "HEAD").decode().strip()

    def feature(self, entry="VALUE = 1\n", files=None, **changes):
        meta = {**META, **changes}
        root = f"features/{meta['id']}/"
        return self.commit({root + "feature.json": json.dumps(meta), root + "entry.py": entry,
                            **{root + path: content for path, content in (files or {}).items()}})

    def published(self, path):
        return self.git("cat-file", "blob", f"distribution:{path}", cwd=self.origin)

    def envelope(self):
        return json.loads(self.published("catalog.json"))

    def catalog(self):
        return json.loads(base64.b64decode(self.envelope()["payload"]))


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    return Repository(tmp_path_factory.mktemp("template"))


@pytest.fixture
def repo(tmp_path, template, monkeypatch):
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    repository = Repository(tmp_path, template)
    monkeypatch.chdir(repository.work)
    return repository


@pytest.fixture
def actions(repo, key, monkeypatch):
    """The environment of an official workflow run, with checks that passed."""
    for name, value in {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": publish.REPOSITORY,
                        "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
                        "CATALOG_SIGNING_KEY": key}.items():
        monkeypatch.setenv(name, value)
    repo.runs = [{"id": 1, "status": "completed", "conclusion": "success"}]

    def github(path):
        if not path:
            return {"default_branch": "main"}
        commit = path.split("head_sha=")[1].split("&")[0]
        return {"workflow_runs": [{"head_sha": commit, "head_branch": "main", "event": "push",
                                   "head_repository": {"full_name": publish.REPOSITORY}, **item}
                                  for item in repo.runs]}

    monkeypatch.setattr(publish, "github", github)
    monkeypatch.setattr(publish, "download", lambda url, limit: repo.published(url[len(publish.RAW):]))
    monkeypatch.setattr(publish.time, "sleep", lambda seconds: None)
    return repo


def manage(action, target="", reason="It broke"):
    publish.manage_command(argparse.Namespace(action=action, target=target, reason=reason))


def publish_test(commit, feature="red_ai", visibility="unlisted"):
    publish.test_command(argparse.Namespace(commit=commit, feature=feature, visibility=visibility))


def nightly():
    publish.nightly_command(None)


def names(package):
    return zipfile.ZipFile(io.BytesIO(package)).namelist()


# Packaging

def test_feature_package_has_one_folder_without_developer_files(repo):
    commit = repo.feature(files={"panel.html": "<p>", "tests/test_x.py": "", "README.md": "", "models/a.json": "{}"})
    meta, package = publish.package_feature(commit, "red_ai")
    assert meta == META
    assert names(package) == ["red_ai/entry.py", "red_ai/feature.json", "red_ai/models/a.json", "red_ai/panel.html"]


def test_package_depends_only_on_the_files(repo):
    first = publish.package_feature(repo.feature(), "red_ai")[1]
    assert publish.package_feature(repo.commit({"beesmas.txt": "x"}), "red_ai")[1] == first
    assert publish.package_feature(repo.feature(entry="VALUE = 2\n"), "red_ai")[1] != first


def test_package_uses_the_commit_and_ignores_local_edits(repo):
    commit = repo.feature()
    (repo.work / "features/red_ai/entry.py").write_text("LOCAL = 1\n")
    package = publish.package_feature(commit, "red_ai")[1]
    assert zipfile.ZipFile(io.BytesIO(package)).read("red_ai/entry.py") == b"VALUE = 1\n"


@pytest.mark.parametrize("change", [
    {"api": 2}, {"api": True}, {"prefix": "red"}, {"prefix": "RED-2"}, {"name": " "}, {"issues": None}, {"issues": [1]}, {"changes": []},
    {"icon": "../secret"}, {"icon": "missing_item"}, {"min_version": "1.5"}, {"min_python": "4.0"},
    {"platforms": ["linux"]}, {"platforms": []}, {"requires": ["red_ai"]}, {"exclusive": ["a", "a"]},
    {"requires": ["other"], "conflicts": ["other"]}, {"requires": "other"}, {"requires": [["other"]]},
    {"code": "RED-AI-9"}, {"withdrawn": False},
])
def test_bad_metadata_is_refused(repo, change):
    with pytest.raises(publish.PublishError):
        publish.package_feature(repo.feature(**change), "red_ai")


def test_feature_id_must_match_its_folder(repo):
    repo.feature()
    commit = repo.commit({"features/other/feature.json": json.dumps(META), "features/other/entry.py": ""})
    with pytest.raises(publish.PublishError, match="like its folder"):
        publish.package_feature(commit, "other")
    for feature in ("../src", "missing", "Red_AI", ""):
        with pytest.raises(publish.PublishError):
            publish.package_feature(commit, feature)


def test_optional_metadata_can_be_left_out(repo):
    meta = {key: META[key] for key in ("id", "prefix", "name", "summary", "instructions", "api")}
    commit = repo.commit({"features/red_ai/feature.json": json.dumps(meta), "features/red_ai/entry.py": ""})
    assert publish.package_feature(commit, "red_ai")[0] == meta


def test_broken_code_is_refused(repo):
    with pytest.raises(publish.PublishError, match="Python 3.7"):
        publish.package_feature(repo.feature(entry="def broken(:\n"), "red_ai")


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Older parsers accept some newer syntax")
def test_code_must_run_on_the_oldest_supported_python(repo):
    walrus = "if (value := 1):\n    pass\n"
    with pytest.raises(publish.PublishError, match="Python 3.7"):
        publish.package_feature(repo.feature(entry=walrus), "red_ai")
    publish.package_feature(repo.feature(entry=walrus, min_python="3.8"), "red_ai")


def test_links_are_refused(repo):
    repo.feature()
    blob = repo.git("rev-parse", "HEAD:beesmas.txt").decode().strip()
    repo.git("update-index", "--add", "--cacheinfo", f"120000,{blob},features/red_ai/link")
    tree = repo.git("write-tree").decode().strip()
    commit = repo.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit-tree", tree, "-m", "link")
    with pytest.raises(publish.PublishError, match="link"):
        publish.package_feature(commit.decode().strip(), "red_ai")


@pytest.mark.parametrize("paths", [
    ["A.py", "a.py"], ["Data/a", "data/b"], ["a:b"], ["a\\b"], ["../a"], ["nul.txt"], ["a. "], ["x/.git/config"],
])
def test_unsafe_names_are_refused(paths):
    with pytest.raises(publish.PublishError):
        publish.check_paths(paths)


def test_nightly_ships_what_a_release_would(repo):
    commit = repo.feature()
    version, package = publish.package_nightly(commit)
    shipped = names(package)
    assert version == "1.5.1"
    assert {name.split("/")[0] for name in shipped} == {publish.NIGHTLY_FOLDER}
    assert publish.NIGHTLY_FOLDER + "/src/main.py" in shipped
    assert not [name for name in shipped if "/tests/" in name or "/features/" in name or ".fuzzignore" in name]
    # The same line endings as a release, on every computer that builds it
    archive = zipfile.ZipFile(io.BytesIO(package))
    assert archive.read(publish.NIGHTLY_FOLDER + "/run_macro.bat") == b"@echo off\r\npause\r\n"
    assert archive.read(publish.NIGHTLY_FOLDER + "/run_macro.command") == b"#!/bin/sh\n"


def test_a_graduated_feature_ships_with_the_macro(repo):
    repo.feature(id="other", prefix="OTHER")
    repo.feature()
    commit = repo.commit({".fuzzignore": APP[".fuzzignore"] + "!features/red_ai/\n"})
    folders = {name.split("/")[2] for name in names(publish.package_nightly(commit)[1]) if "/features/" in name}
    assert folders == {"red_ai"}


def test_the_real_fuzzignore_leaves_out_features():
    assert "features/*" in (ROOT / ".fuzzignore").read_text(encoding="utf-8").splitlines()


# Publishing

def test_publish_update_and_withdraw(actions):
    manage("initialize")
    assert actions.catalog() == {"schema": 1, "sequence": 1, "tests": [], "nightly": None, "blocked": []}

    first = actions.feature()
    publish_test(first)
    test = actions.catalog()["tests"][0]
    package = actions.published(f"packages/{test['sha256']}.zip")
    assert test == {**META, **publish.identity(first, package), "code": "RED-AI-1", "withdrawn": False,
                    "visibility": "unlisted"}

    publish_test(actions.feature(entry="VALUE = 2\n"), visibility="public")
    manage("withdraw", "RED-AI-2")
    with pytest.raises(publish.PublishError, match="withdrawn as RED-AI-2"):
        publish_test(actions.commit({"beesmas.txt": "x"}))
    publish_test(actions.feature(entry="VALUE = 3\n"))
    catalog = actions.catalog()
    assert [(test["code"], test["withdrawn"]) for test in catalog["tests"]] == [
        ("RED-AI-1", False), ("RED-AI-2", True), ("RED-AI-3", False)]
    assert catalog["tests"][0] == test
    assert catalog["sequence"] == 5
    # Earlier packages stay available
    assert actions.published(f"packages/{test['sha256']}.zip") == package


def test_same_files_only_change_visibility(actions):
    manage("initialize")
    publish_test(actions.feature())
    before = actions.catalog()["tests"][0]
    commit = actions.commit({"beesmas.txt": "x"})
    with pytest.raises(publish.PublishError, match="already published as RED-AI-1"):
        publish_test(commit)
    publish_test(commit, visibility="public")
    assert actions.catalog()["tests"] == [{**before, "visibility": "public"}]


def test_requirements_must_be_published_and_not_circular(actions):
    manage("initialize")
    commit = actions.feature(requires=["base"])
    with pytest.raises(publish.PublishError, match="Publish base first"):
        publish_test(commit)
    publish_test(actions.feature(id="base", prefix="BASE"), "base")
    publish_test(commit)
    with pytest.raises(publish.PublishError, match="Circular"):
        publish_test(actions.feature(id="base", prefix="BASE", requires=["red_ai"]), "base")


def test_a_prefix_belongs_to_one_feature(actions):
    manage("initialize")
    publish_test(actions.feature())
    with pytest.raises(publish.PublishError, match="ties the prefix"):
        publish_test(actions.feature(id="other"), "other")
    with pytest.raises(publish.PublishError, match="ties the prefix"):
        publish_test(actions.feature(prefix="RED"))


def test_failed_download_keeps_the_catalog_and_can_be_retried(actions, monkeypatch):
    manage("initialize")
    before = actions.published("catalog.json")
    commit = actions.feature()
    with monkeypatch.context() as patch:
        patch.setattr(publish, "download", lambda url, limit: b"wrong")
        with pytest.raises(publish.PublishError, match="catalog has not changed"):
            publish_test(commit)
    assert actions.published("catalog.json") == before
    publish_test(commit)
    assert actions.catalog()["tests"][0]["code"] == "RED-AI-1"


def test_changed_catalog_or_other_key_is_refused(actions, monkeypatch):
    manage("initialize")
    commit = actions.feature()
    envelope = actions.envelope()
    payload = json.dumps({**actions.catalog(), "sequence": 99}).encode()
    branch = publish.Distribution(publish.signing_key()).fetch()
    branch.push({"catalog.json": json.dumps({**envelope, "payload": base64.b64encode(payload).decode()}).encode()}, "x")
    with pytest.raises(publish.PublishError, match="not signed"):
        publish_test(commit)
    monkeypatch.setenv("CATALOG_SIGNING_KEY", "not a key")
    with pytest.raises(publish.PublishError):
        publish_test(commit)


def test_initialize_never_replaces_a_catalog(actions):
    with pytest.raises(publish.PublishError, match="initialize"):
        publish_test(actions.feature())
    manage("initialize")
    with pytest.raises(publish.PublishError, match="already exists"):
        manage("initialize")


def test_outdated_push_is_refused(actions):
    manage("initialize")
    stale = publish.Distribution(publish.signing_key()).fetch()
    publish_test(actions.feature())
    with pytest.raises(publish.PublishError, match="push"):
        stale.push({"catalog.json": b"{}"}, "Stale")


def test_block_and_unblock(actions):
    manage("initialize")
    publish_test(actions.feature())
    publish_test(actions.feature(id="other", prefix="OTHER"), "other")
    manage("block", "red_ai, other")
    assert actions.catalog()["blocked"] == [["other", "red_ai"]]
    for target in ("red_ai", "red_ai,missing", "other,red_ai"):
        with pytest.raises(publish.PublishError):
            manage("block", target)
    manage("unblock", "other,red_ai")
    assert actions.catalog()["blocked"] == []


def test_changes_need_a_reason(actions):
    manage("initialize")
    with pytest.raises(publish.PublishError, match="reason"):
        manage("withdraw", "RED-AI-1", reason=" ")


def test_nightly_publishes_once_per_change(actions):
    manage("initialize")
    commit = actions.commit({"src/main.py": "A = 1\n"})
    nightly()
    record = actions.catalog()["nightly"]
    assert (record["version"], record["commit"]) == ("1.5.1", commit)
    assert set(record) == {"version", "date", "commit", "sha256", "size"}
    # Tests and features aren't part of a nightly
    actions.commit({"tests/test_a.py": "A = 1\n"})
    actions.feature()
    nightly()
    assert actions.catalog()["nightly"] == record


def test_withdrawn_nightly_stays_withdrawn(actions):
    manage("initialize")
    nightly()
    manage("withdraw-nightly")
    nightly()
    assert actions.catalog()["nightly"] is None
    commit = actions.commit({"src/main.py": "FIXED = 1\n"})
    nightly()
    assert actions.catalog()["nightly"]["commit"] == commit


@pytest.mark.parametrize("runs", [
    [],
    [{"id": 1, "status": "in_progress", "conclusion": None}],
    [{"id": 1, "status": "completed", "conclusion": "failure"}],
    # The newest run counts, in whatever order GitHub lists them
    [{"id": 1, "status": "completed", "conclusion": "success"}, {"id": 2, "status": "completed", "conclusion": "failure"}],
    [{"id": 1, "status": "completed", "conclusion": "success", "head_sha": "0" * 40}],
])
def test_nightly_needs_passing_checks_for_its_commit(actions, runs):
    manage("initialize")
    actions.runs = runs
    nightly()
    assert actions.catalog()["nightly"] is None


@pytest.mark.parametrize("name, value", [
    ("GITHUB_REPOSITORY", "someone/Fuzzy-Macro"), ("GITHUB_REF", "refs/heads/feature"),
    ("GITHUB_REF", "refs/tags/main"), ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_ACTIONS", ""),
])
def test_publishing_only_runs_from_official_main(actions, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    for action in (lambda: manage("initialize"), nightly, lambda: publish_test("a" * 40)):
        with pytest.raises(publish.PublishError, match="only runs"):
            action()


def test_resolve_pins_an_official_branch(actions, monkeypatch, tmp_path):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    commit = actions.feature()
    publish.resolve_command(argparse.Namespace(branch="main", feature="red_ai"))
    assert output.read_text() == f"commit={commit}\n"
    for branch in ("missing", "*", commit):
        with pytest.raises(publish.PublishError, match="no branch"):
            publish.resolve_command(argparse.Namespace(branch=branch, feature="red_ai"))


@pytest.mark.parametrize("change", [
    {"head_repository": {"full_name": "other/Fuzzy-Macro"}}, {"head_repository": None},
    {"head_branch": "other"}, {"event": "pull_request_target"}, {"head_sha": "0" * 40},
    {"conclusion": "failure"}, {"status": "in_progress"},
])
def test_publish_refuses_unrelated_or_failed_checks(actions, change, monkeypatch, tmp_path):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    actions.feature()
    actions.runs[0].update(change)
    with pytest.raises(publish.PublishError, match="Run Checks"):
        publish.resolve_command(argparse.Namespace(branch="main", feature="red_ai"))
    assert not output.exists()


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch"])
def test_branch_checks_are_accepted_only_for_features(actions, event):
    commit = actions.feature()
    actions.runs[0].update(event=event, head_branch="feat/red-ai")
    assert publish.checks_problem(commit, "feat/red-ai", feature=True) is None
    assert publish.checks_problem(commit, "feat/red-ai") == "its checks have not started"


def test_the_macro_accepts_what_is_published(actions, key, monkeypatch, tmp_path):
    pytest.importorskip("cryptography")
    from modules.misc import testing_library
    manage("initialize")
    publish_test(actions.feature(platforms=[sys.platform] if sys.platform in ("darwin", "win32") else ["darwin"]))
    nightly()
    monkeypatch.setattr(testing_library, "PUBLIC_KEY", publish.public_key(key))
    catalog = testing_library._verify(actions.published("catalog.json"))
    assert catalog == actions.catalog()
    test = catalog["tests"][0]
    folder = testing_library.unpack(test, actions.published(f"packages/{test['sha256']}.zip"), tmp_path)
    assert (folder / "entry.py").read_text() == "VALUE = 1\n"
