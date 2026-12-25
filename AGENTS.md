# Fuzzy Macro

Keep shared features working on Windows 10+ and macOS 10.12+ with Python 3.9 through 3.12. Apple Silicon requires macOS 13+.

## Platform changes

- Keep macro logic shared. Put native input in `src/modules/controls` and capture, OCR and window handling in `src/modules/screen`.
- Check each OS explicitly before native imports and permission prompts. Leave Linux outside both branches for future support. Port OS-specific features such as the macOS virtual display only on request.
- For startup or dependency changes, check both launchers and installers. Keep the installers parallel and declare each platform's dependencies directly in its `.bat` or `.command` file.

## Runtime behavior

- If several paths or patterns fail alike, trace the shared engine first. Before removing imports, check which names scripts in `paths/` and `settings/` inherit through `exec`.
- Give new settings defaults. For new tasks, migrate a temporary copy of an older profile. Verify the new task appears in `task_priority_order` and existing tasks retain their custom order.
- For new `eel.expose` calls, choose a script matched by `allowed_extensions` in `src/gui.py` or update that list. Eel skips other scripts.

## Searching history

- When searching history with `git log -S` or `-G`, use `--branches --remotes --tags` instead of `--all`, and add a path such as `-- '*.py'` when you can. `--all` also walks thousands of tool checkpoint refs and can take over a minute.

## Releases

- Releases ship every tracked file except those in `.fuzzignore`. When you add a file or folder that users don't need, such as tests, tooling, docs or dev assets, add it to `.fuzzignore`. Never list anything the macro reads at runtime.

## Verification

- Run `python check.py` at the repo root. It includes the Eel bridge check. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup.
- On macOS, also run the full suite locally with Python 3.9. In a virtual environment, run `python -m pip install -r tests/requirements-macos.txt` and then `python check.py test --full`.
- Use a temporary virtual environment if dependencies are missing. After testing, even on failure, trash any temporary environment you created and uninstall only tools or runtimes you installed for these checks. Leave existing installations intact.
- Report which platforms you tested and what remains unverified. Ask before running the live macro or controlling the keyboard or mouse.
