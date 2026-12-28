#!/bin/bash

# macOS only. Starts Fuzzy Macro when you log in and again after it crashes, so the Discord bot
# is available without anyone at the Mac. Run with --uninstall to remove it.

ROOT="$(dirname "$0")"
ROOT="$(cd "$ROOT" && pwd)"
LABEL="com.fuzzymacro.keepalive"
# A rehearsal of this script points these at a scratch folder; a user leaves them unset.
AGENTS_DIR="${FUZZY_LAUNCHAGENTS_DIR:-$HOME/Library/LaunchAgents}"
PLIST="$AGENTS_DIR/$LABEL.plist"
LOG_DIR="$HOME/Library/Logs/FuzzyMacro"
LOG_FILE="$LOG_DIR/keepalive.log"
DOMAIN="gui/$(id -u)"

fail() {
    echo "$1" >&2
    exit 1
}

write_plist() {
    # launchd's own PATH leaves out the folders where Homebrew keeps the Python versions run_macro.command
    # falls back to when the virtual environment is unusable.
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>$ROOT/run_macro.command</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <dict>
        <key>SuccessfulExit</key>
        <false/>
    </dict>
    <key>ThrottleInterval</key>
    <integer>60</integer>
    <key>StandardOutPath</key>
    <string>$LOG_FILE</string>
    <key>StandardErrorPath</key>
    <string>$LOG_FILE</string>
</dict>
</plist>
EOF
}

install_keepalive() {
    [ -f "$ROOT/run_macro.command" ] || fail "run_macro.command is not next to this script, so this folder is not a complete Fuzzy Macro download."
    for path in "$ROOT" "$AGENTS_DIR" "$LOG_FILE"; do
        case "$path" in
            *[[:cntrl:]\&\<\>]*)
                fail "launchd reads its settings as XML, and this path has a character that cannot be written there:

$path

Move the folder to a path without &, <, > or control characters, then run this script again."
                ;;
        esac
    done

    mkdir -p "$AGENTS_DIR" "$LOG_DIR" || fail "Could not create $AGENTS_DIR or $LOG_DIR."
    write_plist
    plutil -lint "$PLIST" >/dev/null || fail "The generated launch agent $PLIST is not valid."

    # Loading an agent that is already loaded fails, so an earlier copy goes first. That stops
    # a macro the agent started, which then starts again with the new settings.
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null
    launchctl bootstrap "$DOMAIN" "$PLIST" || fail "launchd could not load $PLIST."

    echo "Fuzzy Macro now starts when you log in, and again within a minute after it crashes."
    echo "It is starting now. Its output is saved to $LOG_FILE"
    echo "To remove this, run this script again with --uninstall."
}

uninstall_keepalive() {
    # A job launchd has booted out is never restarted, so stopping the agent also ends the macro it started.
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null
    if [ -e "$PLIST" ]; then
        rm -f "$PLIST" || fail "Could not remove $PLIST."
        echo "Removed the Fuzzy Macro launch agent. Fuzzy Macro no longer starts at login or after a crash."
    else
        echo "The Fuzzy Macro launch agent was not installed."
    fi
    echo "Its log stays at $LOG_FILE"
}

case "${1:-}" in
    "") install_keepalive ;;
    --uninstall) uninstall_keepalive ;;
    *) fail "Usage: $(basename "$0") [--uninstall]" ;;
esac
