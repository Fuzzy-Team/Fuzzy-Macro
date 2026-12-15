# How Fuzzy Macro runs

[main.py](src/main.py) checks dependencies and passes the macro entry point to [runApp](src/modules/app.py). The app manages the GUI and starts the macro in a separate process. Shared state and queues carry commands, status and logs between processes.

## Follow a setting from the UI to a task

1. Start in [webapp](src/webapp) and follow the JavaScript Eel call to its Python handler in [gui.py](src/gui.py). For calls back into JavaScript, check the scripts selected by `eel.init`.
2. Look up the default in [settings_defaults.py](src/modules/misc/settings_defaults.py). [settingsManager.py](src/modules/misc/settingsManager.py) exposes settings to callers. [MacroProfileStore](src/modules/misc/macro_profile.py) handles profile migrations, validation, locking and writes.
3. Follow `task_priority_order` in [macro_loop.py](src/modules/macro_loop.py) to see when a task runs. Look in [macro](src/modules/macro) for the task itself. For example, quest matching lives in [quest_planning.py](src/modules/quest_planning.py) and quest actions live in [quests.py](src/modules/macro/quests.py).

## Trace a movement or detection bug

- For a bad route, trace the [path](paths) through [navigation.py](src/modules/macro/navigation.py). For a gather pattern, check [gather.py](src/modules/macro/gather.py) and the names supplied by [pattern_environment.py](src/modules/macro/pattern_environment.py).
- For incorrect input, follow calls into [controls](src/modules/controls). For a missed detection, check the captured region in [screenshot.py](src/modules/screen/screenshot.py) before changing [image matching](src/modules/screen/imageSearch.py) or [OCR](src/modules/screen/ocr.py).

Some modules read data relative to `src/` at import time. [The test setup](tests/conftest.py) changes the working directory there, so use `tmp_path` for test output.
