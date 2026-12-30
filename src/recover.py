"""Offline recovery. Keep this independent of the GUI, profile migrations and installed packages."""
import ast
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile


def installation():
    here = Path(__file__).resolve().parent
    if here.name == "updates":
        here = here.parents[2]
    if here.name != "src":
        raise ValueError("Run recovery from the Fuzzy Macro installation.")
    return here.parent


def folder(root):
    path = Path(root)
    for part in ("src", "data", "user", "updates"):
        path = path / part
        if path.is_symlink():
            raise ValueError("The update folder cannot be a link.")
    return path


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(path.parent), delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(f.name, path)
        finally:
            if os.path.exists(f.name):
                os.unlink(f.name)


def state(root):
    try:
        data = json.loads((folder(root) / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"enabled": []}
    if not isinstance(data, dict) or not isinstance(data.get("enabled"), list):
        raise ValueError("Could not read the update state.")
    return data


def save(root, data):
    write(folder(root) / "state.json", json.dumps(data, sort_keys=True).encode())


def acquire(root):
    """Hold the returned handle until the app or standalone repair process exits."""
    directory = folder(root)
    directory.mkdir(parents=True, exist_ok=True)
    lock = (directory / "running.lock").open("a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        lock.close()
        raise RuntimeError("Close Fuzzy Macro before changing this installation.") from exc
    return lock


def safe_path(root, name):
    path = Path(root)
    for part in name.split("/"):
        if (part in ("", ".", "..") or ":" in part or "\\" in part or
                part.endswith((" ", ".")) or part.lower() == ".git"):
            raise ValueError("Invalid file in recovery data.")
        path = path / part
        if path.is_symlink():
            raise ValueError("Cannot restore through a link.")
    base = str(Path(root).resolve())
    if os.path.commonpath([base, str(path.resolve())]) != base:
        raise ValueError("Recovery path leaves the installation.")
    return path


PROFILE_DIRS = ("settings/profiles", "settings/patterns")
METADATA = ("src/data/user/current_profile.txt", "src/data/user/installed_files.json",
            "src/webapp/updated_commit.txt")


def profile_changes(root, extracted):
    """Find a compatible copy for every profile the target cannot read. Never execute target code."""
    source = Path(extracted) / "src/modules/misc/macro_profile.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    versions = [len(ast.literal_eval(node.value)) for node in ast.walk(tree)
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "MIGRATIONS"
                                                        for t in node.targets)]
    if len(versions) != 1:
        raise ValueError("Could not verify the target profile format.")
    supported = versions[0]
    changes = {}
    for marker in safe_path(root, "settings/profiles").glob("*/.migration_version"):
        relative = "settings/profiles/" + marker.parent.name
        safe_path(root, relative + "/.migration_version")
        if int(marker.read_text().strip()) <= supported:
            continue
        current = state(root)
        visited = set()
        while current.get("checkpoint") and current["checkpoint"] not in visited:
            visited.add(current["checkpoint"])
            previous = checkpoint_path(root, current)
            copy = safe_path(previous, relative)
            saved_marker = safe_path(copy, ".migration_version")
            if saved_marker.is_file() and int(saved_marker.read_text().strip()) <= supported:
                changes[relative] = copy
                break
            current = json.loads((previous / "previous.json").read_text(encoding="utf-8"))
        else:
            raise ValueError("No compatible saved copy of " + marker.parent.name +
                             " exists. Stay on this version or restore an earlier backup.")
    return changes


def prepare(root, target, base=False, extracted=None):
    """Journal the last state before changing any code or enabling a new selection."""
    old = state(root)
    if old.get("pending"):
        raise ValueError("Finish or restore the previous update first.")
    directory = folder(root)
    directory.mkdir(parents=True, exist_ok=True)
    write(directory / "recover.py", Path(__file__).read_bytes())
    checkpoint = Path(tempfile.mkdtemp(prefix="before-", dir=str(directory)))
    for name in PROFILE_DIRS:
        source = safe_path(root, name)
        if source.exists():
            if any(p.is_symlink() for p in source.rglob("*")):
                raise ValueError("Move links out of your profiles and patterns before updating.")
            shutil.copytree(str(source), str(checkpoint / name))
    for name in METADATA:
        source = safe_path(root, name)
        if source.is_file():
            write(checkpoint / name, source.read_bytes())
    if base:
        shutil.copyfile(str(Path(root) / "backup_macro.zip"), str(checkpoint / "base.zip"))
        if extracted:
            added = []
            for file in Path(extracted).rglob("*"):
                name = file.relative_to(extracted).as_posix()
                if file.is_file() and not name.startswith(("settings/", "src/data/", ".git/")):
                    if not safe_path(root, name).exists():
                        added.append(name)
            write(checkpoint / "added.json", json.dumps(added).encode())
    write(checkpoint / "previous.json", json.dumps(old).encode())
    save(root, dict(target, checkpoint=checkpoint.name, pending="writing" if base else "ready"))


def checkpoint_path(root, current):
    name = current.get("checkpoint", "")
    if not name.startswith("before-") or not name.replace("-", "").replace("_", "").isalnum():
        raise ValueError("There is no saved version to restore.")
    return safe_path(root, "src/data/user/updates/" + name)


def restore(root):
    previous = checkpoint_path(root, state(root))
    old = json.loads((previous / "previous.json").read_text(encoding="utf-8"))
    archive = previous / "base.zip"
    saved = Path(tempfile.mkdtemp(prefix="preserved-", dir=str(folder(root))))
    if archive.is_file():
        with zipfile.ZipFile(str(archive)) as z:
            if not {"src/main.py", "src/modules/misc/update.py"}.issubset(z.namelist()) or z.testzip():
                raise ValueError("The backup is incomplete.")
            added = previous / "added.json"
            if added.is_file():
                for name in json.loads(added.read_text(encoding="utf-8")):
                    if name.startswith(("settings/", "src/data/")):
                        raise ValueError("Invalid added file in backup.")
                    dest = safe_path(root, name)
                    if dest.is_file():
                        copy = safe_path(saved, name)
                        copy.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(dest, copy)
            for info in z.infolist():
                name = info.filename
                if info.is_dir() or name.startswith(("settings/profiles/", "settings/patterns/",
                                                     "src/data/user/", "src/data/models/")):
                    continue
                dest = safe_path(root, name)
                if dest.exists():
                    write(saved / name, dest.read_bytes())
                write(dest, z.read(info))
                if name.endswith(".command"):
                    dest.chmod(0o755)
    # Keep the newer profile generation intact, including profiles created after the update.
    for name in PROFILE_DIRS + METADATA:
        dest = safe_path(root, name)
        src = safe_path(previous, name)
        if dest.exists():
            (saved / name).parent.mkdir(parents=True, exist_ok=True)
            os.replace(dest, saved / name)
        if src.is_dir():
            shutil.copytree(str(src), str(dest))
        elif src.is_file():
            write(dest, src.read_bytes())
    save(root, old)
    return saved


def begin_launch(root):
    current = state(root)
    if current.get("pending") in ("writing", "starting"):
        restore(root)
        return False
    if current.get("pending") == "ready":
        save(root, dict(current, pending="starting"))
    return True


def ready(root):
    current = state(root)
    if current.get("pending") == "starting":
        del current["pending"]
        save(root, current)


def disable(root):
    try:
        current = state(root)
    except ValueError:
        current = {"enabled": []}
    if current.get("pending") == "writing":
        restore(root)
        current = state(root)
    current.pop("pending", None)
    current["enabled"] = []
    save(root, current)


if __name__ == "__main__":
    try:
        location = installation()
        with acquire(location):
            action = sys.argv[1] if len(sys.argv) > 1 else input(
                "Enter 1 to disable all tests or 2 to restore the previous version. Enter to cancel. ").strip()
            if action in ("disable", "1"):
                disable(location)
                print("All tests disabled. Open Fuzzy Macro again.")
            elif action in ("restore", "2"):
                kept = restore(location)
                print("Restored the previous version. Newer files were kept in", kept)
            elif action:
                sys.exit("Choose disable or restore.")
    except Exception as error:
        sys.exit(str(error))
