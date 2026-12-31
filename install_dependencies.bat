@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PYTHONUTF8=1"

:: The venv lives outside the macro folder, like on macOS, so updates never touch it.
set "PROJECT_ROOT=%~dp0"
set "VENV_PATH=%USERPROFILE%\fuzzy-macro-env"
set "PYTHON_EXE=%VENV_PATH%\Scripts\python.exe"
set "ONNX_DIR=%VENV_PATH%\onnx-download"
:: Written when the graphics card package can't load on this PC, so later runs keep the CPU one. Delete it to try again.
set "ONNX_CPU_ONLY=%VENV_PATH%\onnx-cpu-only.txt"
set "ONNX_PACKAGE=onnxruntime-directml"
if exist "%ONNX_CPU_ONLY%" set "ONNX_PACKAGE=onnxruntime"
:: The Windows bitmap matcher and DirectML wheels need an x64 Python build, even on an Arm PC.
set "VERSION_CHECK=import sys, sysconfig; sys.exit(0 if (3, 9) <= sys.version_info[:2] <= (3, 12) and sysconfig.get_platform() == 'win-amd64' else 1)"

if exist "%PYTHON_EXE%" goto :venv_ready

:: Use the newest compatible Python installed, and install 3.12 if there is none.
set "PYTHON_CMD="
call :try_python py -3.12
call :try_python py -3.11
call :try_python py -3.10
call :try_python py -3.9
if not defined PYTHON_CMD call :try_python python
if not defined PYTHON_CMD call :install_python
if not defined PYTHON_CMD (
    echo Install the Windows x64 edition of Python 3.12 from python.org, then run this again.
    echo The bitmap matcher and DirectML wheels require x64 Python, even on an Arm PC.
    goto :failed
)
echo Creating virtual environment at "%VENV_PATH%"
%PYTHON_CMD% -m venv "%VENV_PATH%"
if errorlevel 1 goto :failed

:venv_ready
"%PYTHON_EXE%" -c "%VERSION_CHECK%"
if errorlevel 1 (
    echo The virtual environment at "%VENV_PATH%" could not start, or is not Windows x64 Python 3.9 to 3.12.
    echo If your antivirus blocked its python.exe, check its quarantine or notifications.
    echo The bitmap matcher and DirectML wheels require x64 Python, even on an Arm PC.
    echo Rename or delete that folder and run this again.
    goto :failed
)

:: If a switch below was interrupted with neither onnxruntime package installed, put one back from the saved
:: download first. The rest needs internet, and text reading shouldn't stay broken without it.
if not exist "%ONNX_DIR%" goto :onnx_recovered
"%PYTHON_EXE%" -m pip show onnxruntime onnxruntime-directml >nul 2>&1
if not errorlevel 1 goto :onnx_recovered
"%PYTHON_EXE%" -m pip install --no-index --find-links "%ONNX_DIR%" "numpy<2" %ONNX_PACKAGE%
if errorlevel 1 "%PYTHON_EXE%" -m pip install --no-index --find-links "%ONNX_DIR%" "numpy<2" onnxruntime
:onnx_recovered

"%PYTHON_EXE%" -m pip install --upgrade pip "setuptools<82" wheel
if errorlevel 1 goto :failed
:: Uninstalling another OpenCV variant can leave headless metadata intact but remove shared cv2 files.
"%PYTHON_EXE%" -c "import importlib.metadata as m, re, sys; variants=('opencv-python','opencv-contrib-python','opencv-contrib-python-headless','opencv-python-headless'); found=[(name,d.version) for d in m.distributions() if d.metadata.get('Name') and (name:=re.sub(r'[-_.]+', '-', d.metadata['Name']).lower()) in variants]; ok=len(found)==1 and found[0][0]=='opencv-python-headless' and re.fullmatch(r'4\.(8|9|10)\.\d+\.\d+',found[0][1] or ''); sys.exit(0 if ok else 1)" >nul 2>&1
if not errorlevel 1 "%PYTHON_EXE%" -I -c "import cv2; cv2.matchTemplate; cv2.dnn.readNetFromONNX" >nul 2>&1
if errorlevel 1 "%PYTHON_EXE%" -m pip uninstall -y opencv-python opencv-contrib-python opencv-python-headless opencv-contrib-python-headless
if errorlevel 1 goto :failed

:: onnxruntime-directml runs the AI models on the graphics card and still has the CPU provider for text reading.
:: It shares its files with the CPU-only package, so removing that one breaks it. Remove both, then install it again.
:: Download both first: a failed download leaves the working package alone, and the CPU one can be put back.
if exist "%ONNX_CPU_ONLY%" goto :onnx_clean
"%PYTHON_EXE%" -m pip show onnxruntime >nul 2>&1
if errorlevel 1 goto :onnx_clean
"%PYTHON_EXE%" -m pip download --only-binary=:all: --default-timeout=100 -d "%ONNX_DIR%" "numpy<2" onnxruntime
if errorlevel 1 goto :failed
"%PYTHON_EXE%" -m pip download --only-binary=:all: --default-timeout=100 -d "%ONNX_DIR%" "numpy<2" onnxruntime-directml
if errorlevel 1 goto :failed
"%PYTHON_EXE%" -m pip uninstall -y onnxruntime onnxruntime-directml
if errorlevel 1 goto :onnx_restore
"%PYTHON_EXE%" -m pip install --no-index --find-links "%ONNX_DIR%" "numpy<2" onnxruntime-directml
if errorlevel 1 goto :onnx_restore
:onnx_clean
"%PYTHON_EXE%" -m pip install --prefer-binary --default-timeout=100 "numpy<2" "opencv-python-headless<4.11" %ONNX_PACKAGE% pyautogui pydirectinput mss pillow discord-webhook discord.py aiohttp==3.10.5 pypresence fuzzywuzzy python-Levenshtein "pyscreeze<0.1.29" gevent eel requests pynput psutil certifi
if errorlevel 1 goto :failed

:: Text reading runs on onnxruntime, which needs the Microsoft Visual C++ runtime. Windows doesn't always have it.
"%PYTHON_EXE%" -c "import onnxruntime" >nul 2>&1
if not errorlevel 1 goto :onnx_ok
call :install_vc_runtime
"%PYTHON_EXE%" -c "import onnxruntime" >nul 2>&1
if not errorlevel 1 goto :onnx_ok
:: The graphics card version can't load on this PC. Text reading and the AI models still work on the CPU.
"%PYTHON_EXE%" -m pip uninstall -y onnxruntime-directml
if exist "%ONNX_DIR%" "%PYTHON_EXE%" -m pip install --no-index --find-links "%ONNX_DIR%" "numpy<2" onnxruntime
if not exist "%ONNX_DIR%" "%PYTHON_EXE%" -m pip install --prefer-binary --default-timeout=100 onnxruntime
"%PYTHON_EXE%" -c "import onnxruntime" >nul 2>&1
if errorlevel 1 (
    echo Text reading needs the Microsoft Visual C++ Redistributable. Install it from
    echo https://download.visualstudio.microsoft.com/download/pr/ced55bd0-7b56-4221-832d-ba87f2f40e8c/CC0FF0EB1DC3F5188AE6300FAEF32BF5BEEBA4BDD6E8E445A9184072096B713B/VC_redist.x64.exe, then run this again.
    goto :failed
)
echo onnxruntime-directml could not load on this PC.>"%ONNX_CPU_ONLY%"
:onnx_ok
:: Text reading used easyocr and torch before. Remove them and what only they used (about 1 GB).
"%PYTHON_EXE%" -m pip uninstall -y easyocr torch torchvision scipy scikit-image shapely pyclipper python-bidi ninja networkx imageio tifffile lazy_loader

:: Download the text models while online, so the macro can read text without internet later.
pushd "%PROJECT_ROOT%src"
"%PYTHON_EXE%" -c "from modules.misc.windows_certificates import trustWindowsCertificates; trustWindowsCertificates(); from modules.misc import modelManager as m; raise SystemExit(1 if m.ensure_missing_models(m.TEXT_MODELS)['failures'] else 0)"
if errorlevel 1 echo Could not download the text models. The macro will try again the first time it reads text.
popd

:: Install the tunnel binary alongside Python so no separate install is needed.
:: Skip the 56 MB download when the pinned version is already there and works. If that can't be checked in time,
:: download it.
:: PowerShell's progress bar makes downloads many times slower, so every download here turns it off.
echo Checking the remote access tool (cloudflared)...
powershell -NoProfile -Command "$ProgressPreference = 'SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; $exe = $env:VENV_PATH + '\Scripts\cloudflared.exe'; $pinned = '2026.12.2'; $sha = '6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264'; try { $info = New-Object Diagnostics.ProcessStartInfo($exe, '--version'); $info.UseShellExecute = $false; $info.RedirectStandardOutput = $true; $check = [Diagnostics.Process]::Start($info); if (-not $check.WaitForExit(10000)) { $check.Kill(); $null = $check.WaitForExit(5000) } elseif ($check.ExitCode -eq 0 -and $check.StandardOutput.ReadToEnd() -like ('*version ' + $pinned + ' *')) { exit 0 } } catch { }; try { $download = $exe + '.download'; Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-windows-amd64.exe' -OutFile $download; $file = [IO.File]::OpenRead($download); try { $hash = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($file)).Replace('-', '') } finally { $file.Close() }; if ($hash -ne $sha) { Remove-Item -Force $download; Write-Error 'cloudflared SHA-256 mismatch'; exit 1 }; Move-Item -Force $download $exe } catch { Write-Error $_; if (Test-Path ($exe + '.download')) { Remove-Item -Force ($exe + '.download') }; exit 1 }"
if not errorlevel 1 "%VENV_PATH%\Scripts\cloudflared.exe" --version
:: Only streaming needs it, so carry on without it.
if errorlevel 1 (
    echo Could not install the remote access tool ^(cloudflared^). Streaming may not work, but everything else will.
    echo If your antivirus blocked it, check its quarantine or notifications. Run this installer again to retry.
)

:: run_macro.bat takes this folder as a sign that an installation is running or was interrupted, so delete it last.
call :clear_onnx_download
echo Installation complete.
if /i "%~1"=="--no-launch" exit /b 0
:: --after-install stops the macro from starting this installer again if it still cannot load a library.
call "%PROJECT_ROOT%run_macro.bat" --after-install
exit /b %errorlevel%

:install_python
set "PY_INSTALLER=%TEMP%\python-3.12.10-amd64.exe"
echo Windows x64 Python 3.9 to 3.12 not found. Downloading Python 3.12.10 x64...
powershell -NoProfile -Command "$ProgressPreference = 'SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile $env:PY_INSTALLER"
if errorlevel 1 exit /b 0
call :verify_sha256 "%PY_INSTALLER%" 67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb
if errorlevel 1 (
    echo The Python installer could not be read or did not match the expected SHA-256, so it was not used.
    echo If your antivirus blocked it, check its quarantine or notifications.
    exit /b 1
)
echo Installing Python 3.12.10 x64...
start /wait "" "%PY_INSTALLER%" /quiet InstallAllUsers=0 Include_launcher=0 PrependPath=0 Include_test=0
del "%PY_INSTALLER%" >nul 2>&1
call :try_python "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
exit /b 0

:install_vc_runtime
set "VC_INSTALLER=%TEMP%\vc_redist.x64.exe"
echo Installing the Microsoft Visual C++ runtime. Choose Yes if Windows asks for permission.
powershell -NoProfile -Command "$ProgressPreference = 'SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://download.visualstudio.microsoft.com/download/pr/ced55bd0-7b56-4221-832d-ba87f2f40e8c/CC0FF0EB1DC3F5188AE6300FAEF32BF5BEEBA4BDD6E8E445A9184072096B713B/VC_redist.x64.exe' -OutFile $env:VC_INSTALLER"
if errorlevel 1 exit /b 0
call :verify_sha256 "%VC_INSTALLER%" cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b
if errorlevel 1 (
    echo The Visual C++ installer could not be read or did not match the expected SHA-256, so it was not used.
    echo If your antivirus blocked it, check its quarantine or notifications.
    exit /b 0
)
start /wait "" "%VC_INSTALLER%" /install /quiet /norestart
del "%VC_INSTALLER%" >nul 2>&1
exit /b 0

:verify_sha256
set "VERIFY_FILE=%~1"
set "VERIFY_HASH=%~2"
powershell -NoProfile -Command "$hash = ''; try { $file = [IO.File]::OpenRead($env:VERIFY_FILE); try { $hash = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($file)).Replace('-', '') } finally { $file.Close() } } catch { Write-Host $_ }; if ($hash -ne $env:VERIFY_HASH) { if (Test-Path -LiteralPath $env:VERIFY_FILE) { Remove-Item -Force -LiteralPath $env:VERIFY_FILE }; exit 1 }"
exit /b %errorlevel%

:try_python
if defined PYTHON_CMD exit /b 0
%* -c "%VERSION_CHECK%" >nul 2>&1
if not errorlevel 1 set "PYTHON_CMD=%*"
exit /b 0

:clear_onnx_download
if exist "%ONNX_DIR%" rmdir /s /q "%ONNX_DIR%" >nul 2>&1
exit /b 0

:onnx_restore
:: This can be temporary, such as a file in use, so the next installation tries the switch again.
echo Could not switch to the graphics card package. Putting the CPU package back.
"%PYTHON_EXE%" -m pip uninstall -y onnxruntime-directml
"%PYTHON_EXE%" -m pip install --force-reinstall --no-deps --no-index --find-links "%ONNX_DIR%" onnxruntime
if errorlevel 1 goto :failed
set "ONNX_PACKAGE=onnxruntime"
goto :onnx_clean

:failed
:: Keep the download while neither package is installed, so run_macro.bat finishes this on the next start.
"%PYTHON_EXE%" -m pip show onnxruntime onnxruntime-directml >nul 2>&1
if not errorlevel 1 call :clear_onnx_download
echo Dependency installation failed. See the error above.
pause
exit /b 1
