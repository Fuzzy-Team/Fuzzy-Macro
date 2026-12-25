# Contributing to Fuzzy Macro

The [architecture guide](ARCHITECTURE.md) shows how a setting reaches a task and where to look when a route or screen check fails.

## Run checks without launching the macro

Install Python 3.12 and Node.js. Open a terminal at the repository root and follow the steps for your OS.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
```

**macOS and Linux**

```sh
python3.12 -m venv .venv
source .venv/bin/activate
```

With the environment active, install the tools once and run the checks.

```sh
python -m pip install -r tests/requirements-dev.txt
python check.py
```

After each change, run `python check.py`. It stops at the first failure. You can rerun just the group that failed.

- `python check.py compile` for Python syntax, including paths and patterns.
- `python check.py lint` for Ruff, the Eel bridge, JavaScript syntax and ShellCheck.
- `python check.py test` for portable tests covering patterns, profiles, settings and quest planning.

### Share one environment between checkouts

If you work in several checkouts or worktrees, `tests/check_env.py` builds one environment under `~/.cache/fuzzy-macro-checks` and prints its Python. Later runs reuse it until a requirements file changes. It installs with [uv](https://docs.astral.sh/uv/) if you have it and pip otherwise.

```sh
PY="$(python3.12 tests/check_env.py)"
"$PY" check.py
```

The folder stays on your computer after the checks finish. You can delete it when no checks are running, and the next run rebuilds it with the newest package releases.

## Full macOS suite

Some tests import Apple frameworks. Open a fresh terminal at the repo root and use Python 3.9.

```sh
python3.9 -m venv .venv-macos
source .venv-macos/bin/activate
python -m pip install -r tests/requirements-macos.txt
python check.py test --full
```

## Submit a change

For a regression, add a test that fails before the fix and passes afterward. Use a temporary profile so the test leaves your settings alone. See [AGENTS.md](AGENTS.md) for platform and migration rules.

Use a short title such as `[UI] Fix settings search on Windows`. Explain how to reproduce the problem and what changed. List the checks you ran and any platform behavior you couldn't verify. For UI changes, include a screenshot with private information removed.
