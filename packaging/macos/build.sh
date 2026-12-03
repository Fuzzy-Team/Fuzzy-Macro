#!/bin/bash
# Builds Fuzzy Macro.app for one CPU from the files git tracks in this checkout.
#
#   packaging/macos/build.sh arm64     # Apple Silicon, macOS 13+
#   packaging/macos/build.sh x86_64    # Intel, macOS 12+
#
# Needs the Xcode command-line tools. Either CPU builds on an Apple Silicon or Intel Mac.
# The results are dist/Fuzzy-Macro-<version>-macOS-<cpu>.zip and .pkg, an installer that puts the
# app in Applications. The app is signed ad hoc and the installer is unsigned.
set -euo pipefail

ARCH="${1:?usage: build.sh arm64|x86_64}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/packaging/macos"
CACHE="$ROOT/build/cache"
OUT="$ROOT/build/macos-$ARCH"

PYTHON_RELEASE="20261201"
PYTHON_VERSION="3.12.16"
case "$ARCH" in
    # HOSTS: the Macs the installer accepts. Apple Silicon runs the Intel app through Rosetta.
    arm64)  TRIPLE="aarch64-apple-darwin"; MIN_MACOS="13.0"; PLATFORM="macosx_13_0_arm64"; HOSTS="arm64"
            SHA256="0e261d16dc690890b864c7e4895dd353b2b90d53177822ad3c16c5949e1417c2" ;;
    x86_64) TRIPLE="x86_64-apple-darwin";  MIN_MACOS="12.0"; PLATFORM="macosx_12_0_x86_64"; HOSTS="x86_64,arm64"
            SHA256="5f511089f588c511ed3c26bbbc1de5047dcbead229d2a715160f4dd159c0180e" ;;
    *) echo "Unknown CPU $ARCH, use arm64 or x86_64" >&2; exit 1 ;;
esac

# Libraries for Apple Silicon and Intel macOS 12+, as install_dependencies.command installs them.
# Keep the two lists the same.
PACKAGES=(
    "numpy<2" pyautogui pillow discord-webhook pypresence fuzzywuzzy python-Levenshtein
    "pyscreeze<0.1.29" gevent eel requests pynput psutil certifi
    discord.py aiohttp==3.10.5 mss==9.0.1
    "opencv-python-headless<4.11" ocrmac pyobjc-framework-CoreML "pyobjc-framework-ColorSync<12.0"
    pyobjc-framework-ApplicationServices
    # The app's own window (window.py), not part of install_dependencies.command
    pyobjc-framework-WebKit
)

# Download a standalone Python, checked against its published SHA-256.
python_dir() {
    local triple="$1" sha="$2"
    local archive="$CACHE/cpython-$PYTHON_VERSION+$PYTHON_RELEASE-$triple-install_only.tar.gz"
    mkdir -p "$CACHE"
    if [ ! -f "$archive" ]; then
        curl -fL --retry 3 -o "$archive.download" \
            "https://github.com/astral-sh/python-build-standalone/releases/download/$PYTHON_RELEASE/cpython-$PYTHON_VERSION%2B$PYTHON_RELEASE-$triple-install_only.tar.gz"
        mv "$archive.download" "$archive"
    fi
    echo "$sha  $archive" | shasum -a 256 -c - >/dev/null
    echo "$archive"
}

# pip and compileall run on this Mac's own CPU, so the Intel app can be built on Apple Silicon.
case "$(uname -m)" in
    arm64)  HOST_ARCHIVE="$(python_dir aarch64-apple-darwin 0e261d16dc690890b864c7e4895dd353b2b90d53177822ad3c16c5949e1417c2)" ;;
    x86_64) HOST_ARCHIVE="$(python_dir x86_64-apple-darwin 5f511089f588c511ed3c26bbbc1de5047dcbead229d2a715160f4dd159c0180e)" ;;
esac
HOST="$CACHE/host-$(uname -m)"
if [ ! -x "$HOST/python/bin/python3" ]; then
    mkdir -p "$HOST"
    tar -xzf "$HOST_ARCHIVE" -C "$HOST"
fi
HOST_PY="$HOST/python/bin/python3"

APP="$OUT/Fuzzy Macro.app"
RES="$APP/Contents/Resources"
# Only the build output, so a Finder window open on the folder does not break the build
rm -rf "$APP" "$OUT/wheels"
mkdir -p "$APP/Contents/MacOS" "$RES"
tar -xzf "$(python_dir "$TRIPLE" "$SHA256")" -C "$RES"
SITE="$RES/python/lib/python3.12/site-packages"

echo "Installing libraries for $ARCH"
# Some libraries only publish source, so build wheels for everything on this Mac first. pip then
# takes the CPU-specific wheels for the app's CPU from PyPI and the pure-Python ones from here.
WHEELS="$OUT/wheels"
"$HOST_PY" -m pip wheel --quiet --wheel-dir "$WHEELS" "${PACKAGES[@]}"
"$HOST_PY" -m pip install --quiet --no-compile --upgrade --target "$SITE" \
    --platform "$PLATFORM" --implementation cp --python-version 3.12 --only-binary=:all: \
    --find-links "$WHEELS" "${PACKAGES[@]}"
rm -rf "$WHEELS" "$SITE/bin"
# ocrmac imports matplotlib whenever it is installed, which slows startup.
rm -rf "$SITE"/matplotlib* "$SITE"/html2image* "$SITE"/httpx* "$SITE"/imagehash* "$SITE"/ImageHash*

# Compile ahead of time and never check the sources again, so Python never writes inside the
# signed app. The macro's own files in Application Support still get normal caches.
"$HOST_PY" -W ignore -m compileall -q -j 0 --invalidation-mode unchecked-hash "$RES/python/lib/python3.12"

echo "Building the launcher"
clang -arch "$ARCH" -mmacosx-version-min="$MIN_MACOS" -O2 \
    -I "$RES/python/include/python3.12" -L "$RES/python/lib" -lpython3.12 \
    -Wl,-rpath,@executable_path/../Resources/python \
    -Wl,-rpath,@executable_path/../Resources/python/lib \
    -o "$APP/Contents/MacOS/Fuzzy Macro" "$HERE/launcher.c"
rm -rf "$RES/python/bin" "$RES/python/include" "$RES/python/share" "$RES/python/lib/pkgconfig"

echo "Copying the macro's files"
cp "$ROOT/packaging/bootstrap.py" "$HERE/window.py" "$RES/"
mkdir -p "$RES/macro"
(cd "$ROOT" && git ls-files -z | xargs -0 tar -cf - | tar -xf - -C "$RES/macro")
# A new build id makes the app copy its files into Application Support again.
echo "$(git -C "$ROOT" rev-parse HEAD)$(git -C "$ROOT" diff --quiet HEAD || date +-%s)" > "$RES/build.txt"
VERSION="$(cat "$ROOT/src/webapp/version.txt")"

ICONSET="$OUT/AppIcon.iconset"
mkdir -p "$ICONSET"
for size in 16 32 128 256 512; do
    sips -z $size $size "$ROOT/src/webapp/assets/icons/macro_icon.png" -s format png --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
    if [ $size -le 256 ]; then
        sips -z $((size * 2)) $((size * 2)) "$ROOT/src/webapp/assets/icons/macro_icon.png" -s format png --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
    fi
done
iconutil -c icns "$ICONSET" -o "$RES/AppIcon.icns"
rm -rf "$ICONSET"

cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key><string>Fuzzy Macro</string>
    <key>CFBundleIdentifier</key><string>com.fuzzyteam.fuzzymacro</string>
    <key>CFBundleName</key><string>Fuzzy Macro</string>
    <key>CFBundleDisplayName</key><string>Fuzzy Macro</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleIconFile</key><string>AppIcon</string>
    <key>CFBundleShortVersionString</key><string>$VERSION</string>
    <key>CFBundleVersion</key><string>$VERSION</string>
    <key>LSMinimumSystemVersion</key><string>$MIN_MACOS</string>
    <key>NSHighResolutionCapable</key><true/>
    <!-- The macro window is the app: closing it quits. A Dock icon could not handle Quit. -->
    <key>LSUIElement</key><true/>
    <!-- App Nap would slow the macro's timers while its window is hidden behind Roblox. -->
    <key>NSAppSleepDisabled</key><true/>
    <key>NSAppleEventsUsageDescription</key><string>Fuzzy Macro opens, closes and arranges Roblox.</string>
</dict>
</plist>
EOF

echo "Signing"
find "$RES/python" -type f \( -name "*.so" -o -name "*.dylib" \) -print0 | xargs -0 codesign --force --sign - 2>/dev/null
codesign --force --sign - "$APP"
codesign --verify --strict "$APP"

mkdir -p "$ROOT/dist"
ZIP="$ROOT/dist/Fuzzy-Macro-$VERSION-macOS-$ARCH.zip"
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"
echo "Built $ZIP"

# The installer always puts the app in Applications, even when another copy of it (like this
# build) is elsewhere on the Mac, and refuses Macs the app can't run on.
STAGE="$OUT/pkg-root"
rm -rf "$STAGE" "$OUT/app.pkg"
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/Fuzzy Macro.app"
pkgbuild --analyze --root "$STAGE" "$OUT/component.plist" >/dev/null
plutil -replace 0.BundleIsRelocatable -bool NO "$OUT/component.plist"
pkgbuild --quiet --root "$STAGE" --component-plist "$OUT/component.plist" --install-location /Applications \
    --identifier com.fuzzyteam.fuzzymacro --version "$VERSION" "$OUT/app.pkg"
cat > "$OUT/distribution.xml" <<EOF
<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
    <title>Fuzzy Macro</title>
    <options customize="never" require-scripts="false" hostArchitectures="$HOSTS"/>
    <domains enable_localSystem="true"/>
    <volume-check>
        <allowed-os-versions><os-version min="$MIN_MACOS"/></allowed-os-versions>
    </volume-check>
    <choices-outline>
        <line choice="app"/>
    </choices-outline>
    <choice id="app" visible="false">
        <pkg-ref id="com.fuzzyteam.fuzzymacro"/>
    </choice>
    <pkg-ref id="com.fuzzyteam.fuzzymacro" version="$VERSION" onConclusion="none">app.pkg</pkg-ref>
</installer-gui-script>
EOF
PKG="$ROOT/dist/Fuzzy-Macro-$VERSION-macOS-$ARCH.pkg"
rm -f "$PKG"
productbuild --quiet --distribution "$OUT/distribution.xml" --package-path "$OUT" "$PKG"
rm -rf "$STAGE" "$OUT/app.pkg" "$OUT/component.plist" "$OUT/distribution.xml"
echo "Built $PKG"
