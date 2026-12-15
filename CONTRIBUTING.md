# Contributing to Fuzzy Macro

Read the [architecture guide](ARCHITECTURE.md) to find the code behind a feature. For platform and profile conventions, see [AGENTS.md](AGENTS.md).

## Run checks without launching the macro

Install Python 3.12 and Node.js. From the repository root, create a virtual environment.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
```

**macOS**

```sh
python3.12 -m venv .venv
source .venv/bin/activate
```

On either platform, install the check tools once and run the checks.

```sh
python -m pip install -r tests/requirements-dev.txt
python check.py
```

Run `python check.py` again after changes. It stops at the first failing group. To rerun one group, use:

- `python check.py compile` for Python syntax, including paths and patterns.
- `python check.py lint` for Ruff, the Eel bridge, JavaScript syntax and ShellCheck.
- `python check.py test` for portable tests covering patterns, profiles, settings and quest planning.

## Full macOS suite

Some tests import Apple frameworks. To match [CI](.github/workflows/checks.yml), open a fresh terminal at the repo root and use Python 3.9.

```sh
python3.9 -m venv .venv-macos
source .venv-macos/bin/activate
python -m pip install -r tests/requirements-macos.txt
python check.py test --full
```

## Submit a change

Keep fixes focused. For a regression, add a test alongside the affected tests and use temporary files for profile data. Match the surrounding code style.

Use a short title such as `[UI] Fix settings search on Windows`. Explain how to reproduce the problem and what changed. List the checks you ran and any platform behavior you couldn't verify. For UI changes, include a screenshot with private information removed.
