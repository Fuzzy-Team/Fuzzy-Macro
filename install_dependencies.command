#!/bin/bash

VENV_NAME="fuzzy-macro-env"
VENV_PATH="$HOME/$VENV_NAME"

# The files run_macro.command requires of the environment. One missing any of them (for example after an
# interrupted install) is refused by the launcher, so the installer repairs it instead of skipping it.
venv_complete() {
    [ -f "$VENV_PATH/pyvenv.cfg" ] && [ -x "$VENV_PATH/bin/python" ] && [ -s "$VENV_PATH/bin/activate" ] && [ -r "$VENV_PATH/bin/activate" ]
}

create_virtual_env() {
    if [ ! -d "$VENV_PATH" ]; then
        printf "\033[1;35mCreating virtual environment at $VENV_PATH\033[0m\n"
    elif venv_complete; then
        printf "\033[1;32mVirtual environment already exists at $VENV_PATH\033[0m\n"
        return
    else
        # Running venv on the existing folder restores the missing files and keeps the installed libraries.
        printf "\033[1;33mRepairing incomplete virtual environment at $VENV_PATH\033[0m\n"
    fi
    "$PYTHON_CMD" -m venv "$VENV_PATH"
}

activate_virtual_env() {
    printf "\033[1;35mActivating virtual environment\033[0m\n"
    source "$VENV_PATH/bin/activate"
}

# Run the venv's pip directly. A venv moved from where it was created still points
# `activate` at the old path, so a bare `pip` would fall through to another Python.
venv_pip() {
    "$VENV_PATH/bin/python" -m pip "$@"
}

install_pip_package() {
	local packages="$1"
	local extra_args="$2"
	local tmp_constraint
	tmp_constraint=$(mktemp)
	printf "%s\n" "$constraints" > "$tmp_constraint"
	local constraint_arg="--constraint $tmp_constraint"

	if [ "$chip" = "arm64" ]; then
		arch -arm64 "$VENV_PATH/bin/python" -m pip install --prefer-binary --trusted-host pypi.org --trusted-host pypi.python.org --trusted-host files.pythonhosted.org --default-timeout=100 $extra_args $packages $constraint_arg
	else
		#fallback for other architectures
		venv_pip install --prefer-binary --trusted-host pypi.org --trusted-host pypi.python.org --trusted-host files.pythonhosted.org --default-timeout=100 $extra_args $packages $constraint_arg
	fi
	local status=$?

	rm -f "$tmp_constraint"
	return "$status"
}

# Stop instead of printing "Installation complete!" when pip failed.
pip_failed() {
	printf "\033[31;1mInstalling the libraries failed. Fix the error above, then run this installer again.\033[0m\n"
	exit 1
}

upgrade_pip_tools() {
    if [ "$chip" = "arm64" ]; then
        arch -arm64 "$PYTHON_CMD" -m pip install --upgrade pip setuptools wheel
    else
        "$PYTHON_CMD" -m pip install --upgrade pip setuptools wheel
    fi
}

#get system information
chip=$(arch)
os_ver=$(sw_vers -productVersion)

# Reject a download whose SHA-256 does not match the pinned digest.
verify_sha256() {
	local file="$1" expected="$2" actual
	actual=$(shasum -a 256 "$file" | awk '{print $1}')
	if [ "$actual" != "$expected" ]; then
		rm -f "$file"
		printf "\033[31;1m%s did not match the expected SHA-256. The file was deleted.\033[0m\n" "$file"
		return 1
	fi
}

# BSD sort on macOS supports version sorting.
version_at_least() {
	# sw_vers reports ".0" releases without the patch number (13.0), which sort -V
	# ranks below 13.0.0, so pad both versions to major.minor.patch first.
	local have="$1" need="$2"
	case "$have" in *.*.*) ;; *) have="$have.0" ;; esac
	case "$need" in *.*.*) ;; *) need="$need.0" ;; esac
	[ "$(printf '%s\n' "$have" "$need" | sort -V | head -n1)" = "$need" ]
}

#check mac compatibility

if [ "$chip" = 'arm64' ]; then
	if ! version_at_least "$os_ver" "13.0.0"; then
		printf "\033[31;1mYour mac is not compatible. It has to be Ventura or later. Consider updating it. \033[0m\n"
		exit 1
	fi
else 
	if ! version_at_least "$os_ver" "10.12.0"; then
		printf "\033[31;1mYour mac is not compatible. It has to be 10.12 or later. Consider updating it. \033[0m\n"
		exit 1
	fi
fi

printf "\033[32;1mYour mac is compatible \033[0m\n\n\n"

# A working virtual environment only needs its libraries updated, so Python, the Command Line
# Tools and the venv are left as they are. Fuzzy Macro Launcher installs one that has no system
# Python behind it.
venv_ver=$("$VENV_PATH/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)
if [ -n "$venv_ver" ] && [ -x "$VENV_PATH/bin/pip" ] && venv_complete; then
	venv_ready=1
fi

#Check if python ver is installed

# Only use a framework build of Python (python.org's, which the .pkg below installs, or
# Homebrew's). A python3.x found on PATH can be a pyenv shim, which is not a framework build,
# and a venv built from that is slow and has no Python Dock icon.
# Set PYTHON_CMD in this shell: command substitution loses the cached brew prefix.
brew_prefix_checked=""
brew_prefix=""
framework_python() {
	PYTHON_CMD="/Library/Frameworks/Python.framework/Versions/$1/bin/python$1"
	if [ -x "$PYTHON_CMD" ] && "$PYTHON_CMD" --version >/dev/null 2>&1; then
		return 0
	fi
	if [ -z "$brew_prefix_checked" ]; then
		brew_prefix_checked=1
		brew_prefix="$(brew --prefix 2>/dev/null || true)"
	fi
	local brew="$brew_prefix/opt/python@$1/bin/python$1"
	if [ -n "$brew_prefix" ] && [ -x "$brew" ] && "$brew" --version >/dev/null 2>&1; then
		PYTHON_CMD="$brew"
		return 0
	fi
	PYTHON_CMD=""
}

constraints=$'numpy<2'
if [ "$chip" = 'arm64' ]; then
	# Apple Silicon runs Python 3.9 to 3.12 (numpy<2 has no wheels for 3.13). Keep the version
	# an existing virtual environment was built with, so updates never switch Python. Otherwise
	# use the newest one installed, and install 3.12 when there is none.
	python_ver=""
	[ -n "$venv_ready" ] && python_ver="$venv_ver"
	for ver in $venv_ver 3.12 3.11 3.10 3.9; do
		[ -n "$python_ver" ] && break
		case "$ver" in
			3.9|3.10|3.11|3.12) ;;
			*) continue ;;
		esac
		framework_python "$ver"
		if [ -n "$PYTHON_CMD" ]; then
			python_ver="$ver"
			break
		fi
	done
	if [ -z "$python_ver" ]; then
		python_ver="3.12"
		python_link="/www.python.org/ftp/python/3.12.10/python-3.12.10-macos11.pkg"
		python_sha="8373e58da4ea146b3eb1c1f9834f19a319440b6b679b06050b1f9ee3237aa8e4"
	fi
elif [ "$chip" = 'i386' ]; then
	if version_at_least "$os_ver" "10.15.0"; then
		python_ver="3.8"
		python_link="/www.python.org/ftp/python/3.8.0/python-3.8.0-macosx10.9.pkg"
		python_sha="30961fe060da9dc5afdc4e789a57fe9bcc0d20244474e9f095d7bfc89d2e1869"
		constraints=$'numpy<2\npyobjc-core<11.0\npyobjc<11.0'
	else 
		python_ver="3.7"
		python_link="/www.python.org/ftp/python/3.7.9/python-3.7.9-macosx10.9.pkg"
		python_sha="bf54a14eef23467991e8c7a88c7307762e484c024a94ec1ee292ac1db3d41fc9"
		# urllib3 2.x needs OpenSSL 1.1.1+, and python.org's Python 3.7.0 to 3.7.3 ship 1.1.0.
		constraints=$'numpy<2\npyobjc-core<10.0\npyobjc<10.0\nurllib3<2'
	fi
fi

if [ -z "$venv_ready" ]; then
	if [ "$chip" != 'arm64' ]; then
		framework_python "$python_ver"
	fi

	if [ -n "$PYTHON_CMD" ]; then
		printf "\033[1;32mPython is already installed\033[0m\n"
			if [ "$chip" = "arm64" ]; then
				if "$PYTHON_CMD" -c 'import platform; print(platform.machine())' 2>/dev/null | grep -qi "arm64"; then
					echo -e "\033[1;32mPython $python_ver has an arm64 binary\033[0m"
				else
					echo -e "\033[1;31mThere are no arm64 binaries for Python $python_ver!\033[0m"
					echo -e "\033[1;33mFix: reinstall Python $python_ver with arm64 binaries (brew, miniforge) or use a universal/arm64 build.\033[0m"
				fi
			fi
	else
		printf "\033[1;35mPython is not installed, installing python ${python_ver}\nThere should be a popup for the python installer.\n\033[0m"
		PYTHON_CMD="/Library/Frameworks/Python.framework/Versions/$python_ver/bin/python$python_ver"
		filename=${python_link##*/}
		curl -fO "https:/${python_link}" || exit 1
		verify_sha256 "${filename}" "$python_sha" || exit 1
		open "${filename}" || exit 1
		# Wait until python installation has finished.
		until "$PYTHON_CMD" --version &> /dev/null; do
		  sleep 5;
		done
	fi

	if xcode-select --print-path &> /dev/null; then
		printf "\033[1;32mCommand Line Tools are already installed.\033[0m\n"
	else
		printf "\033[1;35mInstall Command Line Tools. There should be a pop-up; click the install button.\033[0m\n"
		xcode-select --install
		# Wait until XCode Command Line Tools installation has finished.
		until xcode-select --print-path &> /dev/null; do
		  sleep 5
		done
	fi

	printf "\033[1;35mMaking sure pip is installed\033[0m\n\n"
	"$PYTHON_CMD" -m ensurepip
	upgrade_pip_tools

	printf "\033[1;35mInstalling SSL certificates for Python\033[0m\n"

	#find and run the Install Certificates command for the specific Python version
	cert_command="/Applications/Python ${python_ver}/Install Certificates.command"
	if [ -f "$cert_command" ]; then
		printf "\033[1;32mFound certificate installer for Python ${python_ver}\033[0m\n"
		"$cert_command"
	else
		printf "\033[1;31mDid not find certificate installer for Python ${python_ver}\033[0m\n"
	fi

	attempt=1
	while [ "$attempt" -le 3 ]; do
		create_virtual_env
		activate_virtual_env
	
		# Validate Python, pip and the files the launcher requires inside the venv
		if venv_complete && [ -x "$VENV_PATH/bin/pip" ]; then
			echo -e "\033[1;32mVirtual environment is valid\033[0m"
			break
		else
			echo -e "\033[1;31mVirtual environment is broken, recreating...\033[0m"
			rm -rf "$VENV_PATH"
			((attempt++))
			sleep 2
		
		fi
	done
fi

venv_pip install --upgrade pip setuptools wheel
printf "\033[1;35mInstalling libraries\033[0m\n\n"

# Everything is installed in one pip call at the end so pip resolves it together, and the
# numpy<2 below (and the constraints file) keeps numpy below 2. Each branch below adds its own
# packages. Only the pyobjc ColorSync/ApplicationServices/CoreText packages on the
# oldest-macOS branch get a separate --no-deps call.
packages="numpy<2 pyautogui pillow discord-webhook pypresence fuzzywuzzy python-Levenshtein pyscreeze<0.1.29 gevent eel requests pynput psutil pyobjc-framework-WebKit"
# Wheels built for macOS 10.12 on Intel (github.com/Fuzzy-Team/Fuzzy-Macro-Wheels). PyPI has no
# Intel OpenCV wheel that runs on macOS 10.12-11 and loads the AI Gather ONNX models (they need
# OpenCV 4.8+), and its aiohttp 3.7.4 has none below 10.14. pip checks the sha256 after the #.
wheels="https://github.com/Fuzzy-Team/Fuzzy-Macro-Wheels/releases/download/legacy-macos-3"
if [ "$python_ver" = '3.7' ]; then
	# discord.py 2.x needs Python 3.8. 1.7.3 has no slash commands, so the bot runs them as
	# fuzz! prefix commands (modules/discord_bot/legacyCommands.py). It needs aiohttp below 3.8;
	# 3.7.4.post0 is the newest.
	# mss 9.0.1 needs Python 3.8, so Python 3.7 takes the newest mss it supports.
	packages="$packages discord.py==1.7.3 $wheels/aiohttp-3.7.4.post0-cp37-cp37m-macosx_10_12_x86_64.whl#sha256=5d232cc01fbe8ae0d69c2680ea32af55e0283abfe2a31ce7d3121d296dacd711 mss"
else
	packages="$packages discord.py aiohttp==3.10.5 mss==9.0.1"
fi

if version_at_least "$python_ver" "3.9" || { [ "$python_ver" = '3.8' ] && version_at_least "$os_ver" "12.0.0"; }; then
	# This installs the latest opencv-headless below 4.11.
	# Core ML models run through the system framework, so coremltools is not needed
	packages="$packages opencv-python-headless<4.11 ocrmac pyobjc-framework-CoreML pyobjc-framework-ScreenCaptureKit pyobjc-framework-ColorSync<12.0 pyobjc-framework-ApplicationServices"
	# Nothing on this path uses these anymore: torch (from before coremltools stopped needing it),
	# scipy/PyWavelets (came with ImageHash), coremltools and what it pulled in, Flask (stream.py
	# uses the standard library), and the dependencies of matplotlib, httpx and torch.
	# Leave websocket-client installed: Fuzzy Remote uses it from this same environment.
	venv_pip uninstall -y torch torchvision scipy PyWavelets \
		coremltools sympy mpmath protobuf tqdm pyaml PyYAML cattrs exceptiongroup \
		flask werkzeug jinja2 markupsafe itsdangerous blinker \
		networkx fsspec filelock fonttools contourpy kiwisolver cycler python-dateutil \
		anyio httpcore h11
	# A venv from the older Intel path (a Mac updated from macOS 11) has opencv-python, which
	# shares its cv2 files with the headless package. Remove all variants so the install below
	# puts back one clean copy. A venv that only has the headless package is left alone.
	if venv_pip list --format=freeze | grep -qiE '^opencv-(python|contrib-python|contrib-python-headless)=='; then
		venv_pip uninstall -y opencv-python opencv-contrib-python opencv-python-headless opencv-contrib-python-headless
	fi

elif version_at_least "$os_ver" "10.15.0"; then
	# Keep exactly one OpenCV package installed because all variants share the cv2 namespace.
	# pip replaces an installed opencv-python itself, so only the other variants are removed.
	venv_pip uninstall -y opencv-contrib-python opencv-python-headless opencv-contrib-python-headless
	packages="$packages $wheels/opencv_python-4.11.0.86-cp38-cp38-macosx_10_12_x86_64.whl#sha256=83bc5c4a45b494e6ef33a88dd22c0527df88d05e77e2e66b37bb4038fff3aa55 onnxruntime pyobjc-framework-ColorSync<12.0 pyobjc-framework-ApplicationServices"
	onnx_text_reading=1

else
	# Apple Vision OCR needs macOS 10.15, so text is read with the ONNX text models. pyobjc 9.2's
	# ApplicationServices imports CoreText without declaring it, so list CoreText here.
	install_pip_package "pyobjc-framework-ColorSync<11.0 pyobjc-framework-ApplicationServices<11.0 pyobjc-framework-CoreText<11.0" "--no-deps" || pip_failed
	packages="$packages pyobjc-core<11.0 pyobjc-framework-Cocoa<11.0 $wheels/opencv_python-4.11.0.86-cp37-cp37m-macosx_10_12_x86_64.whl#sha256=6fa718f43386ab0f9d1435592229bb36b53f701d141b70ff048b706e0dd2a4f6 onnxruntime"
	onnx_text_reading=1
fi
install_pip_package "$packages" || pip_failed
if [ -n "$onnx_text_reading" ]; then
	if ! "$VENV_PATH/bin/python" -c "import onnxruntime"; then
		printf "\033[31;1monnxruntime could not load, so the macro can't read text. Fix the error above, then run this installer again.\033[0m\n"
		exit 1
	fi
	# easyocr and torch from earlier installs are no longer used
	venv_pip uninstall -y easyocr torch torchvision scipy scikit-image shapely pyclipper python-bidi ninja PyYAML networkx imageio tifffile lazy_loader PyWavelets
	# Download the text models while online, so the macro can read text without internet later
	(cd "$(dirname "$0")/src" && "$VENV_PATH/bin/python" -c "from modules.misc import modelManager as m; raise SystemExit(1 if m.ensure_missing_models(m.TEXT_MODELS)['failures'] else 0)") \
		|| printf "\033[1;33mCould not download the text models. The macro will try again the first time it reads text.\033[0m\n"
fi
# no longer used; ocrmac imports matplotlib whenever it is installed, slowing startup
venv_pip uninstall -y matplotlib html2image httpx ImageHash

"$VENV_PATH/bin/python" << "EOF" || exit 1

# install_certifi.py
#
# sample script to install or update a set of default Root Certificates
# for the ssl module.  Uses the certificates provided by the certifi package:
#       https://pypi.org/project/certifi/

import os
import os.path
import ssl
import stat
import subprocess
import sys

STAT_0o775 = ( stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR
             | stat.S_IRGRP | stat.S_IWGRP | stat.S_IXGRP
             | stat.S_IROTH |                stat.S_IXOTH )

def main():
    openssl_dir, openssl_cafile = os.path.split(
        ssl.get_default_verify_paths().openssl_cafile)

    print(" -- pip install --upgrade certifi")
    subprocess.check_call([sys.executable,
        "-E", "-s", "-m", "pip", "install", "--upgrade", "certifi"])

    import certifi

    # Homebrew's Python uses a certificate file that its other programs share, so leave that alone.
    # run_macro.command points SSL_CERT_FILE at certifi either way.
    if not openssl_dir.startswith(sys.base_prefix + os.sep):
        print(" -- this Python shares its certificates, skipping")
        return

    try:
        os.chdir(openssl_dir)
        relpath_to_certifi_cafile = os.path.relpath(certifi.where())
        print(" -- removing any existing file or link")
        try:
            os.remove(openssl_cafile)
        except FileNotFoundError:
            pass
        print(" -- creating symlink to certifi certificate bundle")
        os.symlink(relpath_to_certifi_cafile, openssl_cafile)
        print(" -- setting permissions")
        os.chmod(openssl_cafile, STAT_0o775)
    except OSError:
        # Python's OpenSSL folder can be owned by root, or missing when no system Python is
        # installed. run_macro.command points SSL_CERT_FILE at certifi, so the macro does not
        # need this link.
        print(" -- can't write there, skipping (run_macro.command uses certifi directly)")
    print(" -- update complete")

if __name__ == '__main__':
    main()
EOF
# Keep the tunnel binary inside the macro environment; no Homebrew is needed.
cf_arch=amd64
[ "$chip" = "arm64" ] && cf_arch=arm64
cf_ver=2026.12.2
cf_sha=f64432dc7b116f78f70853900cc2bb2fd8bc2d9b38acd704b23dcdce2cacfa97
[ "$cf_arch" = "arm64" ] && cf_sha=9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3
# Older Macs can't run the current cloudflared. 2025.2.1 is built with Go 1.22, which needs macOS
# 10.15, and 2023.8.2 with Go 1.20, the last to support macOS 10.13 and 10.14.
if ! version_at_least "$os_ver" "10.15.0"; then
    cf_ver=2023.8.2
    cf_sha=154395f8f7da7c3af799f73c07386e16e162152cbb1d8a1e9035db706c03687c
elif ! version_at_least "$os_ver" "13.0.0"; then
    cf_ver=2025.2.1
    cf_sha=1ef8e2dab7fe4932a3a72b053b38ea4f1ee63a2941780ecfaf8401218bc38748
    [ "$cf_arch" = "arm64" ] && cf_sha=a4dbe2adc1fb1731b2de65b44354f8a813892f608952fbbbee9ff2881cbe7e9d
fi
cf_installed=""
if [ -x "$VENV_PATH/bin/cloudflared" ]; then
	cf_installed=$("$VENV_PATH/bin/cloudflared" --version 2>/dev/null || true)
fi
case "$cf_installed" in
	*"version ${cf_ver} "*) ;;
	*)
		cf_tmp=$(mktemp -d) || exit 1
		if ! curl -fL --retry 3 "https://github.com/cloudflare/cloudflared/releases/download/$cf_ver/cloudflared-darwin-$cf_arch.tgz" -o "$cf_tmp/cloudflared.tgz" ||
		   ! verify_sha256 "$cf_tmp/cloudflared.tgz" "$cf_sha" ||
		   ! tar -xzf "$cf_tmp/cloudflared.tgz" -C "$cf_tmp" ||
		   ! chmod +x "$cf_tmp/cloudflared" ||
		   ! "$cf_tmp/cloudflared" --version ||
		   ! mv "$cf_tmp/cloudflared" "$VENV_PATH/bin/cloudflared"; then
			# Only streaming needs it, so carry on without it.
			echo "Could not install the remote access tool (cloudflared). Streaming may not work, but everything else will."
			echo "If your antivirus blocked it, check its quarantine or notifications. Run this installer again to retry."
		fi
		rm -rf "$cf_tmp"
		;;
esac

printf "\n\n\n\033[32;1mInstallation complete!\033[0m\n"
