"""Official feature packages. A saved selection contains codes, never executable paths."""
import base64
import hashlib
import importlib.util
import io
import json
import re
import stat
import sys
import tempfile
import threading
import zipfile
from functools import lru_cache
from pathlib import Path

import recover

ROOT = Path(__file__).resolve().parents[3]
DISTRIBUTION = "https://raw.githubusercontent.com/Fuzzy-Team/Fuzzy-Macro/distribution/"
# Ed25519 verification key for the official distribution catalog.
PUBLIC_KEY = "Gta/+gm3+qjd62YxDrGmf38clYiXXvk49id12cV6LKg="
CHANNELS = ("stable", "beta", "nightly")
MAX_CATALOG = 4 * 1024 * 1024
MAX_PACKAGE = 64 * 1024 * 1024
EMPTY = {"schema": 1, "sequence": 0, "tests": [], "blocked": [], "nightly": None}


def _get(name, limit):
    import requests
    with requests.get(DISTRIBUTION + name, stream=True, timeout=(5, 25), allow_redirects=False) as reply:
        if reply.status_code != 200:
            raise OSError("The official download is unavailable.")
        data = bytearray()
        for chunk in reply.iter_content(131072):
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError("Download exceeded its size limit.")
        return bytes(data)


def _version(text):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)([a-z]?)", text)
    if not match:
        raise ValueError("Unknown macro version.")
    return tuple(int(x) for x in match.groups()[:3]) + (match[4] or "~",)


def _package(record):
    if (not re.fullmatch("[0-9a-f]{64}", record["sha256"]) or
            not re.fullmatch("[0-9a-f]{40}", record["commit"]) or
            not isinstance(record["size"], int) or not 0 < record["size"] <= MAX_PACKAGE):
        raise ValueError("Invalid package identity.")


def _verify(raw):
    if not PUBLIC_KEY:
        raise ValueError("Test distribution has not been enabled for this build.")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as error:
        raise ValueError("Repair dependencies before using the Testing Library.") from error
    try:
        envelope = json.loads(raw)
        payload = base64.b64decode(envelope["payload"], validate=True)
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY, validate=True))
        key.verify(base64.b64decode(envelope["signature"], validate=True), payload)
        catalog = json.loads(payload)
        if catalog["schema"] != 1 or not isinstance(catalog["sequence"], int):
            raise ValueError()
        seen = set()
        for item in catalog["tests"]:
            _package(item)
            if (not re.fullmatch("[a-z][a-z0-9_]*", item["id"]) or
                    not re.fullmatch("[A-Z0-9]+(?:-[A-Z0-9]+)*-[0-9]+", item["code"]) or
                    item["code"] in seen or not item["name"]):
                raise ValueError()
            seen.add(item["code"])
        if catalog.get("nightly"):
            _package(catalog["nightly"])
        return catalog
    except Exception as error:
        raise ValueError("The official catalog could not be verified.") from error


_catalog_lock = threading.RLock()


def catalog(refresh=False):
    # Both the Nightly check and the library can refresh from a worker. Compare a
    # response against the latest saved sequence, even if requests finished out of order.
    if refresh and not PUBLIC_KEY:
        raise ValueError("Test distribution has not been enabled for this build.")
    raw = _get("catalog.json", MAX_CATALOG) if refresh else None
    with _catalog_lock:
        return _read_catalog(raw)


def _read_catalog(raw):
    path = recover.folder(ROOT) / "catalog.json"
    saved = _verify(path.read_bytes()) if path.exists() else EMPTY
    if raw is not None:
        new = _verify(raw)
        if new["sequence"] < saved["sequence"] or (new["sequence"] == saved["sequence"] and new != saved):
            raise ValueError("The catalog revision is out of date.")
        previous = {t["code"]: t for t in saved["tests"]}
        if previous.keys() - {t["code"] for t in new["tests"]}:
            raise ValueError("Published test codes disappeared from the catalog.")
        for t in new["tests"]:
            old = previous.get(t["code"])
            if old and (old["sha256"] != t["sha256"] or old["id"] != t["id"] or
                        old["commit"] != t["commit"] or old.get("withdrawn") and not t.get("withdrawn")):
                raise ValueError("An existing test code changed its identity.")
        recover.write(path, raw)
        return new
    return saved


def installed_version():
    return (ROOT / "src/webapp/version.txt").read_text(encoding="utf-8").strip()


def initialize(default):
    current = recover.state(ROOT)
    if "channel" not in current or "build" not in current:
        version = installed_version()
        build = {"version": version, "channel": "beta" if version[-1:].isalpha() else "stable"}
        stamp = ROOT / "src/webapp/build.json"
        if stamp.is_file():
            build["commit"] = json.loads(stamp.read_text(encoding="utf-8"))["commit"]
        current.setdefault("channel", default if default in CHANNELS else "stable")
        current.setdefault("build", build)
        recover.save(ROOT, current)
    return current


def channel(default="stable"):
    value = recover.state(ROOT).get("channel", default)
    return value if value in CHANNELS else "stable"


def unsupported(item, version):
    if item.get("withdrawn"):
        return "This test has been withdrawn."
    if item.get("api") != 1:
        return "This test requires a different version of the Testing Library."
    if item.get("platforms") and sys.platform not in item["platforms"]:
        return "This test is unavailable on this operating system."
    if item.get("min_python") and tuple(map(int, item["min_python"].split("."))) > sys.version_info[:3]:
        return "Requires Python " + item["min_python"] + " or newer."
    if _version(version) < _version(item.get("min_version", "0.0.0")):
        return "Requires Fuzzy Macro " + item["min_version"] + " or newer."
    return ""


def bundled(root):
    """Only explicitly graduated features are part of the base, even in a source checkout."""
    manifest = recover.safe_path(root, "features/bundled.json")
    if not manifest.exists():
        return {}
    result = {}
    for name in json.loads(manifest.read_text(encoding="utf-8")):
        if not re.fullmatch("[a-z][a-z0-9_]*", name) or name in result:
            raise ValueError("Invalid built-in feature ID.")
        directory = recover.safe_path(root, "features/" + name)
        meta = json.loads((directory / "feature.json").read_text(encoding="utf-8"))
        if meta["id"] != name or not (directory / "entry.py").is_file():
            raise ValueError("Missing built-in feature: " + name)
        result[name] = meta
    return result


def resolve(data, codes, version, builtins=None):
    """Validate the complete selection and order dependencies before their consumers."""
    by_code = {item["code"]: item for item in data["tests"]}
    selected = {}
    owners = {}
    items = list((builtins or {}).values()) + [by_code.get(code) for code in codes]
    for item in items:
        if not item:
            raise ValueError("Unknown or retired test code. Turn it off to continue.")
        reason = unsupported(item, version)
        if reason:
            raise ValueError(item["name"] + " — " + reason)
        if item["id"] in selected:
            raise ValueError("Choose only one revision of " + item["name"] + ".")
        selected[item["id"]] = item
        for resource in item.get("exclusive", []):
            if resource in owners:
                raise ValueError(item["name"] + " conflicts with " + owners[resource] + ".")
            owners[resource] = item["name"]
    for group in data.get("blocked", []):
        if set(group).issubset(selected):
            raise ValueError("These tests cannot run together: " + ", ".join(selected[x]["name"] for x in group))
    ordered = {}
    visiting = set()

    def visit(item):
        name = item["id"]
        if name in ordered:
            return
        if name in visiting:
            raise ValueError("Circular test dependency involving " + item["name"])
        visiting.add(name)
        for other in item.get("conflicts", []):
            if other in selected:
                raise ValueError(item["name"] + " conflicts with " + selected[other]["name"] + ".")
        for dependency in item.get("requires", []):
            if dependency not in selected:
                raise ValueError(item["name"] + " requires " + dependency + ". Enable it first.")
            visit(selected[dependency])
        visiting.remove(name)
        ordered[name] = item

    for item in selected.values():
        visit(item)
    return list(ordered.values())


def cached(item):
    return recover.safe_path(ROOT, "src/data/user/updates/packages/" + item["sha256"] + ".zip")


def package(item, download=False):
    _package(item)
    path = cached(item)
    if path.is_file() and path.stat().st_size == item["size"]:
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == item["sha256"]:
            return data
    if not download:
        raise ValueError("The cached download is missing or damaged. Reapply your selection.")
    data = _get("packages/" + path.name, item["size"])
    if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("Download verification failed. Your installation has not changed.")
    recover.write(path, data)
    return data


def unpack(item, data, destination):
    """Only extract into a new, private directory, never over existing code."""
    seen = set()
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            path = info.filename.rstrip("/")
            parts = path.split("/")
            total += info.file_size
            if (info.orig_filename != info.filename or parts[0] != item["id"] or
                    stat.S_ISLNK(info.external_attr >> 16) or
                    path.casefold() in seen or total > MAX_PACKAGE or len(seen) >= 2048 or
                    path.endswith((".pyc", ".pyo")) or "__pycache__" in parts):
                raise ValueError("Invalid feature archive.")
            seen.add(path.casefold())
            target = recover.safe_path(destination, path)
            if info.is_dir():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            content = archive.read(info)
            if path.endswith(".py"):
                compile(content, path, "exec")
            with target.open("xb") as stream:
                stream.write(content)
    directory = destination / item["id"]
    meta = json.loads((directory / "feature.json").read_text(encoding="utf-8"))
    if meta["id"] != item["id"] or meta["api"] != item["api"] or not (directory / "entry.py").is_file():
        raise ValueError("The feature package does not match the catalog.")
    return directory


def library(refresh=False):
    current = recover.state(ROOT)
    warning = ""
    try:
        data = catalog(refresh)
    except (OSError, ValueError) as error:
        warning = str(error)
        data = catalog()
    version = installed_version()
    builtins = bundled(ROOT)
    tests = []
    for item in data["tests"]:
        if item["id"] not in builtins:
            tests.append(dict(item, reason=unsupported(item, version), cached=is_cached(item)))
    return dict(sequence=data["sequence"], tests=tests, blocked=data.get("blocked", []),
                bundled=list(builtins.values()),
                enabled=current["enabled"], warning=warning)


def selection_notice(refresh):
    """Only offer changes to pinned revisions. Never silently replace the user's choice."""
    codes = recover.state(ROOT)["enabled"]
    if not codes:
        return ""
    data = catalog(refresh)
    version = installed_version()
    try:
        selected = resolve(data, codes, version, bundled(ROOT))
    except ValueError as error:
        return str(error) + " Review your selection in the Testing Library before restarting."
    updates = []
    for record in selected:
        if "code" not in record:
            continue
        for candidate in reversed(data["tests"]):
            if (candidate["id"] != record["id"] or candidate.get("visibility") != "public"
                    or int(candidate["code"].rsplit("-", 1)[1]) <= int(record["code"].rsplit("-", 1)[1])):
                continue
            try:
                resolve(data, [candidate["code"] if c == record["code"] else c for c in codes], version, bundled(ROOT))
            except ValueError:
                continue
            updates.append(candidate["code"])
            break
    if updates:
        return "New revisions in the Testing Library: " + ", ".join(updates)
    return ""


def is_cached(item):
    try:
        package(item)
        return True
    except (OSError, ValueError):
        return False


def apply(codes, sequence, expected, default_channel):
    current = recover.state(ROOT)
    if current["enabled"] != expected or not isinstance(codes, list):
        raise ValueError("Your selection changed. Reopen the Testing Library.")
    data = catalog() if codes else EMPTY
    if codes and sequence != data["sequence"]:
        raise ValueError("The catalog changed. Review your tests again.")
    items = [item for item in resolve(data, codes, installed_version(), bundled(ROOT)) if "code" in item]
    if any(not is_cached(item) for item in items):
        if catalog(True) != data:
            raise ValueError("The catalog changed. Review your tests again.")
    with tempfile.TemporaryDirectory() as tmp:
        for item in items:
            unpack(item, package(item, download=True), Path(tmp))
    target = dict(current, channel=channel(default_channel), enabled=[item["code"] for item in items])
    with _catalog_lock:
        if codes and catalog() != data:
            raise ValueError("The catalog changed. Review your tests again.")
        recover.prepare(ROOT, target)
    return target["enabled"]


@lru_cache(maxsize=1)
def active():
    """Freeze the verified selection for this process, including each spawned worker."""
    enabled = recover.state(ROOT)["enabled"]
    modules = {}
    builtins = bundled(ROOT)
    if not enabled and not builtins:
        return modules
    data = catalog() if enabled else EMPTY
    for item in resolve(data, enabled, installed_version(), builtins):
        temp = None
        if item["id"] in builtins:
            folder = ROOT / "features" / item["id"]
        else:
            temp = tempfile.TemporaryDirectory(prefix="fuzzy-feature-")
            folder = unpack(item, package(item), Path(temp.name))
        name = "_fuzzy_feature_" + item["id"]
        spec = importlib.util.spec_from_file_location(name, str(folder / "entry.py"),
                                                      submodule_search_locations=[str(folder)])
        module = importlib.util.module_from_spec(spec)
        module._feature_directory = temp
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as error:
            sys.modules.pop(name, None)
            raise RuntimeError("Could not load " + item["name"]) from error
        modules[item["id"]] = module
    return modules


def panels():
    result = []
    for name, module in active().items():
        assets = {}
        for ext in ("html", "js", "css"):
            file = Path(module.__file__).with_name("panel." + ext)
            if file.is_file():
                assets[ext] = file.read_text(encoding="utf-8")
        if assets:
            result.append(dict(assets, id=name))
    return result


def report():
    current = recover.state(ROOT)
    enabled = current["enabled"]
    data = catalog() if enabled else EMPTY
    return {"build": current.get("build"), "channel": current.get("channel"), "enabled": enabled,
            "tests": [{key: item[key] for key in ("code", "id", "commit", "sha256")}
                      for item in data["tests"] if item["code"] in enabled]}
