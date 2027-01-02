import subprocess
import sys
from modules.controls.sleep import pause_hang_watchdog

if sys.platform == "win32":
    import ctypes
    MB_OK, MB_OKCANCEL, MB_SETFOREGROUND, MB_TOPMOST = 0x0, 0x1, 0x10000, 0x40000
    IDOK, IDCANCEL = 1, 2
    MB_YESNO, MB_DEFBUTTON2, IDYES = 0x4, 0x100, 6

    def _windowsBox(title, text, style):
        pause_hang_watchdog()
        return ctypes.windll.user32.MessageBoxW(None, str(text), str(title), style | MB_SETFOREGROUND | MB_TOPMOST)

def _escapeAppleScript(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"')

def msgBox(title, text):
    if sys.platform == "win32":
        _windowsBox(title, text, MB_OK)
        return
    # StandardAdditions can display the dialog from osascript without targeting
    # System Events, so it needs no Automation permission.
    script = f'''display dialog "{_escapeAppleScript(text)}" with title "{_escapeAppleScript(title)}" buttons {{"OK"}} default button "OK"'''
    pause_hang_watchdog()
    subprocess.run(["osascript", "-e", script])

def msgBoxYesNo(title, text):
    """Windows only. True when Yes is pressed. No is the default, so a stray Enter doesn't agree."""
    return _windowsBox(title, text, MB_YESNO | MB_DEFBUTTON2) == IDYES

def msgBoxOkCancel(title, text):
    #OK/Cancel box; returns True when OK is pressed, False on Cancel, or None if the dialog could not be shown
    if sys.platform == "win32":
        return {IDOK: True, IDCANCEL: False}.get(_windowsBox(title, text, MB_OKCANCEL))
    
    #appleScript
    script = f'''
    try
        set response to display dialog "{_escapeAppleScript(text)}" with title "{_escapeAppleScript(title)}" buttons {{"Cancel", "OK"}} default button "OK" cancel button "Cancel"
        return button returned of response
    on error number -128
        return "Cancel"
    end try
    '''
    
    pause_hang_watchdog()
    try:
        result = subprocess.run(['osascript', '-e', script], 
                              capture_output=True, text=True, check=True)
        user_choice = result.stdout.strip()
        
        return user_choice == "OK"
        
    except (subprocess.CalledProcessError, OSError):
        return None
