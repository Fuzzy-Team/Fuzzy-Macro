import stat
import os
import re
import hashlib
import json
import fnmatch
import importlib
import sys
import requests
import zipfile
import shutil
import tempfile
import time
from modules.misc.messageBox import msgBox, msgBoxOkCancel
try:
    from modules.logging import terminal
except ImportError:  # a version from before terminal.py is updating itself with this file
    class terminal:
        @staticmethod
        def info(message, source=None):
            print(f"[updater] {message}")

        warn = error = info

        @staticmethod
        def progress(done, total, message, source=None, step=None):
            print(f"\rUpdate progress {message}", end="", flush=True)

        @staticmethod
        def endProgress(source=None):
            print()


# These are shipped patterns whose implementation must stay in sync with the
# bundled model manager.  They are not user-authored patterns, so always
# replace them during an update instead of preserving an obsolete copy.
PATTERN_OVERWRITE_EXCEPTIONS = {"blooms_ai.py", "fuzzy_ai_gather.py", "red_ai_gather.py"}
INSTALLED_FILES_MANIFEST = os.path.join("src", "data", "user", "installed_files.json")
# Users add their own files next to the shipped ones in these folders. Only
# remove a file here when a previous update installed it and it is unedited.
USER_EXTENSIBLE_FOLDERS = {"paths"}

GITHUB_RELEASES_API = "https://api.github.com/repos/Fuzzy-Team/Fuzzy-Macro/releases?per_page=100"
RELEASE_DOWNLOAD_PREFIX = "https://github.com/Fuzzy-Team/Fuzzy-Macro/releases/download/"

# Releases are built from main, which can't run on Linux, so Linux follows the commits of this branch instead.
LINUX_BRANCH = "feat/add-linux-support"
LINUX_COMMITS_API = f"https://api.github.com/repos/Fuzzy-Team/Fuzzy-Macro/commits?sha={LINUX_BRANCH}&per_page=1"
# Only the Linux version has this file. The branch's history also holds commits of main, which don't.
LINUX_ONLY_FILE = "install_dependencies.sh"

# Preserve this flag across importlib.reload().  It prevents the freshly
# loaded updater from handing off to itself a second time.
if "_UPDATER_HANDOFF_ACTIVE" not in globals():
    _UPDATER_HANDOFF_ACTIVE = False

def _is_linux():
    return sys.platform.startswith("linux")


# Helper: parse version strings like 1.2.3 or 1.2.3a
def _parse_version(v):
    if not v:
        return (0, 0, 0, "")
    v = v.strip()
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)([A-Za-z]?)$", v)
    if not m:
        return (0, 0, 0, "")
    major, minor, patch, letter = m.groups()
    return (int(major), int(minor), int(patch), letter or "")


# return True if remote > local
def _is_remote_newer(local_v, remote_v):
    lv = _parse_version(local_v)
    rv = _parse_version(remote_v)
    for i in range(3):
        if rv[i] != lv[i]:
            return rv[i] > lv[i]
    # numeric parts equal, compare letter: a suffix (letter) denotes
    # a prerelease and is considered older than the same version
    # without a letter. Examples:
    #   1.1.0  > 1.1.0a
    #   1.1.0b > 1.1.0a
    if lv[3] == rv[3]:
        return False
    # local has a letter and remote does not -> remote is newer
    if lv[3] != "" and rv[3] == "":
        return True
    # local has no letter and remote does -> remote is older
    if lv[3] == "" and rv[3] != "":
        return False
    # both have letters: compare lexicographically
    return rv[3] > lv[3]


def _select_release(releases, update_channel):
    """Return the newest release the channel accepts, or None.

    The beta channel takes any release; stable skips prereleases.
    """
    for release in releases or []:
        if not release.get("tag_name"):
            continue
        if update_channel == "beta" or not release.get("prerelease"):
            return release
    return None


def _release_zip_link(release):
    """Return the CI-built release folder zip, or the source archive without one.

    Releases that predate the CI build, or whose upload hasn't finished, have no
    asset and still install from the tag's source archive.
    """
    tag = release["tag_name"]
    asset_name = f"Fuzzy-Macro-{tag}.zip"
    for asset in release.get("assets") or []:
        link = asset.get("browser_download_url") or ""
        if (
            asset.get("name") == asset_name
            and asset.get("state") == "uploaded"
            and link.startswith(RELEASE_DOWNLOAD_PREFIX)
        ):
            return link
    terminal.info(f"{tag} has no built release zip; using the source archive", "updater")
    return f"https://github.com/Fuzzy-Team/Fuzzy-Macro/archive/refs/tags/{tag}.zip"


def _report_update_progress(progress_callback, percent, message):
    percent = max(0, min(100, int(percent)))
    terminal.progress(percent, 100, f"{percent:3d}% {message}", "updater", step=message)
    if percent >= 100 or "failed" in message.lower() or "aborted" in message.lower():
        terminal.endProgress("updater")
    if progress_callback is not None:
        try:
            progress_callback(percent, message)
        except Exception:
            pass


def _download_update_zip(zip_link, progress_callback, start_percent=35, end_percent=65):
    req = requests.get(zip_link, timeout=60, stream=True)
    try:
        req.raise_for_status()

        total = int(req.headers.get("content-length", 0) or 0)
        downloaded = 0
        last_percent = start_percent - 1
        data = tempfile.TemporaryFile(prefix="fuzzy-update-zip-")
        try:
            for chunk in req.iter_content(chunk_size=1024 * 128):
                if not chunk:
                    continue
                data.write(chunk)
                downloaded += len(chunk)
                if total:
                    percent = start_percent + int((end_percent - start_percent) * downloaded / total)
                    if percent != last_percent:
                        _report_update_progress(progress_callback, percent, "Downloading update")
                        last_percent = percent

            if not total:
                _report_update_progress(progress_callback, end_percent, "Downloaded update")

            data.seek(0)
            return zipfile.ZipFile(data)
        except BaseException:
            data.close()
            raise
    finally:
        req.close()


def _close_zip(zipf):
    if zipf is None:
        return
    fp = getattr(zipf, "fp", None)
    try:
        zipf.close()
    finally:
        # ZipFile(file_obj) sets _filePassed=1, so close() leaves the TemporaryFile open.
        if fp is not None and not getattr(fp, "closed", True):
            fp.close()


def _extract_update_zip(zipf):
    """Extract into a fresh temp dir and return (temp_dir, release_folder)."""
    temp_dir = tempfile.mkdtemp(prefix="fuzzy-update-")
    try:
        # extractall silently rewrites unsafe paths; don't install a renamed file.
        for member in zipf.infolist():
            name = member.filename.rstrip("/")
            if "\\" in name or ":" in name or any(part in {"", ".", ".."} for part in name.split("/")):
                raise ValueError(f"Unsafe update archive path: {member.filename}")
        zipf.extractall(temp_dir)
        entries = os.listdir(temp_dir)
        extracted = os.path.join(temp_dir, entries[0]) if len(entries) == 1 else None
        if not extracted or not os.path.isdir(extracted):
            raise OSError("Update zip does not contain a single release folder")
        return temp_dir, extracted
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


def _git_blob_sha(path):
    """Return the Git blob SHA-1 for the file at ``path``."""
    digest = hashlib.sha1()
    size = os.path.getsize(path)
    digest.update(f"blob {size}\0".encode("utf-8"))
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_protected_path(relative_path, protected_folders):
    """Return whether a relative path is unsafe or protected from updates."""
    parts = relative_path.split("/")
    if (
        not relative_path
        or os.path.isabs(relative_path)
        or relative_path.startswith("/")
        or "\\" in relative_path
        or any(part in {"", ".", ".."} for part in parts)
    ):
        return True
    if parts[0] == ".git" or relative_path in {"backup_macro.zip", ".backup_pending"}:
        return True
    for protected in protected_folders:
        protected = protected.replace(os.sep, "/").strip("/")
        if relative_path == protected or relative_path.startswith(protected + "/"):
            return True
    return False


def _build_installed_files_manifest(
    root_path, protected_folders, excluded_root=None, ignore_rule_sets=(),
):
    """Hash regular, unprotected, non-ignored files without following symlinks."""
    manifest = {}
    excluded_root = os.path.realpath(excluded_root) if excluded_root else None
    compiled_rule_sets = tuple(_compile_ignore_rules(rules) for rules in ignore_rule_sets)

    def skipped(relative_path, is_directory=False):
        return _is_protected_path(relative_path, protected_folders) or any(
            _is_gitignored(relative_path, rules, is_directory) for rules in compiled_rule_sets
        )

    for root, dirs, files in os.walk(root_path, followlinks=False, onerror=_raise_walk_error):
        rel_root = os.path.relpath(root, root_path)
        rel_root = "" if rel_root == "." else rel_root.replace(os.sep, "/")
        dirs[:] = [
            directory for directory in dirs
            if not os.path.islink(os.path.join(root, directory))
            and os.path.realpath(os.path.join(root, directory)) != excluded_root
            and not skipped("/".join(filter(None, (rel_root, directory))), True)
        ]
        for filename in files:
            relative_path = "/".join(filter(None, (rel_root, filename)))
            source_path = os.path.join(root, filename)
            try:
                mode = os.lstat(source_path).st_mode
                if skipped(relative_path) or not stat.S_ISREG(mode):
                    continue
                manifest[relative_path] = _git_blob_sha(source_path)
            except OSError as exc:
                raise OSError(f"Could not hash shipped file {relative_path}") from exc
    return manifest


def _metadata_path(destination, relative_path):
    """Reject metadata paths whose parent directory leaves the install root."""
    current = destination
    for part in relative_path.split(os.sep)[:-1]:
        current = os.path.join(current, part)
        if os.path.islink(current):
            raise ValueError(f"Metadata parent is a symlink: {current}")
    root = os.path.realpath(destination)
    if os.path.commonpath((root, os.path.realpath(current))) != root:
        raise ValueError(f"Metadata parent is outside the install root: {current}")
    path = os.path.join(destination, relative_path)
    if os.path.islink(path):
        raise ValueError(f"Metadata file is a symlink: {path}")
    return path


def _safe_regular_file(destination, relative_path, protected_folders):
    """Return an in-root regular file path when it is safe to remove."""
    if _is_protected_path(relative_path, protected_folders):
        return None
    root = os.path.realpath(destination)
    candidate = os.path.join(destination, *relative_path.split("/"))
    try:
        current = destination
        for part in relative_path.split("/")[:-1]:
            current = os.path.join(current, part)
            if os.path.islink(current):
                return None
        mode = os.lstat(candidate).st_mode
    except OSError:
        return None
    resolved = os.path.realpath(candidate)
    try:
        inside_root = os.path.commonpath((root, resolved)) == root
    except ValueError:
        inside_root = False
    if not inside_root or not stat.S_ISREG(mode):
        return None
    return candidate


def _remove_empty_directories(start, destination, protected_folders):
    """Remove empty parent directories up to the installation root."""
    root = os.path.realpath(destination)
    current = os.path.dirname(start)
    while os.path.realpath(current) != root:
        relative_path = os.path.relpath(current, destination).replace(os.sep, "/")
        if _is_protected_path(relative_path, protected_folders) or os.path.islink(current):
            break
        try:
            os.rmdir(current)
        except OSError:
            break
        current = os.path.dirname(current)


def _validate_installation_root(destination):
    """Reject update targets that are not a Fuzzy-Macro installation."""
    root = os.path.realpath(destination)
    required = (
        "src/main.py",
        "src/modules/misc/update.py",
    )
    for relative_path in required:
        current = root
        for part in relative_path.split("/"):
            current = os.path.join(current, part)
            if os.path.islink(current):
                raise OSError(f"Refusing to update through symlink {current}")
        if not os.path.isfile(current):
            raise OSError(f"Not a Fuzzy-Macro installation: missing {relative_path}")
    return root


def _installation_root():
    """Find the install root from this updater file, independent of cwd."""
    module_directory = os.path.dirname(os.path.realpath(__file__))
    destination = os.path.abspath(os.path.join(module_directory, "..", "..", ".."))
    return _validate_installation_root(destination)


def _read_gitignore_lines(root, label):
    ignore_path = os.path.join(root, ".gitignore")
    if os.path.islink(ignore_path):
        raise ValueError(f"{label} .gitignore is a symlink")
    with open(ignore_path, "r", encoding="utf-8") as fh:
        return fh.readlines()


def _read_ignore_rules(extracted, destination=None):
    """Use the release's own ignore rules and origin's current ones.

    If origin can't be downloaded, the installed copy's .gitignore stands in for it: it
    describes the files the installed version creates, which is what origin's rules protect.
    """
    release_lines = _read_gitignore_lines(extracted, "release")
    try:
        response = requests.get(
            "https://raw.githubusercontent.com/Fuzzy-Team/Fuzzy-Macro/refs/heads/main/.gitignore",
            timeout=20,
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )
        response.raise_for_status()
        origin_lines = response.text.splitlines()
    except Exception as exc:
        terminal.info(f"Could not download origin .gitignore ({exc}); using the installed one", "updater")
        origin_lines = _read_gitignore_lines(destination, "installed")

    def parse(lines):
        rules = []
        for line in lines:
            line = line.rstrip("\r\n")
            if not line.strip() or line.startswith("#"):
                continue
            if (
                line != line.strip()
                or line.startswith("!!")
                or "**" in line
                or "\\" in line
            ):
                raise ValueError(f"unsupported .gitignore pattern: {line.rstrip()}")
            rules.append(line)
        return rules

    release_rules = parse(release_lines)
    origin_rules = parse(origin_lines)
    return release_rules, origin_rules


def _compile_ignore_rules(rules):
    if isinstance(rules, tuple) and (not rules or isinstance(rules[0], tuple)):
        return rules
    compiled = []
    for rule in rules:
        negated = rule.startswith("!")
        if negated:
            rule = rule[1:]
        directory_only = rule.endswith("/")
        rule = rule.strip("/")
        if not rule:
            continue
        compiled.append((
            negated,
            directory_only,
            "/" in rule,
            re.compile(fnmatch.translate(rule)),
        ))
    return tuple(compiled)


def _is_gitignored(relative_path, rules, is_directory=False):
    """Match root .gitignore file and directory patterns; the last matching rule wins."""
    parts = relative_path.split("/")
    prefixes = []
    acc = ""
    for part in parts:
        acc = f"{acc}/{part}" if acc else part
        prefixes.append(acc)
    dir_prefixes = prefixes if is_directory else prefixes[:-1]
    ignored = False
    for negated, directory_only, has_slash, matcher in _compile_ignore_rules(rules):
        if has_slash:
            candidates = dir_prefixes if directory_only else prefixes
        else:
            candidates = parts if (not directory_only or is_directory) else parts[:-1]
        if any(matcher.match(candidate) for candidate in candidates):
            ignored = not negated
    return ignored


def _load_ignore_rules(extracted, destination=None):
    """Return the ignore rule sets, or None when cleanup must be skipped."""
    try:
        return _read_ignore_rules(extracted, destination)
    except Exception as exc:
        terminal.warn(f"Skipping obsolete-file cleanup: could not read .gitignore rules: {exc}", "updater")
        return None


_PROFILE_EXPORT_READ_LIMIT = 1024 * 1024


def _profile_export_status(path):
    """Return whether this is a profile export, or None if classification ran out of budget."""
    # The updater can be refreshed ahead of the installed settings code.
    with open(path, "rb") as fh:
        content = fh.read(_PROFILE_EXPORT_READ_LIMIT + 1)
    if len(content) > _PROFILE_EXPORT_READ_LIMIT:
        return None
    try:
        # Some editors add a byte order mark, and the profile import still accepts such a file.
        data = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    except (ValueError, RecursionError):
        return None
    return (
        isinstance(data, dict)
        and all(isinstance(data.get(key), str) and data[key] for key in ("profile_name", "export_date", "version"))
        and all(isinstance(data.get(key), dict) for key in ("settings", "fields"))
        # The first exporter used the literal version "1.0" and omitted generalsettings.
        and (isinstance(data.get("generalsettings"), dict)
             or (data["version"] == "1.0" and "generalsettings" not in data))
    )


def _remove_obsolete_files(
    extracted, destination, protected_folders, old_manifest, new_manifest,
    ignore_rule_sets, progress_callback=None,
):
    """Remove installed regular files that the incoming release does not ship.

    ``old_manifest`` must already exclude gitignored files; ``ignore_rule_sets``
    is None when the rules could not be read, which disables cleanup.
    """
    if ignore_rule_sets is None:
        return
    required = (
        os.path.join(extracted, "src", "main.py"),
        os.path.join(extracted, "src", "modules", "misc", "update.py"),
    )
    if not all(os.path.isfile(path) and not os.path.islink(path) for path in required):
        terminal.warn("Skipping obsolete-file cleanup: extracted release is incomplete", "updater")
        return
    if os.path.lexists(os.path.join(destination, ".git")):
        terminal.info("Skipping obsolete-file cleanup in a git checkout", "updater")
        return

    previously_installed = _read_installed_files_manifest(destination)
    _report_update_progress(progress_callback, 81, "Removing obsolete files")
    stale = sorted(old_manifest.keys() - new_manifest.keys())
    for index, relative_path in enumerate(stale, start=1):
        if (
            relative_path.split("/")[0] in USER_EXTENSIBLE_FOLDERS
            and previously_installed.get(relative_path) != old_manifest[relative_path]
        ):
            terminal.info(f"Kept user file {relative_path}", "updater")
            continue
        current_path = _safe_regular_file(destination, relative_path, protected_folders)
        if current_path is None:
            continue
        try:
            if "/" not in relative_path and relative_path.lower().endswith(".json"):
                profile_export = _profile_export_status(current_path)
                if profile_export is not False:
                    kind = "exported profile" if profile_export else "unclassified JSON"
                    terminal.info(f"Kept {kind} {relative_path}", "updater")
                    continue
            # A file may have changed since the pre-copy scan. Leave it alone.
            if _git_blob_sha(current_path) != old_manifest[relative_path]:
                terminal.info(f"Kept file changed during update {relative_path}", "updater")
                continue
            os.remove(current_path)
            terminal.info(f"Removed obsolete file {relative_path}", "updater")
            _remove_empty_directories(current_path, destination, protected_folders)
            _report_update_progress(
                progress_callback,
                81 + int(2 * index / len(stale)),
                f"Removed obsolete file {index} of {len(stale)}",
            )
        except OSError as exc:
            terminal.warn(f"Could not remove obsolete file {relative_path}: {exc}", "updater")


def _write_json_atomically(path, value):
    """Serialize a value to JSON and atomically replace the destination file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(value, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_path, path)
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError as exc:
            terminal.warn(f"Could not remove temporary file {tmp_path}: {exc}", "updater")


def _read_installed_files_manifest(destination):
    """Return the files recorded by the previous update, or {} if unavailable."""
    try:
        manifest_path = _metadata_path(destination, INSTALLED_FILES_MANIFEST)
        with open(manifest_path, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        terminal.warn(f"Ignoring unreadable installed-files manifest: {exc}", "updater")
        return {}
    return manifest if isinstance(manifest, dict) else {}


def _write_installed_files_manifest(destination, manifest):
    """Atomically record the files shipped by the extracted release."""
    manifest_path = _metadata_path(destination, INSTALLED_FILES_MANIFEST)
    _write_json_atomically(manifest_path, manifest)


def _finish_file_update(
    extracted, destination, protected_folders, old_manifest, new_manifest,
    ignore_rule_sets, progress_callback=None,
):
    """Run best-effort cleanup and record the installed release."""
    try:
        _remove_obsolete_files(
            extracted, destination, protected_folders, old_manifest, new_manifest,
            ignore_rule_sets, progress_callback,
        )
    except Exception as exc:
        terminal.warn(f"Obsolete-file cleanup failed; continuing update: {exc}", "updater")
    try:
        _write_installed_files_manifest(destination, new_manifest)
    except Exception as exc:
        terminal.warn(f"Could not write installed-files manifest: {exc}", "updater")


def _apply_update_files(
    extracted, destination, protected_folders, protected_files, progress_callback=None
):
    """Compare installed and incoming files, then synchronize the install."""
    destination = _validate_installation_root(destination)
    ignore_rule_sets = _load_ignore_rules(extracted, destination)
    _report_update_progress(progress_callback, 78, "Hashing installed files")
    # Gitignored files are never removed, so don't spend time hashing them.
    old_manifest = _build_installed_files_manifest(
        destination, protected_folders, excluded_root=extracted,
        ignore_rule_sets=ignore_rule_sets or (),
    )
    _report_update_progress(progress_callback, 79, "Hashing update files")
    new_manifest = _build_installed_files_manifest(extracted, protected_folders)
    _report_update_progress(progress_callback, 80, "Copying changed files")
    _merge_overwrite(extracted, destination, protected_files, old_manifest, new_manifest)
    _finish_file_update(
        extracted, destination, protected_folders, old_manifest, new_manifest,
        ignore_rule_sets, progress_callback,
    )


def _check_ai_models():
    """Use the model list from the release just copied into this install."""
    from modules.misc import modelManager

    cached_bytecode = getattr(modelManager, "__cached__", None)
    if cached_bytecode and os.path.exists(cached_bytecode):
        try:
            os.remove(cached_bytecode)
        except OSError as exc:
            raise OSError("Could not refresh cached model manager") from exc
    importlib.invalidate_caches()
    importlib.reload(modelManager).ensure_supported_models()


def _refresh_updater(destination, progress_callback=None):
    # main's updater would install a release, which Linux can't run
    branch = LINUX_BRANCH if _is_linux() else "main"
    update_py_url = f"https://raw.githubusercontent.com/Fuzzy-Team/Fuzzy-Macro/refs/heads/{branch}/src/modules/misc/update.py"
    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    _report_update_progress(progress_callback, 5, "Refreshing updater")
    response = requests.get(update_py_url, timeout=20, headers=headers)
    response.raise_for_status()

    target_update = os.path.join(destination, "src", "modules", "misc", "update.py")
    compile(response.text, target_update, "exec")
    tmp_path = target_update + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(response.text)
        os.replace(tmp_path, target_update)
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def _run_refreshed_updater(destination, entry_point, *args, **kwargs):
    """Refresh update.py and run its latest entry point in this update run.

    Return ``None`` when the current updater should continue as a safe
    fallback; otherwise return ``(True, result)`` from the refreshed updater.
    """
    global _UPDATER_HANDOFF_ACTIVE
    if _UPDATER_HANDOFF_ACTIVE:
        return None

    try:
        _refresh_updater(destination, kwargs.get("progress_callback"))
    except Exception as exc:
        terminal.warn(f"Could not refresh updater; continuing with current version: {exc}", "updater")
        return None

    current_module = sys.modules.get(__name__)

    try:
        _UPDATER_HANDOFF_ACTIVE = True
        cached_bytecode = getattr(current_module, "__cached__", None)
        if cached_bytecode and os.path.exists(cached_bytecode):
            try:
                os.remove(cached_bytecode)
            except OSError:
                # Reload can still validate the source itself; a read-only
                # bytecode cache should not prevent a normal update.
                pass
        importlib.invalidate_caches()
        refreshed_module = importlib.reload(current_module)

        # The refreshed entry point begins with the same handoff check.  Make
        # its refresh call a no-op so it proceeds directly with the newly
        # loaded implementation instead of fetching/reloading recursively.
        original_refresh = refreshed_module._refresh_updater
        refreshed_module._refresh_updater = lambda *unused_args, **unused_kwargs: None
        try:
            terminal.info("Running refreshed updater", "updater")
            return True, getattr(refreshed_module, entry_point)(*args, **kwargs)
        finally:
            refreshed_module._refresh_updater = original_refresh
    except Exception as exc:
        terminal.warn(f"Could not reload refreshed updater; continuing with current version: {exc}", "updater")
        return None
    finally:
        _UPDATER_HANDOFF_ACTIVE = False


def _merge_overwrite(src, dst, protected_files, old_manifest, new_manifest):
    """Copy only changed shipped files, never through a destination symlink.

    Every file is checked before anything is copied, so an unsafe path fails
    the update without leaving the install half-updated.
    """
    to_copy = []
    for relative_path, shipped_hash in new_manifest.items():
        if os.path.basename(relative_path) in protected_files:
            continue
        parts = relative_path.split("/")
        src_file = os.path.join(src, *parts)
        dest_file = os.path.join(dst, *parts)
        source_parent = src
        current = dst
        for part in parts[:-1]:
            source_parent = os.path.join(source_parent, part)
            current = os.path.join(current, part)
            if os.path.islink(source_parent):
                raise OSError(f"Refusing to copy through symlink {source_parent}")
            if os.path.islink(current):
                raise OSError(f"Refusing to copy through symlink {current}")
            if os.path.lexists(current) and not os.path.isdir(current):
                raise OSError(f"Refusing to replace file with directory {current}")
        if os.path.islink(dest_file):
            raise OSError(f"Refusing to replace symlink {dest_file}")
        if os.path.isdir(dest_file):
            raise OSError(f"Refusing to replace directory {dest_file}")
        if not stat.S_ISREG(os.lstat(src_file).st_mode):
            raise OSError(f"Shipped file changed during update: {relative_path}")
        if os.path.isfile(dest_file) and old_manifest.get(relative_path) == shipped_hash:
            if _git_blob_sha(dest_file) == shipped_hash:
                continue
        to_copy.append((src_file, dest_file))
    # The version goes last: an update that stops partway must still be offered again.
    to_copy.sort(key=lambda pair: os.path.basename(pair[1]) == "version.txt")
    for src_file, dest_file in to_copy:
        _apply_shipped_files_copy(src_file, dest_file)


def _copy_update_file(src_file, dest_file):
    """Copy one updated file into place; on Windows rename a locked binary (.pyd/.dll) aside first."""
    try:
        shutil.copy2(src_file, dest_file)
    except PermissionError:
        if sys.platform != "win32" or not os.path.exists(dest_file):
            raise
        old_file = dest_file + ".old"
        try:
            if os.path.exists(old_file):
                os.remove(old_file)
        except OSError:
            old_file = f"{dest_file}.old.{os.getpid()}.{time.time_ns()}"
        os.replace(dest_file, old_file)
        try:
            shutil.copy2(src_file, dest_file)
        except BaseException as copy_err:
            try:
                os.replace(old_file, dest_file)
            except OSError as restore_err:
                recovery = (
                    f"Could not restore {dest_file} after a failed update copy ({restore_err}). "
                    f"The original file is preserved at {old_file}; close the macro and rename it "
                    f"back to {dest_file} to recover."
                )
                terminal.error(recovery, "updater")
                copy_err.rollback_recovery = recovery
            raise


def _apply_shipped_files_copy(src_file, dest_file):
    os.makedirs(os.path.dirname(dest_file), exist_ok=True)
    if dest_file.endswith((".command", ".sh")):
        # The shell that started the macro is still reading this file, so swap it instead of writing into it.
        shutil.copy2(src_file, dest_file + ".new")
        os.chmod(dest_file + ".new", 0o755)  # unzipping dropped this, and an update that stops here must still open
        os.replace(dest_file + ".new", dest_file)
        return
    _copy_update_file(src_file, dest_file)


def _resolve_update_pattern_source(extracted):
    """Prefer shipped defaults/patterns; fall back to settings/patterns for older zips."""
    defaults_patterns = os.path.join(extracted, "settings", "defaults", "patterns")
    active_patterns = os.path.join(extracted, "settings", "patterns")
    if os.path.isdir(defaults_patterns):
        return defaults_patterns
    if os.path.isdir(active_patterns):
        return active_patterns
    return None


_NEW_DUPLICATE = re.compile(r"^(?P<base>.+?)\.new\d+(?P<ext>\..+)?$")


def _clean_new_duplicates(dst_patterns):
    """Resolve `.newN` files left by a pattern merge: drop the copy when the base
    file exists, otherwise rename it to the base name."""
    if not os.path.exists(dst_patterns):
        return
    for root, dirs, files in os.walk(dst_patterns):
        for f in files:
            m = _NEW_DUPLICATE.match(f)
            if not m:
                continue
            src_new = os.path.join(root, f)
            target = os.path.join(root, m.group('base') + (m.group('ext') or ''))
            try:
                if os.path.exists(target):
                    os.remove(src_new)
                else:
                    os.replace(src_new, target)
            except Exception:
                pass


def _merge_patterns(src_patterns, dst_patterns, overwrite_exceptions=None):
    """
    Copy shipped patterns into the user's patterns folder.

    - New pattern files are added.
    - Existing user patterns are left alone (manual edits preserved).
    - Files in overwrite_exceptions are always replaced (built-in AI patterns).
    """
    if not src_patterns or not os.path.isdir(src_patterns):
        return

    if overwrite_exceptions is None:
        overwrite_exceptions = PATTERN_OVERWRITE_EXCEPTIONS

    os.makedirs(dst_patterns, exist_ok=True)
    for root, dirs, files in os.walk(src_patterns):
        rel_root = os.path.relpath(root, src_patterns)
        dest_root = os.path.join(dst_patterns, rel_root) if rel_root != "." else dst_patterns
        os.makedirs(dest_root, exist_ok=True)
        for f in files:
            if f.endswith(".pyc") or f == "__pycache__":
                continue
            src_file = os.path.join(root, f)
            dest_file = os.path.join(dest_root, f)
            if f in overwrite_exceptions:
                try:
                    shutil.copy2(src_file, dest_file)
                except Exception:
                    pass
            elif not os.path.exists(dest_file):
                try:
                    shutil.copy2(src_file, dest_file)
                except Exception:
                    pass


# Create a zip backup of `destination`, excluding protected folders/files.
# The new zip is written beside the old one and swapped in only once complete,
# so a failed attempt keeps the previous backup and raises.
# An unreadable file that updates never change is left out instead.
def _create_backup(destination, backup_path, protected_folders, protected_files):
    # Recordings are generated artifacts and can be many gigabytes. Including
    # them makes the updater appear stuck at 30% while it compresses videos.
    excluded_folders = set(protected_folders)
    excluded_folders.update({
        ".git",
        os.path.join("src", "data", "user", "fuzzy_ai_recordings"),
    })
    backup_abs = os.path.abspath(backup_path)
    # A fixed .tmp path could already be a link to the very backup we need to preserve.
    tmp = tempfile.NamedTemporaryFile(dir=os.path.dirname(backup_abs), prefix=".fuzzy-backup-", delete=False)
    try:
        with tmp:
            skip_abs = {backup_abs, backup_abs + ".tmp", tmp.name}
            _write_backup_zip(destination, tmp, excluded_folders, protected_files, skip_abs)
        _replace_when_free(tmp.name, backup_path)
    except BaseException:
        try:
            os.remove(tmp.name)
        except OSError:
            pass
        raise


def _replace_when_free(source, destination):
    """os.replace that waits a few seconds on Windows while antivirus is still checking a new file."""
    for attempt in range(20):
        try:
            return os.replace(source, destination)
        except PermissionError:
            if sys.platform != "win32" or attempt == 19:
                raise
            time.sleep(0.25)


def _raise_walk_error(error):
    raise error


_PRECOMPRESSED_EXTENSIONS = frozenset({
    ".7z", ".bz2", ".gif", ".gz", ".jpeg", ".jpg", ".mov", ".mp4",
    ".png", ".webm", ".webp", ".whl", ".xz", ".zip",
    ".bin", ".onnx", ".pt",  # AI model weights, which barely shrink
})


def _backup_can_skip(relative_path):
    """Whether an update never changes this file, so going back to the old version doesn't need it."""
    name = relative_path.rsplit("/", 1)[-1].lower()  # Windows and macOS ignore case
    if relative_path.startswith("settings/patterns/"):
        return name not in PATTERN_OVERWRITE_EXCEPTIONS and not _NEW_DUPLICATE.match(name)
    if relative_path == INSTALLED_FILES_MANIFEST.replace(os.sep, "/"):
        return False
    return name.endswith(".lock") or relative_path.startswith(("src/data/user/", "settings/profiles/"))


def _write_backup_zip(destination, zip_path, excluded_folders, protected_files, skip_abs):
    excluded_set = set(excluded_folders)
    excluded_prefixes = tuple(p + os.sep for p in excluded_set)

    def leave_out(path, error):
        terminal.warn(f"Left {path} out of the backup: {error}", "updater")

    def raise_unless_gone(error):
        if not isinstance(error, FileNotFoundError):  # a temporary folder can be removed while this runs
            raise error
        leave_out(os.path.relpath(error.filename, destination), error)

    # Zip files can't hold dates before 1980 or after 2107. This uses the nearest one instead (Python 3.8 and newer).
    dates = {"strict_timestamps": False} if sys.version_info >= (3, 8) else {}
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, **dates) as zf:
        for root, dirs, files in os.walk(destination, onerror=raise_unless_gone):
            rel_root = os.path.relpath(root, destination)
            rl = "" if rel_root == "." else rel_root
            if excluded_set:
                next_dirs = []
                for d in dirs:
                    rel_dir = os.path.join(rl, d) if rl else d
                    if rel_dir not in excluded_set and not rel_dir.startswith(excluded_prefixes):
                        next_dirs.append(d)
                dirs[:] = next_dirs
            for f in files:
                if f in protected_files:
                    continue
                # An interrupted backup can leave a NamedTemporaryFile beside the final ZIP.
                if not rl and re.fullmatch(r"\.fuzzy-backup-[a-z0-9_]{8}", f):
                    continue
                absf = os.path.join(root, f)
                arcname = os.path.join(rl, f) if rl else f
                if os.path.abspath(absf) in skip_abs:
                    continue
                # Links can point outside the install or back into the backup itself.
                try:
                    mode = os.lstat(absf).st_mode
                except FileNotFoundError as error:
                    leave_out(arcname, error)
                    continue
                if not stat.S_ISREG(mode):
                    continue
                ext = os.path.splitext(f)[1].lower()
                compress_type = zipfile.ZIP_STORED if ext in _PRECOMPRESSED_EXTENSIONS else zipfile.ZIP_DEFLATED
                relative_path = arcname.replace(os.sep, "/")
                try:
                    # Windows opens a file another program has locked, and only refuses to read it.
                    with open(absf, "rb") as source:
                        source.read(1)
                except OSError as error:
                    # A file that is gone was a temporary one, removed since the folder was listed.
                    if not isinstance(error, FileNotFoundError) and not _backup_can_skip(relative_path):
                        raise OSError(f"{relative_path}: {error}") from error
                    leave_out(relative_path, error)
                    continue
                try:
                    zf.write(absf, arcname, compress_type=compress_type)
                except Exception as error:
                    raise OSError(f"{relative_path}: {error}") from error


# Mark that a backup exists and should be deleted after one full macro launch.
def _mark_backup_pending(destination):
    try:
        with open(os.path.join(destination, ".backup_pending"), "w") as fh:
            fh.write("defer_once")
    except Exception:
        pass


# Public helper: delete backup if pending (call from macro run)
def delete_backup_if_pending():
    # Try both root and /src for marker and backup
    paths_to_check = []
    cwd = os.getcwd()
    # Windows starts the macro from <root>\src, where a "/src" suffix never matches,
    # so drop a trailing "src" component by name on every platform.
    root = os.path.dirname(cwd) if os.path.basename(cwd).lower() == "src" else cwd
    paths_to_check.extend([cwd, root])
    # The launch directory is not always the install root (run_macro.bat cds into src).
    try:
        paths_to_check.append(_installation_root())
    except OSError:
        pass
    checked = set()
    for base in paths_to_check:
        if not base or base in checked:
            continue
        checked.add(base)
        marker = os.path.join(base, ".backup_pending")
        backup = os.path.join(base, "backup_macro.zip")
        try:
            if os.path.exists(marker) or os.path.exists(backup):
                if os.path.exists(marker):
                    try:
                        with open(marker, "r") as fh:
                            marker_state = fh.read().strip()
                    except Exception:
                        marker_state = ""

                    if marker_state == "defer_once":
                        with open(marker, "w") as fh:
                            fh.write("ready")
                        break

                prompt = "A backup from a previous update was found.\nDo you want to delete the backup now? (Recommended if the macro is working fine.)"
                response = msgBoxOkCancel("Delete Backup?", prompt)
                if response:
                    if os.path.exists(marker):
                        os.remove(marker)
                    if os.path.exists(backup):
                        os.remove(backup)
                break
        except Exception as e:
            terminal.warn(f"Could not check for an old backup: {e}", "updater")



# Preserve user data and profiles. Protect the patterns folder during the
# generic overwrite, then merge pattern files with explicit rules so built-in
# patterns can be updated safely.
_UPDATE_PROTECTED_FOLDERS = [
    os.path.join("src", "data", "user"),
    os.path.join("src", "data", "models"),
    os.path.join("settings", "profiles"),
    os.path.join("settings", "patterns"),
]
_UPDATE_PROTECTED_FILES = [".git"]
_GITHUB_HEADERS = {
    "Cache-Control": "no-cache, no-store, must-revalidate",
    "Pragma": "no-cache",
    "Expires": "0",
    "Accept": "application/vnd.github.v3+json",
}


def _read_local_version(destination):
    local_version = "0.0.0"
    local_version_path = os.path.join(destination, "src", "webapp", "version.txt")
    try:
        if os.path.exists(local_version_path):
            with open(local_version_path, "r") as fh:
                local_version = fh.read().strip()
    except Exception:
        local_version = "0.0.0"
    return local_version


def _read_installed_commit(destination):
    """The first 7 characters of the commit this copy was installed from, or "" when that wasn't recorded."""
    try:
        with open(os.path.join(destination, "src", "webapp", "updated_commit.txt"), "r") as fh:
            return fh.read().strip()[:7].lower()
    except (OSError, ValueError):
        return ""


def _newest_linux_commit():
    """The full SHA of the Linux branch's newest commit. Raises when GitHub can't be asked."""
    r = requests.get(LINUX_COMMITS_API, timeout=10, headers=_GITHUB_HEADERS)
    r.raise_for_status()
    return r.json()[0]["sha"]


def _update_linux(destination, progress_callback):
    """Install the Linux branch's newest commit."""
    try:
        _report_update_progress(progress_callback, 25, "Checking latest version")
        newest = _newest_linux_commit()
    except Exception as exc:
        terminal.warn(f"Could not check for updates: {exc}", "updater")
        _report_update_progress(progress_callback, 100, "Update failed: could not fetch remote version")
        msgBox("Update failed", "Could not fetch remote version. Update aborted.")
        return False
    if newest[:7] == _read_installed_commit(destination):
        _report_update_progress(progress_callback, 100, "No update available")
        msgBox("Up to date", "No update available. You have the newest Linux version.")
        return False
    return _install_commit(destination, newest[:7], newest, progress_callback)


def _apply_downloaded_update(destination, extracted, temp_dir, progress_callback, after_apply=None):
    try:
        try:
            _report_update_progress(progress_callback, 78, "Applying update files")
            _apply_update_files(
                extracted, destination, _UPDATE_PROTECTED_FOLDERS, _UPDATE_PROTECTED_FILES, progress_callback
            )
        except Exception as err:
            _report_update_progress(progress_callback, 100, "Update failed: could not apply files")
            recovery = getattr(err, "rollback_recovery", None)
            if recovery:
                msgBox("Update failed", f"Error while applying update files.\n\n{recovery}")
            else:
                msgBox("Update failed", "Error while applying update files.")
            return False

        try:
            _report_update_progress(progress_callback, 84, "Checking AI models")
            _check_ai_models()
        except Exception as e:
            terminal.warn(f"Could not check or download AI models: {e}", "updater")

        # Merge patterns from shipped defaults into the user's patterns folder.
        # settings/patterns is protected above so user edits survive the generic
        # overwrite; defaults/patterns is updated normally and is the catalog of
        # official patterns to add (without replacing existing user copies).
        try:
            _report_update_progress(progress_callback, 86, "Merging patterns")
            src_patterns = _resolve_update_pattern_source(extracted)
            dst_patterns = os.path.join(destination, "settings", "patterns")
            _merge_patterns(src_patterns, dst_patterns, PATTERN_OVERWRITE_EXCEPTIONS)
        except Exception:
            # non-fatal: don't interrupt whole update for pattern merge issues
            pass

        try:
            _clean_new_duplicates(dst_patterns)
        except Exception:
            # Leftover .newN files are optional cleanup after the update already applied.
            pass

        for launcher in ("run_macro.command", "run_macro.sh", "install_dependencies.sh"):
            run_macroPath = os.path.join(destination, launcher)
            if not os.path.exists(run_macroPath):
                continue
            try:
                st = os.stat(run_macroPath)
                os.chmod(run_macroPath, st.st_mode | stat.S_IEXEC)
            except Exception:
                # Best-effort: a failed chmod should not fail an otherwise complete update.
                pass

        if after_apply:
            after_apply()

        _report_update_progress(progress_callback, 96, "Finishing update")
        _run_install_script(destination)

        _report_update_progress(progress_callback, 100, "Update complete")
        msgBox("Update success", "Update complete. You can now relaunch the macro")
        return True
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _run_install_script(destination):
    """Start the platform's dependency installer detached and silent. Fails silently."""
    try:
        import subprocess
        if sys.platform == "win32":
            script = os.path.join(destination, "install_dependencies.bat")
            if os.path.exists(script):
                # CREATE_NO_WINDOW and DETACHED_PROCESS are mutually exclusive (DETACHED_PROCESS wins and flashes consoles).
                subprocess.Popen(["cmd", "/c", "install_dependencies.bat", "--no-launch"], cwd=destination,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
            return
        linux = _is_linux()
        script = os.path.join(destination, "install_dependencies.sh" if linux else "install_dependencies.command")
        if os.path.exists(script):
            st = os.stat(script)
            os.chmod(script, st.st_mode | stat.S_IEXEC)
            # nothing can answer the Linux installer's password prompt here, so only its libraries are updated
            subprocess.Popen(["bash", script, "--libraries-only"] if linux else ["sh", script],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             start_new_session=True, close_fds=True)
    except Exception:
        pass  # Dependency setup is best-effort after the application files have been updated.


def _short_error(error):
    """The error without the long signed part of GitHub's download addresses."""
    return re.sub(r"\?\S+", "", str(error))


def update(t="main", update_channel="stable", progress_callback=None):
    """Install the latest release from the selected update channel, or on Linux the Linux branch's newest commit."""
    _report_update_progress(progress_callback, 0, "Starting update")
    try:
        destination = _installation_root()
    except OSError as exc:
        terminal.error(f"Refusing update: {exc}", "updater")
        _report_update_progress(progress_callback, 100, "Update failed: invalid installation folder")
        return False

    refreshed_result = _run_refreshed_updater(
        destination,
        "update",
        t=t,
        update_channel=update_channel,
        progress_callback=progress_callback,
    )
    if refreshed_result is not None:
        return refreshed_result[1]

    if _is_linux():
        return _update_linux(destination, progress_callback)

    backup_path = os.path.join(destination, "backup_macro.zip")
    local_version = _read_local_version(destination)

    release, problem = None, "No release was found."
    try:
        _report_update_progress(progress_callback, 25, "Checking latest version")
        r = requests.get(GITHUB_RELEASES_API, timeout=10, headers=_GITHUB_HEADERS)
        r.raise_for_status()
        release = _select_release(r.json(), update_channel)
    except Exception as exc:
        problem = _short_error(exc)

    if not release:
        terminal.error(f"Could not fetch remote version: {problem}", "updater")
        _report_update_progress(progress_callback, 100, "Update failed: could not fetch remote version")
        msgBox("Update failed", f"Could not fetch remote version. Update aborted.\n\n{problem}")
        return False

    remote_version = release["tag_name"].lstrip("v")
    zip_link = _release_zip_link(release)

    if not _is_remote_newer(local_version, remote_version):
        _report_update_progress(progress_callback, 100, "No update available")
        msgBox("Up to date", "No update available. Remote version is not newer.")
        return False

    # At this point we know an update is available — prompt the user to
    # start the update. This is intentionally shown after checking so
    # the dialog doesn't appear during the version check.
    if not msgBoxOkCancel("Update available", f"Press OK to update to {remote_version}. Do not close the terminal while it updates."):
        _report_update_progress(progress_callback, 100, "Update cancelled")
        return False

    # create a silent backup (overwrite previous backup) only after confirming
    # that an update will be applied.
    try:
        _report_update_progress(progress_callback, 30, "Creating backup")
        _create_backup(destination, backup_path, [], _UPDATE_PROTECTED_FILES)
        _mark_backup_pending(destination)
    except Exception as exc:
        terminal.error(f"Backup failed: {exc}", "updater")
        _report_update_progress(progress_callback, 100, "Update failed: could not create backup")
        msgBox("Update failed", f"Could not create a backup. Update aborted.\n\n{exc}")
        return False

    zipf = None
    try:
        _report_update_progress(progress_callback, 35, f"Downloading v{remote_version}")
        zipf = _download_update_zip(zip_link, progress_callback, 35, 65)
        _report_update_progress(progress_callback, 68, "Extracting update")
        temp_dir, extracted = _extract_update_zip(zipf)
    except Exception as exc:
        problem = _short_error(exc)
        terminal.error(f"Could not download or extract the update: {problem}", "updater")
        _report_update_progress(progress_callback, 100, "Update failed: could not download or extract")
        msgBox("Update failed", f"Could not download or extract update zip.\n\n{problem}")
        return False
    finally:
        _close_zip(zipf)

    def _clear_commit_marker():
        try:
            webapp_commit = os.path.join(destination, "src", "webapp", "updated_commit.txt")
            if os.path.exists(webapp_commit):
                os.remove(webapp_commit)
        except Exception:
            pass

    return _apply_downloaded_update(destination, extracted, temp_dir, progress_callback, _clear_commit_marker)


def update_from_commit(commit_hash, progress_callback=None):
    """Update the macro from a specific commit hash (zip at /archive/<hash>.zip).

    "latest" installs the current tip of main, or of the Linux branch on Linux.
    """
    _report_update_progress(progress_callback, 0, f"Starting update to {commit_hash}")
    try:
        destination = _installation_root()
    except OSError as exc:
        terminal.error(f"Refusing update: {exc}", "updater")
        _report_update_progress(progress_callback, 100, "Update failed: invalid installation folder")
        return False

    refreshed_result = _run_refreshed_updater(
        destination,
        "update_from_commit",
        commit_hash=commit_hash,
        progress_callback=progress_callback,
    )
    if refreshed_result is not None:
        return refreshed_result[1]

    ref = commit_hash
    if commit_hash.lower() == "latest":
        ref = f"refs/heads/{LINUX_BRANCH}" if _is_linux() else "main"
    return _install_commit(destination, commit_hash, ref, progress_callback)


def _install_commit(destination, commit_hash, ref, progress_callback):
    """Ask, then install the source archive of a commit or branch. commit_hash is what the user sees."""
    if not msgBoxOkCancel("Update available", f"Press OK to update to commit {commit_hash}. Do not close the terminal while it updates."):
        _report_update_progress(progress_callback, 100, "Update cancelled")
        return False

    remote_zip = f"https://github.com/Fuzzy-Team/Fuzzy-Macro/archive/{ref}.zip"
    backup_path = os.path.join(destination, "backup_macro.zip")

    try:
        _report_update_progress(progress_callback, 15, "Creating backup")
        _create_backup(destination, backup_path, [], _UPDATE_PROTECTED_FILES)
        _mark_backup_pending(destination)
    except Exception as exc:
        terminal.error(f"Backup failed: {exc}", "updater")
        _report_update_progress(progress_callback, 100, "Update failed: could not create backup")
        msgBox("Update failed", f"Could not create a backup. Update aborted.\n\n{exc}")
        return False

    zipf = None
    zip_comment = b""
    try:
        _report_update_progress(progress_callback, 35, f"Downloading {commit_hash}")
        zipf = _download_update_zip(remote_zip, progress_callback, 35, 65)
        _report_update_progress(progress_callback, 68, "Extracting update")
        temp_dir, extracted = _extract_update_zip(zipf)
        zip_comment = zipf.comment
    except Exception as exc:
        problem = _short_error(exc)
        terminal.error(f"Could not download or extract the update: {problem}", "updater")
        _report_update_progress(progress_callback, 100, "Update failed: could not download or extract")
        msgBox("Update failed", f"Could not download or extract update zip for the specified commit.\n\n{problem}")
        return False
    finally:
        _close_zip(zipf)

    if _is_linux() and not os.path.isfile(os.path.join(extracted, LINUX_ONLY_FILE)):
        shutil.rmtree(temp_dir, ignore_errors=True)
        _report_update_progress(progress_callback, 100, "Update failed: not a Linux version")
        msgBox("Update failed", f"Commit {commit_hash} does not support Linux. Nothing was changed.")
        return False

    def _write_commit_marker():
        try:
            webapp_commit = os.path.join(destination, "src", "webapp", "updated_commit.txt")
            with open(webapp_commit, "w") as fh:
                # GitHub stores the commit SHA in the zip comment, which names what "latest" fetched.
                fh.write((zip_comment.decode("ascii", "ignore").strip() or commit_hash)[:7])
        except Exception:
            pass

    return _apply_downloaded_update(destination, extracted, temp_dir, progress_callback, _write_commit_marker)


def check_for_updates_silent(update_channel="stable"):
    """
    Silently check if an update is available without downloading or showing popups.
    Uses GitHub releases API to find the latest version based on the update channel.
    Linux compares the Linux branch's newest commit with the installed one instead.
    
    Args:
        update_channel: "stable" (non-prerelease) or "beta" (includes prerelease)
    
    Returns a dict with 'available' (bool), 'current_version' (str), and 'latest_version' (str).
    Returns None on error.
    """
    try:
        destination = _installation_root()
        local_version = _read_local_version(destination)
        if _is_linux():
            installed = _read_installed_commit(destination)
            if not installed and os.path.exists(os.path.join(destination, ".git")):
                return None  # a Git checkout is updated with Git
            newest = _newest_linux_commit()[:7]
            return {
                'available': newest != installed,
                'current_version': f"{local_version} - {installed}" if installed else local_version,
                'latest_version': newest
            }
        r = requests.get(GITHUB_RELEASES_API, timeout=10, headers=_GITHUB_HEADERS)
        r.raise_for_status()
        release = _select_release(r.json(), update_channel)
        if not release:
            return None
        remote_version = release["tag_name"].lstrip("v")

        is_newer = _is_remote_newer(local_version, remote_version)
        
        return {
            'available': is_newer,
            'current_version': local_version,
            'latest_version': remote_version
        }
    except Exception as e:
        terminal.warn(f"Could not check for updates: {e}", "updater")
        return None
