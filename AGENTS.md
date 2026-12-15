# Fuzzy Macro

## Platform support

Support Windows 10+, macOS 10.12+ (13+ on Apple Silicon) and Python 3.9–3.12.

- Keep macro logic shared. Isolate native input in `src/modules/controls` and capture, OCR and window handling in `src/modules/screen`.
- Check Windows and macOS explicitly so a future Linux build falls into neither branch. Load native imports and show permission prompts only on the relevant OS. Keep features like the macOS virtual display platform-specific unless asked to port them.
- For dependency or startup changes, check both platforms' installers and launchers. Keep the installers parallel, listing each platform's dependencies directly in its `.bat` or `.command` file.

## Paths and profiles

- When several paths or patterns fail alike, check the engine first. Before removing imports, check whether scripts in `paths/` or `settings/` use those names through `exec`.
- Give new settings defaults. When adding a task, test migration on a temporary copy of an older profile. Verify that `task_priority_order` includes the new task and preserves the user's custom order.

## Verification

- Ask before running the live macro or controlling the keyboard or mouse.
- Run `python check.py` from the repo root. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and the full macOS suite. For platform changes, report which systems you tested and what remains unverified.
- For Eel changes, run the bridge check. Eel discovers `eel.expose` calls only in scripts matched by `allowed_extensions` in `src/gui.py`. Use a matched script or update that list.
