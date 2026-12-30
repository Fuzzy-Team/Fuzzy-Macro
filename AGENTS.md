# Fuzzy Macro

Keep shared features working on Windows 10+, macOS 10.12+ and Linux (Roblox through Sober, Cordial or Nightcap, on X11 and Wayland) with Python 3.7 through 3.12. Apple Silicon requires macOS 13+.

Intel Macs run Python 3.7 (below macOS 10.15) or 3.8 (10.15 and later). For those two versions CI checks syntax only, not newer standard library calls. Do not use newer syntax or standard library features, such as `:=` or `f"{value=}"`; one such line stops the macro from starting.

Make the smallest change that fully solves the problem. Leave unrelated cleanup, refactors and formatting out of the PR.

## Platform changes

- Keep macro logic shared. Put native input in `src/modules/controls` and capture, OCR and window handling in `src/modules/screen`.
- Check each OS explicitly before native imports and permission prompts. Never use a bare `else` for macOS; Linux would run it. Port OS-specific features such as the macOS virtual display only on request.
- For startup or dependency changes, check all three launchers and installers. Keep the installers parallel and declare each platform's dependencies directly in its `.bat`, `.command` or `.sh` file.

## Runtime behavior

- If several paths or patterns fail alike, trace the shared engine first. Before removing imports, check which names scripts in `paths/` and `settings/` inherit through `exec`.
- Give new settings defaults. For new tasks, migrate a temporary copy of an older profile. Verify the new task appears in `task_priority_order` and existing tasks retain their custom order.
- For new `eel.expose` calls, choose a script matched by `allowed_extensions` in `src/gui.py` or update that list. Eel skips other scripts.

## UI

- Before building or changing UI, read [DESIGN.md](DESIGN.md).
- Show UI work as screenshots inside the full macro window, never as a panel on its own, so the user can judge whether it fits its surroundings. Show reports as the full image or browser page they open as. Treat drafts as ideas only until the user picks one to build.

## Searching history

- When searching history with `git log -S` or `-G`, use `--branches --remotes --tags` instead of `--all`, and add a path such as `-- '*.py'` when you can. `--all` also walks thousands of tool checkpoint refs and can take over a minute.

## Releases

- Releases ship every tracked file except those in `.fuzzignore`. When you add a file or folder that users don't need, such as tests, tooling, docs or dev assets, add it to `.fuzzignore`. Never list anything the macro reads at runtime.

## Pull requests

- Label every PR when you open it, and update the labels if the change grows: one type (`bug`, `enhancement`, `performance`, `maintenance`, `documentation` or `dependencies`), up to two `area:` labels, one `size:` label for the lines added plus removed, and any platform, event or status label that fits. `gh label list --limit 100` describes them all.
- Leave `needs live test` off by default. Add it only when a specific behavior still needs verification in Bee Swarm Simulator, such as whether a route reaches its target or Roblox registers a timed input. State in the PR what to check in-game and why offline checks can't settle it.
- Skip the label when tests, saved screenshots or an app preview can verify the change, even if nobody ran the macro. Examples include task ordering, OCR fixes verified against captured frames, UI layout and report formatting.
- When a PR makes the docs at fuzzymacro.com/docs out of date, also open a PR updating them in [Fuzzy-Macro-Docs](https://github.com/Fuzzy-Team/Fuzzy-Macro-Docs).

## Verification

- Run `python check.py` at the repo root. It includes the Eel bridge check. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup.
- Get the Python for these checks from `PY="$(python3.9 tests/check_env.py)"` and run them with `"$PY" check.py`. The first run builds an environment under `~/.cache/fuzzy-macro-checks`; every checkout then reuses it. Keep it after testing and never install anything else into it. In your final message, tell the user it is left over, where it is, and that they can delete it when no checks are running.
- On macOS, also run the full suite locally with Python 3.9: `"$PY" check.py test --full`.
- If a check needs other packages, use a temporary virtual environment and trash it afterwards, even on failure. Uninstall only tools or runtimes you installed for these checks. Leave existing installations intact.
- Report which platforms you tested and what remains unverified. Ask before running the live macro or controlling the keyboard or mouse.
