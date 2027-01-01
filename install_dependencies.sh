#!/usr/bin/env bash
# Sets up Fuzzy Macro on Linux. --libraries-only updates the Python libraries and changes nothing on the system.

VENV_PATH="$HOME/fuzzy-macro-env"
UDEV_RULES="/etc/udev/rules.d/70-fuzzy-macro.rules"
MODULE_FILE="/etc/modules-load.d/fuzzy-macro.conf"
LIBRARIES_ONLY=""
[ "${1:-}" = "--libraries-only" ] && LIBRARIES_ONLY=1

cd "$(dirname "$0")" || exit 1

info() { printf "\033[1;35m%s\033[0m\n" "$1"; }
good() { printf "\033[1;32m%s\033[0m\n" "$1"; }
warn() { printf "\033[1;33m%s\033[0m\n" "$1"; }
fail() {
    printf "\033[1;31m%s\033[0m\n" "$1" >&2
    exit 1
}

case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64) arch=arm64 ;;
    *) fail "Fuzzy Macro needs a 64-bit Intel, AMD or ARM processor." ;;
esac

as_root() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    else
        sudo "$@"
    fi
}

# ---- system packages: screen sharing on Wayland, message boxes and alarm sounds ----
install_system_packages() {
    info "Installing system packages. Your password may be needed."
    if command -v rpm-ostree >/dev/null 2>&1 && [ -e /run/ostree-booted ]; then
        # Installing here needs a restart, and these systems ship what is needed.
        warn "This system installs packages with rpm-ostree, so none were added."
    elif command -v dnf >/dev/null 2>&1; then
        as_root dnf install -y curl flatpak python3-gobject gstreamer1-plugins-base pipewire-gstreamer zenity pulseaudio-utils sound-theme-freedesktop
    elif command -v apt-get >/dev/null 2>&1; then
        as_root apt-get update
        as_root apt-get install -y curl flatpak python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-pipewire zenity pulseaudio-utils sound-theme-freedesktop
    elif command -v pacman >/dev/null 2>&1; then
        as_root pacman -S --needed --noconfirm curl flatpak python-gobject gst-plugins-base gst-plugin-pipewire zenity libpulse sound-theme-freedesktop
    elif command -v zypper >/dev/null 2>&1; then
        as_root zypper --non-interactive install curl flatpak python3-gobject typelib-1_0-Gst-1_0 gstreamer-plugins-base gstreamer-plugin-pipewire zenity pulseaudio-utils sound-theme-freedesktop
    else
        warn "Unknown package manager. Install GStreamer with its PipeWire plugin, PyGObject and zenity yourself."
    fi || warn "Some system packages could not be installed. Screen sharing on Wayland may not work."
}

# ---- keyboard and mouse access ----
# uaccess gives the devices to whoever is signed in at this computer, right away and without a group.
# It also lets every other program that person runs read the keyboard, so the installer says so.
UDEV_TEXT='# Fuzzy Macro: lets the signed-in user press keys, move the mouse and use hotkeys
KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"
KERNEL=="event*", SUBSYSTEM=="input", ENV{ID_INPUT_KEYBOARD}=="1", TAG+="uaccess"'

# The same test as input_problems in linux_input.py: one real keyboard can be read, or there is none.
keyboard_readable() {
    local folder name keys found=0
    for folder in /sys/class/input/event*; do
        name=$(cat "$folder/device/name" 2>/dev/null)
        case "$name" in "Fuzzy Macro"*) continue ;; esac # the macro's own
        keys=$(cat "$folder/device/capabilities/key" 2>/dev/null)
        keys=${keys##* } # the lowest keys are in the last word, and a keyboard has every key from Esc to S
        [ -n "$keys" ] && [ $((16#$keys & 0xFFFFFFFE)) -eq $((0xFFFFFFFE)) ] || continue
        [ -r "/dev/input/${folder##*/}" ] && return 0
        found=1
    done
    [ "$found" = 0 ]
}

allow_input() {
    if [ "$(cat "$UDEV_RULES" 2>/dev/null)" != "$UDEV_TEXT" ]; then
        info "Allowing keyboard and mouse control. Your password may be needed."
        echo "This lets programs you run press keys and read your keyboard, which hotkeys need."
        echo "To undo it later, delete $UDEV_RULES and $MODULE_FILE."
        printf "%s\n" "$UDEV_TEXT" | as_root tee "$UDEV_RULES" >/dev/null || fail "Could not write $UDEV_RULES."
        echo uinput | as_root tee "$MODULE_FILE" >/dev/null || fail "Could not write $MODULE_FILE."
    fi
    as_root modprobe uinput
    as_root udevadm control --reload-rules
    as_root udevadm trigger --subsystem-match=input --subsystem-match=misc
    as_root udevadm settle
    if [ -w /dev/uinput ] && keyboard_readable; then
        good "Keyboard and mouse control is allowed"
    else
        warn "Log out and back in, or restart, to finish allowing keyboard and mouse control."
    fi
}

check_roblox() {
    for app in org.vinegarhq.Sober io.github.luohoa97.Cordial io.github.CoderDayton.nightcap; do
        if flatpak info "$app" >/dev/null 2>&1; then
            return
        fi
    done
    if command -v cordial >/dev/null 2>&1 || command -v mocktail >/dev/null 2>&1; then # mocktail is Nightcap
        return
    fi
    if [ "$arch" = arm64 ]; then
        warn "Cordial, which runs Roblox on ARM computers, is not installed. Install it from https://github.com/luohoa97/cordial"
    else
        warn "Sober, the app that runs Roblox on Linux, is not installed. Install it from https://sober.vinegarhq.org"
    fi
}

# ---- Python: the libraries need 3.9 to 3.12, and newer systems come with a later one ----
python_works() {
    "$1" -c 'import sys, venv, ensurepip; sys.exit(not (3, 9) <= sys.version_info[:2] <= (3, 12))' >/dev/null 2>&1
}

create_virtual_env() {
    if python_works "$VENV_PATH/bin/python" && [ -f "$VENV_PATH/pyvenv.cfg" ]; then
        good "Virtual environment already exists at $VENV_PATH"
        return
    fi
    if [ -x "$VENV_PATH/bin/python" ] && "$VENV_PATH/bin/python" --version >/dev/null 2>&1; then
        fail "The virtual environment at $VENV_PATH is not Python 3.9 to 3.12. Rename or delete that folder and run this again."
    fi
    local version python=""
    for version in 3.12 3.11 3.10 3.9; do
        if command -v "python$version" >/dev/null 2>&1 && python_works "python$version"; then
            python="python$version"
            break
        fi
    done
    info "Creating virtual environment at $VENV_PATH"
    if [ -n "$python" ]; then
        "$python" -m venv "$VENV_PATH" || fail "Could not create the virtual environment."
        return
    fi
    info "Python 3.9 to 3.12 was not found. Downloading Python 3.12 for the macro only..."
    local uv
    uv=$(command -v uv)
    if [ -z "$uv" ]; then
        uv_folder=$(mktemp -d) || exit 1
        trap 'rm -rf "$uv_folder"' EXIT
        curl -fL --retry 3 "https://github.com/astral-sh/uv/releases/latest/download/uv-$(uname -m)-unknown-linux-gnu.tar.gz" |
            tar -xz -C "$uv_folder" --strip-components=1 || fail "Could not download Python. Check your internet connection and run this again."
        uv="$uv_folder/uv"
    fi
    "$uv" venv --allow-existing --seed --managed-python --python 3.12 "$VENV_PATH" || fail "Could not create the virtual environment."
}

venv_pip() {
    "$VENV_PATH/bin/python" -m pip "$@"
}

pip_failed() {
    fail "Installing the libraries failed. Fix the error above, then run this installer again."
}

install_libraries() {
    info "Installing libraries"
    venv_pip install --upgrade pip "setuptools<82" wheel || pip_failed
    venv_pip install --prefer-binary --default-timeout=100 "numpy<2" "opencv-python-headless<4.11" onnxruntime mss==9.0.1 pillow discord-webhook discord.py aiohttp==3.10.5 pypresence fuzzywuzzy python-Levenshtein "pyscreeze<0.1.29" pytweening pymsgbox python-xlib gevent eel requests psutil certifi || pip_failed
    # pyautogui also lists python3-xlib, which overwrites python-xlib's files, and mouseinfo, which quits the
    # program when tkinter is missing. The macro needs neither.
    venv_pip install --no-deps pyautogui || pip_failed
    "$VENV_PATH/bin/python" -c "import cv2, onnxruntime" || pip_failed
    # Download the text models while online, so the macro can read text without internet later
    (cd src && "$VENV_PATH/bin/python" -c "from modules.misc import modelManager as m; raise SystemExit(1 if m.ensure_missing_models(m.TEXT_MODELS)['failures'] else 0)") ||
        warn "Could not download the text models. The macro will try again the first time it reads text."
}

# Keep the tunnel binary inside the macro environment.
install_cloudflared() {
    local download="$VENV_PATH/bin/cloudflared.download"
    curl -fL --retry 3 "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$arch" -o "$download" &&
        chmod +x "$download" && "$download" --version && mv "$download" "$VENV_PATH/bin/cloudflared" ||
        fail "Installing cloudflared failed. Run this installer again."
}

# Bash reads a script as it goes, and an update can replace this file, so everything runs from here.
main() {
    if [ -z "$LIBRARIES_ONLY" ]; then
        install_system_packages
        allow_input
        check_roblox
    fi
    create_virtual_env
    install_libraries
    install_cloudflared
    chmod +x run_macro.sh
    printf "\n\n"
    good "Installation complete! Start the macro with ./run_macro.sh"
    exit 0
}

main "$@"
