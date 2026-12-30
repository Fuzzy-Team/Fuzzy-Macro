"""Build the release folder and zip that the updater downloads.

Usage: build_release.py [TAG] [--out DIR]

Copies every tracked file except the ones .fuzzignore lists into
DIR/Fuzzy-Macro-<TAG>/ and zips that folder next to it. The updater expects
the zip to hold exactly one top-level folder.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

# The updater refuses a release without these, so fail here instead of at install time.
REQUIRED_FILES = (
    "beesmas.txt",
    ".gitignore",
    "run_macro.command",
    "src/main.py",
    "src/modules/misc/update.py",
    "src/webapp/version.txt",
)


def git_files(*args):
    out = subprocess.run(["git", "ls-files", "-z", "--cached", *args], check=True, capture_output=True).stdout
    return [os.fsdecode(path) for path in out.split(b"\0") if path]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tag", nargs="?", default="")
    parser.add_argument("--out", default="dist")
    args = parser.parse_args()

    name = "Fuzzy-Macro-" + (args.tag or "dev")
    folder = os.path.join(args.out, name)

    left_out = set(git_files("--ignored", "--exclude-from=.fuzzignore"))
    files = [path for path in git_files() if path not in left_out]

    missing = [path for path in REQUIRED_FILES if path not in files]
    if missing:
        sys.exit("Release would be missing: " + ", ".join(missing) + " (check .fuzzignore)")

    if args.tag:
        with open("src/webapp/version.txt", encoding="utf-8") as fh:
            version = fh.read().strip()
        if version != args.tag.lstrip("v"):
            sys.exit(f"src/webapp/version.txt is {version!r} but the release tag is {args.tag!r}")

    # samefile, not a path comparison: different spellings can name one folder on case-insensitive disks
    if os.path.exists(folder):
        parent = os.path.realpath(".")
        while True:
            if os.path.samefile(parent, folder):
                sys.exit(f"Output folder {folder} contains the checkout; pick another --out")
            if os.path.dirname(parent) == parent:
                break
            parent = os.path.dirname(parent)

    # A leftover file from an earlier build would end up in the zip, so a failed cleanup must stop the build
    if os.path.lexists(folder):
        shutil.rmtree(folder)
    for path in files:
        if os.path.islink(path):
            sys.exit(f"Refusing to ship symlink {path}")
        destination = os.path.join(folder, path)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copy2(path, destination)

    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    with open(os.path.join(folder, "src/webapp/build.json"), "w", encoding="utf-8") as stamp:
        json.dump({"commit": commit}, stamp)
    archive = shutil.make_archive(folder, "zip", root_dir=args.out, base_dir=name)
    print(f"Built {archive}: {len(files)} files, {len(left_out)} left out by .fuzzignore")


if __name__ == "__main__":
    main()
