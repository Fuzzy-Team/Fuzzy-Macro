# Fuzzy Display

Pinned universal helper built from the source commit in manifest.json. The archive preserves executable permissions and contains the upstream MIT notice. Users enable it in Config → Other Settings → Display and pick a 1920x1080, 1600x900 or 1366x768 game area (default 1920x1080). The macro passes that size to the helper at launch. It defaults to off and requires macOS 13+.

Build updates in the Fuzzy-Team/Fuzzy-Display repository with bash build.sh, then replace FuzzyDisplay.tar.gz and update both hashes and the source commit in manifest.json. The loader verifies the archive and executable before launch. The extracted app lives under runtime user data so macOS privacy permissions have a stable path across macro starts.

This binary is ad hoc signed, not Developer ID signed or notarized. Live checks on macOS 27.0.1 arm64 passed for display creation, the 1920x1080 game crop at 1x, input, OCR, replacement-client rejoin, preview focus, repeated start/hide/show, negative display origins, both capture paths and placement restoration. Those checks were run on version 1.0.2 at 1920x1080. Versions 1.0.4 and 1.1.0 have only been build- and hash-verified so far, and the 1600x900 and 1366x768 sizes have not been run live. Physical Retina hardware, Intel runtime, older macOS releases, sleep/wake and clean-machine Gatekeeper/permission setup remain untested.
