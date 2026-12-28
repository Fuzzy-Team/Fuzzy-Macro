#!/usr/bin/env bash

VENV_PATH="$HOME/fuzzy-macro-env"

cd "$(dirname "$0")" || exit 1

# Stop any Fuzzy Macro that is already running, from any copy of the macro, including Python child
# processes left behind by a macro that died. A Fuzzy process is a Python main.py or multiprocessing
# child running in the src folder next to a run_macro.sh, which leaves other Python apps alone.
stop_fuzzy_macro() {
    local pid cwd attempt still_running
    local fuzzy_pids=()
    for pid in $(pgrep -u "$(id -u)" -f '(^|/)python[0-9.]* (main\.py([[:space:]]|$)|-c from multiprocessing\.)' 2>/dev/null); do
        cwd=$(readlink "/proc/$pid/cwd" 2>/dev/null)
        if [ "${cwd##*/}" = src ] && [ -f "$cwd/../run_macro.sh" ]; then
            fuzzy_pids+=("$pid")
        fi
    done
    if [ "${#fuzzy_pids[@]}" -eq 0 ]; then
        return
    fi

    printf "Stopping existing Fuzzy Macro process(es): %s\n" "${fuzzy_pids[*]}"
    kill "${fuzzy_pids[@]}" 2>/dev/null || true

    # The app stops the macro, releases held keys and sends the session report before it exits, so give it time.
    for ((attempt = 0; attempt < 450; attempt++)); do
        still_running=""
        for pid in "${fuzzy_pids[@]}"; do
            kill -0 "$pid" 2>/dev/null && still_running=1
        done
        [ -z "$still_running" ] && return
        sleep 0.1
    done

    # Fall back to SIGKILL only if a stale process did not exit cleanly.
    kill -9 "${fuzzy_pids[@]}" 2>/dev/null || true
}

venv_complete() {
    [ -f "$VENV_PATH/pyvenv.cfg" ] && [ -x "$VENV_PATH/bin/python" ]
}

# The app opens a browser window that stays open after the app exits. Close only the one this
# launch started: it is still in this script's process group, so a browser of your own is left alone.
close_macro_window() {
    local my_group pid group command
    my_group=$(ps -o pgid= -p $$ | tr -d ' ')
    ps -eo pid=,pgid=,args= | while read -r pid group command; do
        case "$command" in
            *"--app=http://localhost"*)
                [ "$group" = "$my_group" ] && kill "$pid" 2>/dev/null
                ;;
        esac
    done
}

offer_installer() {
    local answer
    echo "The macro's libraries are not installed." >&2
    if [ -t 0 ]; then
        read -r -p "Run install_dependencies.sh now? [y/N] " answer
        case "$answer" in
            [yY]|[yY][eE][sS]) exec bash "$PWD/install_dependencies.sh" ;;
        esac
    fi
    echo "Run install_dependencies.sh to set up the macro." >&2
    exit 1
}

# Bash reads a script as it goes, and an update can replace this file, so everything runs from here.
main() {
    stop_fuzzy_macro
    venv_complete || offer_installer

    # force Python to use certifi for SSL (fixes Discord/aiohttp)
    local cert_path
    for cert_path in "$VENV_PATH"/lib/python3.*/site-packages/certifi/cacert.pem; do
        [ -f "$cert_path" ] && export SSL_CERT_FILE="$cert_path"
    done

    trap close_macro_window EXIT
    trap 'exit 1' INT TERM HUP

    "$VENV_PATH/bin/python" --version
    (cd src && FUZZY_DEFER_INSTALL=1 exec "$VENV_PATH/bin/python" main.py)
    local rc=$?
    [ "$rc" -eq 78 ] && offer_installer
    exit "$rc"
}

main "$@"
