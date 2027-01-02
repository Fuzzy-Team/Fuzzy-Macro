import sys
import threading
import time
from collections import defaultdict
import modules.controls.mouse as mouse
from modules.controls.keyboard import keyboard as keyboardModule
from modules.logging import terminal
import modules.misc.settingsManager as settingsManager
from modules.misc import messageBox

if sys.platform.startswith("linux"):
    # Wayland hides key presses from pynput
    from modules.controls import linux_input as keyboard
else:
    from pynput import keyboard

DEBOUNCE_SECONDS = 0.3
STUCK_KEY_RESET_SECONDS = 5.0
# A held key repeats at least this often, so a longer silence means its release was missed
KEY_REPEAT_SECONDS = 3.0
SETTINGS_CACHE_SECONDS = 1.0
# Longer than the widest gap between two key-downs of a held key (the delay before the OS starts
# repeating it), so a held key never expires, and short enough that a lost key-up cannot leave a
# key held for the rest of the session.
HELD_KEY_EXPIRY_SECONDS = 5.0

# (setting, default keybind, gui function, display name) for tools startable from a hotkey
TOOL_KEYBINDS = (
    ("hotbar_buff_start_keybind", "F4", "startHotbarBuffTool", "Hotbar Buff"),
    ("autoclicker_keybind", "", "startAutoClickerTool", "Auto Clicker"),
    ("auto_gifted_basic_bee_start_keybind", "", "startAutoGiftedBasicBeeTool", "Auto Gifted Basic Bee"),
)

MODIFIER_KEYS = ["Ctrl", "Alt", "Shift", "Cmd"]
IGNORED_KEYS = {"Fn"}
KEY_ALIASES = {
    "ctrl_l": "Ctrl", "ctrl_r": "Ctrl", "control": "Ctrl", "ctrl": "Ctrl",
    "alt_l": "Alt", "alt_r": "Alt", "alt_gr": "Alt", "altgraph": "Alt", "option": "Alt", "alt": "Alt",
    "shift_l": "Shift", "shift_r": "Shift", "shift": "Shift",
    "cmd_l": "Cmd", "cmd_r": "Cmd", "cmd": "Cmd", "meta": "Cmd", "command": "Cmd",
    "space": "Space", "spacebar": "Space",
    "enter": "Enter", "return": "Enter",
    "tab": "Tab",
    "backspace": "Backspace",
    "delete": "Delete", "del": "Delete",
    "esc": "Escape", "escape": "Escape",
    "caps_lock": "CapsLock", "capslock": "CapsLock",
    "left": "ArrowLeft", "arrowleft": "ArrowLeft",
    "right": "ArrowRight", "arrowright": "ArrowRight",
    "up": "ArrowUp", "arrowup": "ArrowUp",
    "down": "ArrowDown", "arrowdown": "ArrowDown",
    "home": "Home",
    "end": "End",
    "page_up": "PageUp", "pageup": "PageUp",
    "page_down": "PageDown", "pagedown": "PageDown",
    "insert": "Insert",
    "pause": "Pause",
    "print_screen": "PrintScreen", "printscreen": "PrintScreen",
    "scroll_lock": "ScrollLock", "scrolllock": "ScrollLock",
    "num_lock": "NumLock", "numlock": "NumLock",
    "menu": "ContextMenu", "contextmenu": "ContextMenu",
    "fn": "Fn",
    # characters macOS produces when Option is held
    "¡": "1", "™": "2", "£": "3", "¢": "4", "∞": "5",
    "§": "6", "¶": "7", "•": "8", "ª": "9", "º": "0",
    "å": "A", "∫": "B", "ç": "C", "∂": "D", "ƒ": "F",
    "©": "G", "˙": "H", "∆": "J", "˚": "K", "¬": "L",
    "µ": "M", "ø": "O", "π": "P", "œ": "Q", "®": "R",
    "ß": "S", "†": "T", "√": "V", "∑": "W", "≈": "X",
    "¥": "Y", "Ω": "Z", "ω": "Z",
}


def normalize_key_name(key_name):
    """Convert a key to the canonical name the UI saves in keybind settings."""
    key_name = str(key_name or "").strip()
    if not key_name:
        return ""
    if key_name.startswith("Key."):
        key_name = key_name[4:]
    if key_name.startswith("'") and key_name.endswith("'") and len(key_name) >= 2:
        key_name = key_name[1:-1]

    alias = KEY_ALIASES.get(key_name.lower())
    if alias:
        return alias
    if key_name.lower().startswith("f") and key_name[1:].isdigit():
        return key_name.upper()
    if len(key_name) == 1:
        return key_name.upper()
    return key_name


# Key codes of the numpad digits, which otherwise read the same as the number row
if sys.platform == "win32":
    NUMPAD_DIGITS = {0x60 + digit: f"Numpad{digit}" for digit in range(10)}
elif sys.platform == "darwin":
    NUMPAD_DIGITS = {82 + digit: f"Numpad{digit}" for digit in range(8)}
    NUMPAD_DIGITS.update({91: "Numpad8", 92: "Numpad9"})
else:
    NUMPAD_DIGITS = {}


def listener_key_name(key):
    """The canonical name of a key from the listener."""
    char = getattr(key, "char", None)
    vk = getattr(key, "vk", None)
    if vk in NUMPAD_DIGITS:
        return NUMPAD_DIGITS[vk]
    if sys.platform == "win32" and vk is not None and 0x41 <= vk <= 0x5A:
        # On Windows the character depends on the modifiers and the layout: \x07 for Ctrl+G, none for
        # Ctrl+Alt+G. The key code of a letter is always the letter.
        return chr(vk)
    return normalize_key_name(char or str(key))


def parse_keybind(keybind, _cache={}):
    text = str(keybind or "")
    cached = _cache.get(text)
    if cached is not None:
        return cached
    keys = []
    for raw_key in text.split("+"):
        key_name = normalize_key_name(raw_key)
        if key_name and key_name not in IGNORED_KEYS and key_name not in keys:
            keys.append(key_name)
    ordered = [key for key in MODIFIER_KEYS if key in keys]
    ordered.extend(sorted(key for key in keys if key not in MODIFIER_KEYS))
    result = tuple(ordered)
    if len(_cache) >= 64:
        _cache.clear()
    _cache[text] = result
    return result


def release_inputs():
    for release in (keyboardModule.releaseMovement, mouse.mouseUp):
        try:
            release()
        except Exception as e:
            terminal.warn(f"Could not release inputs ({release.__name__}): {e}")


def watch_for_hotkeys(run):
    """Return a function that starts the hotkey listener. Call it on the main thread."""
    material_key_seen = 0  # when the held material keybind was last seen, 0 once it is released
    pressed_keys = set()
    # Keys whose key-down was seen and whose key-up was not. Kept apart from pressed_keys, which the
    # stuck-key reset clears while a key can still be down.
    held_keys = set()
    key_lock = threading.Lock()
    last_trigger_time = defaultdict(float)
    last_key_down = defaultdict(float)
    last_stuck_key_reset = 0
    settings_cache = {}
    last_settings_load = 0

    def get_settings():
        nonlocal settings_cache, last_settings_load
        if time.time() - last_settings_load > SETTINGS_CACHE_SECONDS:
            settings_cache = settingsManager.loadAllSettings()
            last_settings_load = time.time()
        return settings_cache

    def keys_match_keybind(keybind, _modifier_keys=frozenset(MODIFIER_KEYS)):
        expected_keys = parse_keybind(keybind)
        # The listener also sees the keys the macro is holding, so only the modifiers have
        # to match exactly. Otherwise pause did nothing while the macro was walking.
        return (
            bool(expected_keys)
            and all(key in pressed_keys for key in expected_keys)
            and all(key in expected_keys for key in pressed_keys if key in _modifier_keys)
        )

    def is_stop_keybind_held():
        settings = get_settings()
        expected_keys = parse_keybind(settings.get("stop_keybind", "F3")) if settings else ()
        return bool(expected_keys) and all(key in pressed_keys for key in expected_keys)

    def debounced(action):
        """True if `action` fired too recently; otherwise records this trigger."""
        now = time.time()
        if now - last_trigger_time[action] < DEBOUNCE_SECONDS:
            return True
        last_trigger_time[action] = now
        return False

    def gui_call(name, *args):
        # the GUI may not be ready yet; hotkeys must keep working without it
        try:
            import gui
            return getattr(gui, name)(*args)
        except Exception:
            return None

    def show_message(title, text):
        # a modal box would block the pynput callback and hold key_lock
        threading.Thread(target=messageBox.msgBox, kwargs={"title": title, "text": text}, daemon=True).start()

    def set_run_state(value, gui_state):
        run.value = value
        gui_call("setRunState", gui_state)
        gui_call("toggleStartStop")

    def on_press(key):
        nonlocal last_stuck_key_reset, material_key_seen
        with key_lock:
            try:
                now = time.time()
                key_name = listener_key_name(key)
                if now - last_stuck_key_reset > STUCK_KEY_RESET_SECONDS:
                    pressed_keys.clear()
                    last_stuck_key_reset = now

                # A key-up can be lost (the window loses focus while the key is down), so a key that
                # has sent no key-down for a while counts as released again.
                for held in tuple(held_keys):
                    if now - last_key_down[held] > HELD_KEY_EXPIRY_SECONDS:
                        held_keys.discard(held)

                settings = get_settings()
                # The OS repeats a key-down for as long as the key stays down and the listener reports
                # every repeat here, so a pause keybind that was already held is not a new press.
                pause_keys = parse_keybind(settings.get("pause_keybind", "F2"))
                pause_was_held = bool(pause_keys) and all(k in held_keys for k in pause_keys)
                held_keys.add(key_name)
                last_key_down[key_name] = now
                pressed_keys.add(key_name)
                chat_key = "Enter" if sys.platform == "darwin" and key_name == "\x03" else key_name
                if chat_key in ("/", "Enter", "Escape"):
                    gui_call("hotbarChatKey", chat_key)

                if gui_call("isKeybindRecording"):
                    return

                # stop works any time the stop keybind is held, even alongside other keys
                if is_stop_keybind_held():
                    gui_call("stopAllTools")
                    if run.value != 0:
                        release_inputs()
                        set_run_state(0, 0)
                    run_value = 0
                else:
                    run_value = run.value

                if run_value == 3 and keys_match_keybind(settings.get("start_keybind", "F1")):
                    if gui_call("isAnyToolRunning"):
                        show_message("Tool Running", "Stop the running tool before starting the macro.")
                        return
                    if debounced("start"):
                        return
                    set_run_state(1, 2)  # show running immediately
                    return

                for setting, default, start_tool, title in TOOL_KEYBINDS:
                    if run_value == 3 and keys_match_keybind(settings.get(setting, default)):
                        if debounced(setting):
                            return
                        result = gui_call(start_tool)
                        if result is not None and not result.get("ok") and not gui_call("isAnyToolRunning"):
                            show_message(title, result.get("message", f"Could not start {title}."))
                        return

                if keys_match_keybind(settings.get("alt_material_keybind")):
                    now = time.time()
                    held = now - material_key_seen < KEY_REPEAT_SECONDS
                    material_key_seen = now
                    if not held:
                        from modules.submacros.tadAltSync import TadAltSync
                        threading.Thread(target=TadAltSync(settings).request_materials, daemon=True).start()
                        return

                # an alarm's key silences it and counts down again, whatever the macro is doing
                alarms = settings.get("alarms")
                for alarm in alarms if isinstance(alarms, list) else []:
                    if isinstance(alarm, dict) and keys_match_keybind(alarm.get("keybind")):
                        if not debounced(f"alarm {alarm.get('id')}"):
                            gui_call("resetAlarm", alarm.get("id"))
                        return

                if keys_match_keybind(settings.get("pause_keybind", "F2")):
                    if pause_was_held or debounced("pause") or run_value == 0:
                        return
                    # A concurrent stop must not be overwritten by a stale pause or resume.
                    if run.value != run_value:
                        return
                    if run_value == 2:
                        #pause first so a walk stops counting distance straight away
                        set_run_state(6, 6)
                        release_inputs()
                    elif run_value == 6:
                        run.value = 2
                    elif run_value == 3:
                        gui_call("toggleHotbarBuffPause")
            except Exception as e:
                terminal.warn(f"Error in on_press: {e}")

    def on_release(key):
        nonlocal material_key_seen
        with key_lock:
            key_name = listener_key_name(key)
            pressed_keys.discard(key_name)
            held_keys.discard(key_name)
            if material_key_seen and key_name in parse_keybind(get_settings().get("alt_material_keybind")):
                material_key_seen = 0

    def start_keyboard_listener():
        # pynput must start on the main thread on macOS
        if threading.current_thread() is not threading.main_thread():
            terminal.warn("Keyboard listener should be started on main thread on macOS")
        try:
            listener = keyboard.Listener(on_press=on_press, on_release=on_release)
            listener.start()
            return listener
        except Exception as e:
            terminal.error(f"Failed to start keyboard listener: {e}")

        def retry():
            time.sleep(1)
            try:
                keyboard.Listener(on_press=on_press, on_release=on_release).start()
                terminal.info("Keyboard listener restarted successfully")
            except Exception as e:
                terminal.error(f"Failed to restart keyboard listener: {e}")

        threading.Thread(target=retry, daemon=True).start()

    return start_keyboard_listener
