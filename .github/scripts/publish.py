"""Package and publish test features and nightlies for the Testing Library.

    publish.py package [--feature ID] [--commit REF] [--out DIR]    build packages locally, publish nothing
    publish.py public-key                                           print the public key of CATALOG_SIGNING_KEY

The other commands run only in GitHub Actions, on the default branch of the official repository.

Packages are read from Git, so nothing from the published branch is executed here. They go to
packages/<sha256>.zip on the distribution branch. catalog.json lists them and is signed. It is
pushed only after its package downloads correctly, so a failed run leaves the old catalog in place.
"""
import argparse
import ast
import base64
import datetime
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

from build_release import REQUIRED_FILES

REPOSITORY = "Fuzzy-Team/Fuzzy-Macro"
BRANCH = "distribution"
RAW = f"https://raw.githubusercontent.com/{REPOSITORY}/{BRANCH}/"
NIGHTLY_FOLDER = "Fuzzy-Macro-nightly"
# Nightlies that were pulled. The nightly job must not publish the same build again.
PULLED_NIGHTLIES = "withdrawn-nightlies.json"

# The limits and the ID format match src/modules/misc/testing_library.py, which refuses anything else.
MAX_CATALOG = 4 * 1024 * 1024
MAX_PACKAGE = 64 * 1024 * 1024
MAX_FEATURE_FILES = 2048
FEATURE_ID = re.compile(r"[a-z][a-z0-9_]{0,63}")
# Every part starts with a letter, so a prefix can never look like a code such as RED-2.
PREFIX = re.compile(r"[A-Z][A-Z0-9]*(-[A-Z][A-Z0-9]*)*")
RESOURCE = re.compile(r"[a-z0-9][a-z0-9_.:-]*")
VERSION = re.compile(r"\d+\.\d+\.\d+[a-z]?")
REQUIRED_TEXT = ("name", "summary", "instructions")
LISTS = ("requires", "conflicts", "exclusive", "platforms")
FIELDS = {"id", "prefix", "api", "issues", "changes", "icon", "min_version", "min_python", *REQUIRED_TEXT, *LISTS}
WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.IGNORECASE)


class PublishError(Exception):
    """Something the maintainer has to fix. Shown without a traceback."""


def run(*command, data=None, env=None):
    result = subprocess.run(command, input=data, capture_output=True, env={**os.environ, **(env or {})})
    if result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise PublishError(f"{' '.join(command[:3])} failed: {message}")
    return result.stdout


def git(*args, **kwargs):
    return run("git", *args, **kwargs)


def git_text(*args, **kwargs):
    return git(*args, **kwargs).decode("utf-8").strip()


def github(path):
    return json.loads(run("gh", "api", f"repos/{REPOSITORY}{path}"))


def report(message):
    print(message)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(message + "\n\n")


# Packaging

def read_commit(commit, *paths):
    """The files of a commit as a checkout would write them: {path: (content, executable)}."""
    # Fixed line ending settings, so .gitattributes alone decides and every computer builds the same bytes
    archive = git("-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive", "--format=tar", commit, "--", *paths)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            if member.isdir():
                continue
            if not member.isfile():
                raise PublishError(f"Refusing to ship {member.name}: it is a link or special file")
            files[member.name] = (tar.extractfile(member).read(), bool(member.mode & 0o100))
    return files


def check_paths(paths):
    """Refuse names that Windows or macOS can't create, or would merge into one file."""
    seen = {}
    for path in paths:
        parts = path.split("/")
        for depth, part in enumerate(parts, 1):
            if (part in ("", ".", "..") or re.search(r'[\x00-\x1f\\:*?"<>|]', part) or part.endswith((" ", "."))
                    or part.lower() == ".git" or WINDOWS_RESERVED.fullmatch(part)):
                raise PublishError(f"Unsafe file name: {path}")
            partial = "/".join(parts[:depth])
            if seen.setdefault(partial.casefold(), partial) != partial:
                raise PublishError(f"{path} and {seen[partial.casefold()]} differ only in letter case")


def make_zip(folder, files):
    """A ZIP with one top folder. The same files always give the same bytes, so its hash shows real changes."""
    check_paths(files)
    if sum(len(content) for content, _ in files.values()) > MAX_PACKAGE:
        raise PublishError(f"{folder} is larger than {MAX_PACKAGE // 1024 ** 2} MB unpacked")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for path in sorted(files):
            content, executable = files[path]
            info = zipfile.ZipInfo(f"{folder}/{path}", (1980, 1, 1, 0, 0, 0))
            info.create_system = 3  # Unix, also when built on Windows
            info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content, compresslevel=9)
    data = output.getvalue()
    if len(data) > MAX_PACKAGE:
        raise PublishError(f"{folder} is larger than {MAX_PACKAGE // 1024 ** 2} MB")
    return data


def identity(commit, package):
    return {"commit": commit, "sha256": hashlib.sha256(package).hexdigest(), "size": len(package)}


def check_metadata(meta, feature):
    if not isinstance(meta, dict):
        raise PublishError("feature.json must hold an object")
    unknown = sorted(set(meta) - FIELDS)
    if unknown:
        raise PublishError("feature.json has unknown fields: " + ", ".join(unknown))
    if meta.get("id") != feature:
        raise PublishError(f"feature.json must have the id {feature!r}, like its folder")
    if type(meta.get("api")) is not int or meta["api"] != 1:
        raise PublishError("feature.json must have api 1")
    for key in REQUIRED_TEXT:
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            raise PublishError(f"feature.json needs text for {key}")
    if not isinstance(meta.get("changes", ""), str):
        raise PublishError("feature.json needs text for changes")
    issues = meta.get("issues", [])
    if not isinstance(issues, str) and not (isinstance(issues, list) and all(isinstance(item, str) for item in issues)):
        raise PublishError("feature.json needs text or a list of texts for issues")
    for key, pattern in (("prefix", PREFIX), ("min_version", VERSION), ("min_python", re.compile(r"3\.\d+")),
                         ("icon", re.compile(r"[a-z0-9_]+"))):
        if key not in meta and key != "prefix":
            continue
        if not isinstance(meta.get(key), str) or not pattern.fullmatch(meta[key]):
            raise PublishError(f"feature.json has an invalid {key}: {meta.get(key)!r}")
    patterns = {"requires": FEATURE_ID, "conflicts": FEATURE_ID, "exclusive": RESOURCE,
                "platforms": re.compile("darwin|win32")}
    for key in LISTS:
        values = meta.get(key, [])
        if (not isinstance(values, list) or len(set(map(str, values))) != len(values)
                or not all(isinstance(value, str) and patterns[key].fullmatch(value) for value in values)):
            raise PublishError(f"feature.json has an invalid {key} list")
    if meta.get("platforms") == []:
        raise PublishError("feature.json lists no platforms. Leave the field out to support all of them.")
    requires, conflicts = set(meta.get("requires", [])), set(meta.get("conflicts", []))
    if feature in requires | conflicts or requires & conflicts:
        raise PublishError("A feature can't require or conflict with itself, or conflict with one it requires")


def package_feature(commit, feature):
    """Check features/<id> at a commit and return (metadata, ZIP)."""
    if not FEATURE_ID.fullmatch(feature):
        raise PublishError(f"Invalid feature ID: {feature!r}")
    root = f"features/{feature}/"
    if not git("ls-tree", "-r", commit, "--", root):
        raise PublishError(f"{commit} has no {root}")
    files = {}
    for path, item in read_commit(commit, root).items():
        path = path[len(root):]
        if path.startswith("tests/") or path == "README.md":
            continue  # for developers only
        if path.endswith((".pyc", ".pyo")) or "__pycache__" in path.split("/"):
            raise PublishError(f"Remove the compiled Python file {root}{path}")
        files[path] = item
    missing = {"feature.json", "entry.py"} - set(files)
    if missing:
        raise PublishError(f"{root} is missing " + " and ".join(sorted(missing)))
    if len(files) > MAX_FEATURE_FILES:
        raise PublishError(f"{root} has more than {MAX_FEATURE_FILES} files")
    try:
        meta = json.loads(files["feature.json"][0].decode("utf-8"))
    except ValueError as error:
        raise PublishError(f"Could not read {root}feature.json: {error}") from None
    check_metadata(meta, feature)
    if "icon" in meta:
        icon = f"src/webapp/assets/items/{meta['icon']}.png"
        if not git("ls-tree", commit, "--", icon):
            raise PublishError(f"The icon {icon} does not exist")
    python = tuple(int(part) for part in meta.get("min_python", "3.7").split("."))
    for path, (content, _) in files.items():
        if path.endswith(".py"):
            try:
                # An early warning that misses some newer syntax. The Compile checks run the real old versions.
                ast.parse(content, path, feature_version=python)
            except (SyntaxError, ValueError) as error:
                raise PublishError(f"{root}{path} does not run on Python {python[0]}.{python[1]}: {error}") from None
    return meta, make_zip(feature, files)


def package_nightly(commit):
    """Return (version, ZIP) with the files a release of this commit would ship."""
    files = read_commit(commit)
    if ".fuzzignore" not in files:
        raise PublishError(f"{commit} has no .fuzzignore")
    with tempfile.TemporaryDirectory() as tmp:
        rules = os.path.join(tmp, "fuzzignore")
        with open(rules, "wb") as fh:
            fh.write(files[".fuzzignore"][0])
        index = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        git("read-tree", commit, env=index)
        ignored = git("ls-files", "-z", "--cached", "--ignored", f"--exclude-from={rules}", env=index)
    for path in ignored.split(b"\0"):
        files.pop(os.fsdecode(path), None)
    missing = [path for path in REQUIRED_FILES if path not in files]
    if missing:
        raise PublishError("The nightly would be missing: " + ", ".join(missing))
    version = files["src/webapp/version.txt"][0].decode("utf-8").strip()
    if not VERSION.fullmatch(version):
        raise PublishError(f"Invalid version.txt: {version!r}")
    return version, make_zip(NIGHTLY_FOLDER, files)


# Catalog

def openssl(key, *args, data=None):
    """Run OpenSSL on the PEM private key, kept in a private temporary file."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = {"KEY": os.path.join(tmp, "key.pem"), "DATA": os.path.join(tmp, "data")}
        with open(os.open(paths["KEY"], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as fh:
            fh.write(key.strip().encode() + b"\n")
        with open(paths["DATA"], "wb") as fh:
            fh.write(data or b"")
        return run("openssl", *[paths.get(arg, arg) for arg in args])


def signing_key():
    key = os.environ.get("CATALOG_SIGNING_KEY", "")
    if not key.strip():
        raise PublishError("CATALOG_SIGNING_KEY is not set")
    public_key(key)
    return key


def public_key(key):
    """The base64 public key that testing_library.py checks the catalog with."""
    der = openssl(key, "pkey", "-in", "KEY", "-pubout", "-outform", "DER")
    if len(der) != 44 or not der.startswith(bytes.fromhex("302a300506032b6570032100")):
        raise PublishError("CATALOG_SIGNING_KEY is not an Ed25519 key")
    return base64.b64encode(der[-32:]).decode()


def sign(payload, key):
    return openssl(key, "pkeyutl", "-sign", "-rawin", "-inkey", "KEY", "-in", "DATA", data=payload)


def encode_catalog(catalog, key):
    payload = json.dumps(catalog, sort_keys=True, separators=(",", ":")).encode()
    envelope = {"payload": base64.b64encode(payload).decode(), "signature": base64.b64encode(sign(payload, key)).decode()}
    data = json.dumps(envelope).encode() + b"\n"
    if len(data) > MAX_CATALOG:
        raise PublishError("The catalog is too large for the macro to read")
    return data


def decode_catalog(data, key):
    """Refuse a catalog that this key did not sign, so a changed one is never signed again."""
    try:
        envelope = json.loads(data)
        payload = base64.b64decode(envelope["payload"], validate=True)
        signature = base64.b64decode(envelope["signature"], validate=True)
    except (ValueError, KeyError, TypeError):
        raise PublishError("The published catalog is damaged") from None
    # Ed25519 signatures are deterministic
    if signature != sign(payload, key):
        raise PublishError("The published catalog was not signed with CATALOG_SIGNING_KEY")
    catalog = json.loads(payload)
    if catalog["schema"] != 1:
        raise PublishError("The published catalog has a newer format")
    return catalog


def next_revision(catalog, prefix):
    numbers = [int(test["code"][len(prefix) + 1:]) for test in catalog["tests"] if test["prefix"] == prefix]
    return f"{prefix}-{max(numbers, default=0) + 1}"


def latest_tests(catalog):
    """The newest revision of each feature that isn't withdrawn. Revisions are stored in order."""
    return {test["id"]: test for test in catalog["tests"] if not test["withdrawn"]}


def add_test(catalog, meta, record, visibility):
    """Add the next revision, or change the visibility of the newest one if its files are the same."""
    if visibility not in ("public", "unlisted"):
        raise PublishError(f"Invalid visibility: {visibility!r}")
    for test in catalog["tests"]:
        if (test["id"] == meta["id"]) != (test["prefix"] == meta["prefix"]):
            raise PublishError(f"{test['code']} already ties the prefix {test['prefix']} to {test['id']}")
        if test["id"] == meta["id"] and test["sha256"] == record["sha256"] and test["withdrawn"]:
            raise PublishError(f"These files were withdrawn as {test['code']}. Change the feature first.")
    latest = latest_tests(catalog)
    current = latest.get(meta["id"])
    if current and current["sha256"] == record["sha256"]:
        if current["visibility"] == visibility:
            raise PublishError(f"These files are already published as {current['code']}")
        current["visibility"] = visibility
        return current
    test = {**meta, **record, "code": next_revision(catalog, meta["prefix"]),
            "withdrawn": False, "visibility": visibility}
    latest[meta["id"]] = test

    def visit(feature, path):
        if feature in path:
            raise PublishError("Circular requirement: " + " > ".join((*path, feature)))
        if feature not in latest:
            raise PublishError(f"Publish {feature} first. {path[-1]} requires it.")
        for required in latest[feature].get("requires", []):
            visit(required, (*path, feature))

    visit(meta["id"], ())
    catalog["tests"].append(test)
    return test


def withdraw(catalog, code):
    """Mark a revision as withdrawn. Returns the names of the tests that no longer work without it."""
    test = next((test for test in catalog["tests"] if test["code"] == code), None)
    if test is None:
        raise PublishError(f"There is no test {code!r}. Enter a full code such as RED-AI-4.")
    if test["withdrawn"]:
        raise PublishError(f"{code} is already withdrawn")
    test["withdrawn"] = True
    latest = latest_tests(catalog)
    return [other["code"] for other in latest.values()
            if test["id"] in other.get("requires", []) and test["id"] not in latest]


def set_blocked(catalog, features, blocked):
    group = sorted({feature.strip() for feature in features.split(",") if feature.strip()})
    unknown = set(group) - {test["id"] for test in catalog["tests"]}
    if len(group) < 2 or unknown:
        raise PublishError("Enter two or more published feature IDs, separated by commas"
                           + (": unknown " + ", ".join(sorted(unknown)) if unknown else ""))
    if (group in catalog["blocked"]) == blocked:
        raise PublishError(", ".join(group) + (" is already blocked" if blocked else " is not blocked"))
    if blocked:
        catalog["blocked"].append(group)
        catalog["blocked"].sort()
    else:
        catalog["blocked"].remove(group)
    return group


# Distribution branch

class Distribution:
    """Commits to the distribution branch without checking it out, so its packages aren't downloaded."""

    def __init__(self, key):
        self.key = key
        self.head = None

    def fetch(self):
        if not git("ls-remote", "origin", f"refs/heads/{BRANCH}"):
            raise PublishError(f"There is no {BRANCH} branch yet. Run Manage tests with the action initialize.")
        git("fetch", "--no-tags", "--depth=1", "--filter=blob:none", "origin", f"refs/heads/{BRANCH}")
        self.head = git_text("rev-parse", "FETCH_HEAD")
        return self

    def has(self, path):
        return bool(git("ls-tree", self.head, "--", path))

    def read(self, path):
        return git("cat-file", "blob", f"{self.head}:{path}")

    def catalog(self):
        if not self.has("catalog.json"):
            raise PublishError(f"The {BRANCH} branch has no catalog.json. Restore it from the branch's history.")
        return decode_catalog(self.read("catalog.json"), self.key)

    def pulled_nightlies(self):
        return json.loads(self.read(PULLED_NIGHTLIES)) if self.has(PULLED_NIGHTLIES) else []

    def push(self, files, message):
        """Add the files in one commit. A push that isn't based on the newest commit is refused."""
        bot = "github-actions[bot]"
        email = "41898282+github-actions[bot]@users.noreply.github.com"
        with tempfile.TemporaryDirectory() as tmp:
            env = {"GIT_INDEX_FILE": os.path.join(tmp, "index"), "GIT_AUTHOR_NAME": bot, "GIT_AUTHOR_EMAIL": email,
                   "GIT_COMMITTER_NAME": bot, "GIT_COMMITTER_EMAIL": email}
            if self.head:
                git("read-tree", self.head, env=env)
            for path, data in files.items():
                blob = git_text("hash-object", "-w", "--stdin", data=data)
                git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
            tree = git_text("write-tree", "--missing-ok", env=env)
            parent = ("-p", self.head) if self.head else ()
            commit = git_text("commit-tree", tree, *parent, data=message.encode(), env=env)
        git("push", "origin", f"{commit}:refs/heads/{BRANCH}")
        self.head = commit

    def push_package(self, package, record, message):
        path = f"packages/{record['sha256']}.zip"
        if not self.has(path):
            self.push({path: package}, message)
        verify_download(path, record)

    def push_catalog(self, catalog, message, extra=None):
        catalog["sequence"] += 1
        self.push({"catalog.json": encode_catalog(catalog, self.key), **(extra or {})}, message)


def download(url, limit):
    with urllib.request.urlopen(url, timeout=60) as reply:
        return reply.read(limit + 1)


def verify_download(path, record, attempts=20, delay=15):
    """Wait until players can download the exact package. GitHub can take a few minutes to serve it."""
    problem = None
    for attempt in range(attempts):
        if attempt:
            time.sleep(delay)
        try:
            data = download(RAW + path, record["size"])
        except OSError as error:
            problem = error
            continue
        if hashlib.sha256(data).hexdigest() == record["sha256"]:
            return
        problem = "the content is different"
    raise PublishError(f"Could not verify {RAW + path}: {problem}. The catalog has not changed.")


# Commands

def check_context():
    """The workflows check this too. Repeating it here covers a workflow edited by mistake."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("GITHUB_REPOSITORY") != REPOSITORY:
        raise PublishError(f"Publishing only runs in GitHub Actions of {REPOSITORY}")
    branch = github("")["default_branch"]
    if os.environ.get("GITHUB_REF") != f"refs/heads/{branch}":
        raise PublishError(f"Publishing only runs from {branch}")
    if os.environ.get("GITHUB_EVENT_NAME") not in ("workflow_dispatch", "schedule"):
        raise PublishError("Publishing only runs on a schedule or by hand")
    return branch


def branch_commit(branch):
    """The newest commit of a branch in the official repository, fetched. Forks and bare commits don't count."""
    ref = f"refs/heads/{branch}"
    line = git_text("ls-remote", "origin", ref)
    # ls-remote matches patterns, so compare the whole name
    matches = [row.split("\t")[0] for row in line.splitlines() if row.split("\t")[1] == ref]
    if not matches:
        raise PublishError(f"{REPOSITORY} has no branch {branch!r}")
    git("fetch", "--no-tags", "--depth=1", "origin", matches[0])
    return matches[0]


def checks_problem(commit, branch, feature=False):
    """Require a run for this exact official branch and commit, outside the publisher."""
    query = urllib.parse.urlencode({"head_sha": commit, "branch": branch, "per_page": 100})
    events = {"pull_request", "workflow_dispatch", "push"} if feature else {"push"}
    runs = github("/actions/workflows/checks.yml/runs?" + query)
    runs = [item for item in runs["workflow_runs"]
            if item["head_sha"] == commit and item["head_branch"] == branch and item["event"] in events
            and (item.get("head_repository") or {}).get("full_name") == REPOSITORY]
    if not runs:
        return "its checks have not started"
    latest = max(runs, key=lambda item: item["id"])
    if latest["status"] != "completed":
        return "its checks have not finished"
    if latest["conclusion"] != "success":
        return f"its checks ended with {latest['conclusion']}"
    return None


def resolve_command(args):
    check_context()
    commit = branch_commit(args.branch)
    problem = checks_problem(commit, args.branch, feature=True)
    if problem:
        raise PublishError(f"Cannot publish {args.branch} at {commit}: {problem}. Run Checks on this branch first.")
    meta, package = package_feature(commit, args.feature)
    report(f"{meta['name']} from {args.branch} at {commit}: {len(package)} bytes")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        fh.write(f"commit={commit}\n")


def test_command(args):
    check_context()
    if not re.fullmatch("[0-9a-f]{40}", args.commit):
        raise PublishError("Publishing needs a full commit")
    git("fetch", "--no-tags", "--depth=1", "origin", args.commit)
    meta, package = package_feature(args.commit, args.feature)
    record = identity(args.commit, package)
    branch = Distribution(signing_key()).fetch()
    catalog = branch.catalog()
    test = add_test(catalog, meta, record, args.visibility)
    branch.push_package(package, record, f"Package {test['code']}")
    branch.push_catalog(catalog, f"Publish {test['code']} ({args.visibility})")
    report(f"Published {test['code']} ({args.visibility}) from {test['commit']}, {test['size']} bytes")


def nightly_command(args):
    main = check_context()
    commit = branch_commit(main)
    problem = checks_problem(commit, main)
    if problem:
        return report(f"No nightly: {commit} is skipped because {problem}")
    branch = Distribution(signing_key()).fetch()
    catalog = branch.catalog()
    version, package = package_nightly(commit)
    record = identity(commit, package)
    if catalog["nightly"] and catalog["nightly"]["sha256"] == record["sha256"]:
        return report(f"No nightly: {commit} ships the same files as the current one")
    if any(record["sha256"] == old["sha256"] or commit == old["commit"] for old in branch.pulled_nightlies()):
        return report(f"No nightly: {commit} was withdrawn")
    date = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    branch.push_package(package, record, f"Package nightly {date}")
    catalog["nightly"] = {"version": version, "date": date, **record}
    branch.push_catalog(catalog, f"Publish nightly {date} ({commit[:7]})")
    report(f"Published nightly {date}: {version} at {commit}, {len(package)} bytes")


def manage_command(args):
    check_context()
    branch = Distribution(signing_key())
    if args.action == "initialize":
        if git("ls-remote", "origin", f"refs/heads/{BRANCH}"):
            raise PublishError(f"The {BRANCH} branch already exists")
        branch.push_catalog({"schema": 1, "sequence": 0, "tests": [], "nightly": None, "blocked": []},
                            "Start the test catalog")
        return report(f"Created {BRANCH} with an empty catalog. Public key: {public_key(branch.key)}")
    reason = " ".join(args.reason.split())
    if not reason:
        raise PublishError("Enter a reason. It is saved in the public history of the distribution branch.")
    catalog = branch.fetch().catalog()
    extra = {}
    if args.action == "withdraw":
        code = args.target.strip()
        broken = withdraw(catalog, code)
        message = f"Withdraw {code}"
        if broken:
            report("These tests require it and can't be turned on until it is replaced: " + ", ".join(broken))
    elif args.action == "withdraw-nightly":
        nightly = catalog["nightly"]
        if not nightly:
            raise PublishError("There is no nightly to withdraw")
        pulled = branch.pulled_nightlies() + [{key: nightly[key] for key in ("commit", "sha256")}]
        extra[PULLED_NIGHTLIES] = json.dumps(pulled, indent=1).encode() + b"\n"
        catalog["nightly"] = None
        message = f"Withdraw nightly {nightly['date']} ({nightly['commit'][:7]})"
    else:
        group = set_blocked(catalog, args.target, args.action == "block")
        message = f"{args.action.capitalize()} {', '.join(group)}"
    branch.push_catalog(catalog, f"{message}\n\n{reason}", extra)
    report(f"{message}: {reason}")


def package_command(args):
    commit = git_text("rev-parse", "--verify", args.commit + "^{commit}")
    packages = {}
    if args.feature:
        features = [args.feature]
    else:
        packages[NIGHTLY_FOLDER] = package_nightly(commit)[1]
        folders = git_text("ls-tree", "-d", "--name-only", commit, "--", "features/").splitlines()
        features = [folder.split("/")[1] for folder in folders]
    for feature in features:
        packages[feature] = package_feature(commit, feature)[1]
    os.makedirs(args.out, exist_ok=True)
    for name, package in packages.items():
        path = os.path.join(args.out, name + ".zip")
        with open(path, "wb") as fh:
            fh.write(package)
        print(f"Built {path}: {len(package)} bytes, {hashlib.sha256(package).hexdigest()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, action, *options):
        sub = commands.add_parser(name)
        for option, settings in options:
            sub.add_argument(option, **settings)
        sub.set_defaults(action_function=action)

    required = {"required": True}
    command("package", package_command, ("--feature", {}), ("--commit", {"default": "HEAD"}),
            ("--out", {"default": "dist"}))
    command("public-key", lambda args: print(public_key(signing_key())))
    command("resolve", resolve_command, ("--branch", required), ("--feature", required))
    command("test", test_command, ("--commit", required), ("--feature", required), ("--visibility", required))
    command("nightly", nightly_command)
    command("manage", manage_command, ("--target", {"default": ""}), ("--reason", {"default": ""}),
            ("--action", {"required": True,
                          "choices": ["initialize", "withdraw", "withdraw-nightly", "block", "unblock"]}))
    args = parser.parse_args()
    try:
        args.action_function(args)
    except PublishError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
