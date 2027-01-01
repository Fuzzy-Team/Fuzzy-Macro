"""The launcher refuses a virtual environment that is missing files; the installer must repair it."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
INSTALLER = ROOT / "install_dependencies.command"
LAUNCHER = ROOT / "run_macro.command"
bash_only = pytest.mark.skipif(sys.platform != "darwin", reason="the launcher and installer are macOS shell scripts")


def _bash(script, cwd, check=True):
    return subprocess.run(["/bin/bash", "-c", script], cwd=cwd, text=True, capture_output=True, check=check)


def _between(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


@bash_only
def test_shell_scripts_parse():
    for script in (INSTALLER, LAUNCHER):
        _bash(f'/bin/bash -n "{script}"', cwd=ROOT)


@bash_only
def test_installer_repairs_an_environment_the_launcher_refuses(tmp_path):
    """"Virtual environment already exists" skipped a folder with an empty activate, which the launcher
    rejects (exit 78), so every launch offered the installer again and it never fixed anything."""
    env = tmp_path / "fuzzy-macro-env"
    fake_python = tmp_path / "fake-python"
    log = tmp_path / "calls.log"
    fake_python.write_text(f'#!/bin/bash\necho "$@" >> "{log}"\nif [ "$1" = "-c" ]; then echo 3.9; fi\n')
    fake_python.chmod(0o755)
    (env / "bin").mkdir(parents=True)
    (env / "pyvenv.cfg").write_text("home = /fake\n")
    (env / "bin" / "activate").write_text("")
    for name in ("python", "pip"):
        (env / "bin" / name).symlink_to(fake_python)

    installer = _between(INSTALLER.read_text(encoding="utf-8"), "venv_complete() {", "activate_virtual_env() {") + _between(
        INSTALLER.read_text(encoding="utf-8"), "venv_ver=$(", "#Check if python ver is installed"
    )
    launcher = _between(LAUNCHER.read_text(encoding="utf-8"), "run_with_venv() (", "\noffer_installer() {")
    prelude = f'VENV_PATH="{env}"\nPYTHON_CMD="{fake_python}"\n'

    # The launcher refuses the incomplete environment...
    refused = _bash(prelude + launcher + '\nrun_with_venv; echo "rc=$?"', cwd=tmp_path, check=False)
    assert "incomplete" in refused.stderr and refused.stdout.strip().endswith("rc=78")

    # ...and the installer no longer treats it as ready: it runs venv on the folder in place.
    ready = _bash(prelude + installer + '\n[ -n "$venv_ready" ] && echo ready || echo "not ready"', cwd=tmp_path)
    assert "not ready" in ready.stdout
    assert log.read_text().startswith("-c ") and "-m venv" not in log.read_text()  # only the version probe so far
    created = _bash(prelude + installer + "\ncreate_virtual_env", cwd=tmp_path)
    assert "Repairing incomplete virtual environment" in created.stdout
    assert f"-m venv {env}" in log.read_text()

    # A complete environment is left alone, a missing one is created.
    (env / "bin" / "activate").write_text("# activate\n")
    ready = _bash(prelude + installer + '\n[ -n "$venv_ready" ] && echo ready || echo "not ready"', cwd=tmp_path)
    assert "ready" in ready.stdout and "not ready" not in ready.stdout
    log.write_text("")
    kept = _bash(prelude + installer + "\ncreate_virtual_env", cwd=tmp_path)
    assert "already exists" in kept.stdout and "-m venv" not in log.read_text()
    made = _bash(prelude + installer + f'\nVENV_PATH="{tmp_path / "fresh-env"}"\n' + "create_virtual_env", cwd=tmp_path)
    assert "Creating virtual environment" in made.stdout and "-m venv" in log.read_text()


@bash_only
def test_running_venv_on_a_broken_environment_restores_activate_and_keeps_libraries(tmp_path):
    """The repair itself: `python -m venv` on the existing folder rewrites activate and keeps site-packages."""
    env = tmp_path / "env"
    created = subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(env)], capture_output=True, text=True)
    assert created.returncode == 0, created.stderr
    marker = env / "lib"
    site_packages = next(marker.glob("python*/site-packages"))
    (site_packages / "kept_library.py").write_text("")
    activate = env / "bin" / "activate"
    activate.write_text("")
    (env / "bin" / "pip").write_text("#!/bin/bash\n")
    (env / "bin" / "pip").chmod(0o755)

    installer = _between(INSTALLER.read_text(encoding="utf-8"), "venv_complete() {", "activate_virtual_env() {")
    # The real venv module, without the pip bootstrap, so the test stays quick and offline.
    venv_python = tmp_path / "venv-python"
    venv_python.write_text(f'#!/bin/bash\nexec "{sys.executable}" -m venv --without-pip "${{@: -1}}"\n')
    venv_python.chmod(0o755)
    repaired = _bash(
        f'VENV_PATH="{env}"\nPYTHON_CMD="{venv_python}"\n' + installer + "\ncreate_virtual_env && venv_complete",
        cwd=tmp_path,
    )
    assert "Repairing incomplete virtual environment" in repaired.stdout
    assert activate.stat().st_size > 0
    assert (site_packages / "kept_library.py").exists()

    # The launcher accepts the repaired environment.
    (tmp_path / "main.py").write_text("print('macro started')\n")
    launcher = _between(LAUNCHER.read_text(encoding="utf-8"), "run_with_venv() (", "\noffer_installer() {")
    launched = _bash(
        f'VENV_PATH="{env}"\n' + launcher + '\nrun_with_venv; echo "rc=$?"', cwd=tmp_path, check=False
    )
    assert "macro started" in launched.stdout and launched.stdout.strip().endswith("rc=0")
    assert "incomplete" not in launched.stderr


def test_main_distinguishes_bundled_modules_from_dependencies():
    import importlib.util

    spec = importlib.util.spec_from_file_location("fuzzy_main_check", ROOT / "src" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.is_bundled_module_name("gui")
    assert mod.is_bundled_module_name("modules.app")
    assert mod.is_bundled_module_name("paths.foo")
    assert not mod.is_bundled_module_name("cv2")
    assert not mod.is_bundled_module_name(None)


def test_missing_dependency_right_after_install_does_not_start_the_installer_again(monkeypatch):
    import runpy

    from modules.misc import messageBox

    boxes, launches = [], []
    monkeypatch.setattr(messageBox, "msgBox", lambda title, text: boxes.append(text))
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: launches.append(args))
    monkeypatch.setitem(sys.modules, "requests", None)  # importing it raises ModuleNotFoundError
    monkeypatch.delenv("FUZZY_DEFER_INSTALL", raising=False)
    main_py = str(ROOT / "src" / "main.py")

    monkeypatch.setenv("FUZZY_AFTER_INSTALL", "1")
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(main_py, run_name="__main__")
    assert stopped.value.code == 1
    assert "requests" in boxes[0] and not launches

    # A normal start still runs the installer.
    with pytest.raises(SystemExit) as installing:
        runpy.run_path(main_py, run_name="__main__")
    assert installing.value.code == 0
    assert len(launches) == 1


def test_bot_process_reports_a_discord_library_it_cannot_import(monkeypatch, capsys):
    from modules.discord_bot.startBot import startDiscordBot

    monkeypatch.delitem(sys.modules, "modules.discord_bot.discordBot", raising=False)
    monkeypatch.setitem(sys.modules, "discord", None)  # importing it raises ModuleNotFoundError
    startDiscordBot()
    assert "Discord bot could not start" in capsys.readouterr().out


@pytest.mark.parametrize("shared", [True, False])
def test_the_certificate_link_leaves_homebrews_file_alone(tmp_path, monkeypatch, shared):
    """Homebrew's cert.pem is used by its other programs; the installer pointed it into the macro's folder."""
    import ssl
    from types import SimpleNamespace

    import certifi

    python = tmp_path / "opt" / "python@3.12"
    folder = tmp_path / "etc" / "openssl@3" if shared else python / "etc" / "openssl"
    folder.mkdir(parents=True)
    original = tmp_path / "original.pem"
    original.write_text("original")
    link = folder / "cert.pem"
    link.symlink_to(original)
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: SimpleNamespace(openssl_cafile=str(link)))
    monkeypatch.setattr(sys, "base_prefix", str(python))
    monkeypatch.setattr(subprocess, "check_call", lambda _command: None)
    monkeypatch.chdir(tmp_path)

    script = _between(INSTALLER.read_text(encoding="utf-8"), "import os\nimport os.path\nimport ssl", "\nEOF")
    monkeypatch.setattr("os.chmod", lambda *_args: None)
    exec(script, {"__name__": "__main__"})

    assert link.resolve() == (original if shared else Path(certifi.where())).resolve()
    assert original.read_text() == "original"


def test_macos_installer_pins_and_hashes_third_party_downloads():
    script = INSTALLER.read_text(encoding="utf-8")
    assert "latest/download" not in script
    assert "releases/latest" not in script
    for digest in (
        "8373e58da4ea146b3eb1c1f9834f19a319440b6b679b06050b1f9ee3237aa8e4",
        "30961fe060da9dc5afdc4e789a57fe9bcc0d20244474e9f095d7bfc89d2e1869",
        "bf54a14eef23467991e8c7a88c7307762e484c024a94ec1ee292ac1db3d41fc9",
        "f64432dc7b116f78f70853900cc2bb2fd8bc2d9b38acd704b23dcdce2cacfa97",
        "9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3",
        "1ef8e2dab7fe4932a3a72b053b38ea4f1ee63a2941780ecfaf8401218bc38748",
        "a4dbe2adc1fb1731b2de65b44354f8a813892f608952fbbbee9ff2881cbe7e9d",
        "154395f8f7da7c3af799f73c07386e16e162152cbb1d8a1e9035db706c03687c",
    ):
        assert digest in script
    assert "releases/download/$cf_ver/cloudflared-darwin-$cf_arch.tgz" in script
    assert "verify_sha256" in script
    assert "shasum -a 256" in script


@bash_only
@pytest.mark.parametrize(
    "chip,os_ver,expected",
    [
        ("arm64", "14.0", ("2026.12.2", "arm64", "9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3")),
        ("i386", "14.0", ("2026.12.2", "amd64", "f64432dc7b116f78f70853900cc2bb2fd8bc2d9b38acd704b23dcdce2cacfa97")),
        ("arm64", "12.6", ("2025.2.1", "arm64", "a4dbe2adc1fb1731b2de65b44354f8a813892f608952fbbbee9ff2881cbe7e9d")),
        ("i386", "12.6", ("2025.2.1", "amd64", "1ef8e2dab7fe4932a3a72b053b38ea4f1ee63a2941780ecfaf8401218bc38748")),
        ("i386", "10.14.6", ("2023.8.2", "amd64", "154395f8f7da7c3af799f73c07386e16e162152cbb1d8a1e9035db706c03687c")),
    ],
)
def test_macos_cloudflared_pin_matches_os_and_arch(chip, os_ver, expected):
    """Selecting the wrong digest for an arch would make a valid download fail SHA checks."""
    script = INSTALLER.read_text(encoding="utf-8")
    helpers = _between(script, "version_at_least() {", "\n#check mac compatibility")
    selection = _between(
        script,
        "cf_arch=amd64\n",
        "\ncf_installed=\"\"",
    )
    result = _bash(
        helpers
        + f'\nchip="{chip}"\nos_ver="{os_ver}"\n'
        + selection
        + '\nprintf "%s %s %s\\n" "$cf_ver" "$cf_arch" "$cf_sha"',
        cwd=ROOT,
    )
    assert tuple(result.stdout.strip().split()) == expected


@bash_only
def test_macos_sha256_check_deletes_a_mismatched_download(tmp_path):
    payload = tmp_path / "payload.bin"
    payload.write_bytes(b"altered")
    helper = _between(INSTALLER.read_text(encoding="utf-8"), "verify_sha256() {", "\n# BSD sort")
    rejected = _bash(
        helper + '\nverify_sha256 "' + str(payload) + '" "0000000000000000000000000000000000000000000000000000000000000000"',
        cwd=tmp_path,
        check=False,
    )
    assert rejected.returncode != 0
    assert not payload.exists()
    payload.write_bytes(b"altered")
    digest = subprocess.check_output(["shasum", "-a", "256", str(payload)], text=True).split()[0]
    accepted = _bash(helper + '\nverify_sha256 "' + str(payload) + '" "' + digest + '"', cwd=tmp_path)
    assert accepted.returncode == 0
    assert payload.exists()


@bash_only
@pytest.mark.parametrize("download", ["exit 22", 'printf altered > "${@: -1}"'], ids=["blocked", "altered"])
def test_a_missing_streaming_tool_does_not_fail_the_installation(tmp_path, download):
    script = INSTALLER.read_text(encoding="utf-8")
    environment, temporary, tools = tmp_path / "env", tmp_path / "temporary", tmp_path / "tools"
    for folder in (environment / "bin", temporary, tools):
        folder.mkdir(parents=True)
    (tools / "curl").write_text("#!/bin/bash\n" + download + "\n")
    (tools / "mktemp").write_text(f'#!/bin/bash\nmkdir "{temporary}/download" && echo "{temporary}/download"\n')
    for tool in tools.iterdir():
        tool.chmod(0o755)

    result = _bash(
        f'PATH="{tools}:$PATH"\nVENV_PATH="{environment}"\ncf_ver=1 cf_arch=arm64 cf_sha=expected\n'
        + _between(script, "verify_sha256() {", "\n# BSD sort")
        + "\n" + script[script.index('cf_installed=""\n'):],
        cwd=tmp_path, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Could not install the remote access tool (cloudflared)" in result.stdout
    assert "Installation complete!" in result.stdout
    assert ("did not match the expected SHA-256" in result.stdout) == ("altered" in download)
    assert not list(temporary.iterdir()) and not list((environment / "bin").iterdir())
