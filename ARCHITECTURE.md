# How Fuzzy Macro runs

[main.py](src/main.py) checks dependencies and passes the macro entry point to [runApp](src/modules/app.py). The app runs the GUI and starts the macro in a separate process. The two share state and use queues to pass commands and logs.

## Follow a setting from the UI to a task

1. Start in [webapp](src/webapp) and follow the JavaScript Eel call to its Python handler in [gui.py](src/gui.py). For calls back into JavaScript, check the scripts selected by `eel.init`.
2. Find the default in [settings_defaults.py](src/modules/misc/settings_defaults.py). [settingsManager.py](src/modules/misc/settingsManager.py) exposes settings to callers. [MacroProfileStore](src/modules/misc/macro_profile.py) handles migrations, validation and locking. [PresetAccountStore](src/modules/misc/preset_store.py) saves the result as two JSON files: `settings/presets/<name>.json`, which people share, and `settings/accounts/<name>.json`, which stays private. Add every new setting to one of the two lists in [settings_split.py](src/modules/misc/settings_split.py).
3. Follow `task_priority_order` in [macro_loop.py](src/modules/macro_loop.py) to see when a task runs. For quests, [quest_planning.py](src/modules/quest_planning.py) matches objectives and [quests.py](src/modules/macro/quests.py) handles the actions.

## Trace a movement or detection bug

- If the macro takes a wrong turn, trace the [path](paths) through [navigation.py](src/modules/macro/navigation.py). For a gather pattern, check [gather.py](src/modules/macro/gather.py) and the names supplied by [pattern_environment.py](src/modules/macro/pattern_environment.py).
- If a keypress or click goes missing, follow the call into [controls](src/modules/controls).
- If the macro misses something on screen, check the captured region in [screenshot.py](src/modules/screen/screenshot.py) before changing [image matching](src/modules/screen/imageSearch.py) or [OCR](src/modules/screen/ocr.py).

Some modules read data relative to `src/` at import time. [The test setup](tests/conftest.py) changes the working directory there, so use `tmp_path` for test output.
