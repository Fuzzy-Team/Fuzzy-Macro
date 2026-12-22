#!/bin/bash

VENV_NAME="fuzzy-macro-env"
VENV_PATH="$HOME/$VENV_NAME"

# Stop any Fuzzy Macro that is already running, from any copy of the macro, including
# Python child processes left behind by a macro that died. On macOS the venv's python
# re-launches as the framework Python, so the process shows up as ".../Python main.py"
# rather than under the venv path. A Fuzzy process is a Python main.py or
# multiprocessing child running in the src folder next to a run_macro.command, which leaves
# other Python apps alone.
stop_fuzzy_macro() {
    fuzzy_pids=""
    candidate_pids=$(pgrep -f '(^|/)[Pp]ython[0-9.]* (main\.py([[:space:]]|$)|-c from multiprocessing\.)' 2>/dev/null | paste -sd, -)
    if [ -n "$candidate_pids" ]; then
        current_pid=""
        while IFS= read -r line; do
            case "$line" in
                p*)
                    current_pid="${line#p}"
                    case "$current_pid" in ''|0|*[!0-9]*) current_pid="" ;; esac
                    ;;
                n*)
                    cwd="${line#n}"
                    if [ -n "$current_pid" ] && [ "${cwd##*/}" = src ] && [ -f "$cwd/../run_macro.command" ]; then
                        case ",$candidate_pids," in
                            *",$current_pid,"*) fuzzy_pids="${fuzzy_pids:+$fuzzy_pids }$current_pid" ;;
                        esac
                    fi
                    current_pid=""
                    ;;
            esac
        done <<EOF
$(lsof -a -p "$candidate_pids" -d cwd -Fpn 2>/dev/null)
EOF
    fi
    if [ -z "$fuzzy_pids" ]; then
        return
    fi

    printf "Stopping existing Fuzzy Macro process(es): %s\n" "$fuzzy_pids"
    kill $fuzzy_pids 2>/dev/null || true

    # The app stops the macro and releases held keys before it exits, so give it time.
    attempt=0
    while [ "$attempt" -lt 100 ]; do
        still_running=""
        for pid in $fuzzy_pids; do
            if kill -0 "$pid" 2>/dev/null; then
                still_running=1
                break
            fi
        done
        [ -z "$still_running" ] && break
        sleep 0.1
        attempt=$((attempt + 1))
    done

    # Fall back to SIGKILL only if a stale process did not exit cleanly.
    for pid in $fuzzy_pids; do
        if kill -0 "$pid" 2>/dev/null; then
            kill -9 "$pid" 2>/dev/null || true
        fi
    done
}

stop_fuzzy_macro

# force Python to use certifi for SSL (fixes Discord/aiohttp on macOS)
for cert_path in "$VENV_PATH"/lib/python3.*/site-packages/certifi/cacert.pem; do
    if [ -f "$cert_path" ]; then
        export SSL_CERT_FILE="$cert_path"
        break
    fi
done

# get system information
chip=$(arch)
os_ver=$(sw_vers -productVersion)

version_at_least() {
    # sw_vers reports ".0" releases without the patch number (10.15), which sort -V
    # ranks below 10.15.0, so pad both versions to major.minor.patch first.
    local have="$1" need="$2"
    case "$have" in *.*.*) ;; *) have="$have.0" ;; esac
    case "$need" in *.*.*) ;; *) need="$need.0" ;; esac
    [ "$(printf '%s\n' "$have" "$need" | sort -V | head -n1)" = "$need" ]
}

if [ "$chip" = "i386" ]; then
	if version_at_least "$os_ver" "10.15.0"; then
		printf "Correct python ver: 3.8\n"
	else
		printf "Correct python ver: 3.7\n"
	fi
fi

cd "$(dirname "$0")" || exit 1

runPython() {
    echo "Loading macro with $1..."
    $1 main.py
}

# The app opens a browser window that stays open after the app exits. Close only the one this
# launch started: it is still in this script's process group, so a browser of your own is left alone.
close_macro_window() {
    my_group=$(ps -o pgid= -p $$ | tr -d ' ')
    ps -axo pid=,pgid=,command= | while read -r pid group command; do
        case "$command" in
            *"--app=http://localhost"*)
                if [ "$group" = "$my_group" ]; then
                    kill "$pid" 2>/dev/null || true
                fi
                ;;
        esac
    done
}
trap close_macro_window EXIT
trap 'exit 1' INT TERM HUP

run_with_venv() (
    if [ ! -f "$VENV_PATH/pyvenv.cfg" ] || [ ! -x "$VENV_PATH/bin/python" ] || [ ! -s "$VENV_PATH/bin/activate" ] || [ ! -r "$VENV_PATH/bin/activate" ]; then
        echo "Virtual environment at $VENV_PATH is incomplete." >&2
        return 78
    fi
    source "$VENV_PATH/bin/activate"
    printf "activating virtual environment\n"
    "$VENV_PATH/bin/python" --version
    FUZZY_DEFER_INSTALL=1 "$VENV_PATH/bin/python" main.py
    rc=$?
    if [ "$rc" -eq 78 ]; then
        echo "Virtual environment at $VENV_PATH is missing required dependencies." >&2
    fi
    return "$rc"
)

offer_installer() {
    echo "No Python with the macro's libraries was found." >&2
    if [ -t 0 ]; then
        printf "Run install_dependencies.command now? [y/N] "
        read -r answer
        case "$answer" in
            [yY]|[yY][eE][sS])
                /bin/bash ../install_dependencies.command
                exit $?
                ;;
        esac
    fi
    echo "Run install_dependencies.command to set up the macro." >&2
    exit 1
}

cd src || exit 1
if [ -d "$VENV_PATH" ]; then
    run_with_venv
    rc=$?
    if [ "$rc" -ne 78 ]; then
        exit "$rc"
    fi
fi
# Use the first version that has all startup dependencies. If main.py still exits 78
# (missing startup dependencies), try the next version; any normal exit or crash stops here.
for py in python3.7 python3.8 python3.9; do
    command -v "$py" >/dev/null 2>&1 || continue
    if "$py" -c 'import AppKit, ColorSync, CoreFoundation, PIL, Quartz, bottle, cv2, discord_webhook, eel, fuzzywuzzy, gevent, geventwebsocket, mss, numpy, pyautogui, pynput, requests' >/dev/null 2>&1; then
        FUZZY_DEFER_INSTALL=1 runPython "$py"
        rc=$?
        if [ "$rc" -ne 78 ]; then
            exit "$rc"
        fi
    fi
done
offer_installer
