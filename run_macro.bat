@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PYTHONUTF8=1"
set "FUZZY_LAUNCHER_STARTED=1"

set "PROJECT_ROOT=%~dp0"
set "VENV_PATH=%USERPROFILE%\fuzzy-macro-env"
set "PYTHON_EXE=%VENV_PATH%\Scripts\python.exe"
set "FUZZY_AFTER_INSTALL="
if /i "%~1"=="--after-install" set "FUZZY_AFTER_INSTALL=1"

if not exist "%PYTHON_EXE%" (
    echo Virtual environment not found. Installing dependencies first...
    call "%PROJECT_ROOT%install_dependencies.bat" --no-launch
    if errorlevel 1 exit /b 1
    set "FUZZY_AFTER_INSTALL=1"
)

:: Screen reading and game input need administrator rights, so relaunch elevated. Go through cmd /d /s /c with
:: outer quotes so paths containing spaces, apostrophes or cmd metacharacters like ( ) & @ ^ still launch.
fltmc >nul 2>&1
if not errorlevel 1 goto :elevated
set "FUZZY_LAUNCHER=%~f0"
powershell -NoProfile -Command "$q = [char]34; $arg = '/d /s /c ' + $q + $q + $env:FUZZY_LAUNCHER + $q + $(if ($env:FUZZY_AFTER_INSTALL) { ' --after-install' }) + $q; Start-Process -FilePath 'cmd.exe' -ArgumentList $arg -WorkingDirectory $env:PROJECT_ROOT -Verb 'RunAs'" >nul 2>&1
if errorlevel 1 (
    echo Fuzzy Macro needs administrator access. Run this again and choose Yes at the prompt.
    pause
    exit /b 1
)
exit /b 0

:elevated
:: Let dependency updates finish before stopping the old process tree from this virtual environment (/T).
powershell -NoProfile -Command "$procs = Get-CimInstance Win32_Process; $waited = $false; $procs | Where-Object { $_.Name -ieq 'cmd.exe' -and $_.CommandLine -match '(?:^|[\s\\\x22])install_dependencies\.bat\x22?\s+--no-launch\x22?\s*$' } | ForEach-Object { $waited = $true; Write-Host 'Waiting for dependency installation to finish...'; Wait-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }; if ($waited) { $procs = Get-CimInstance Win32_Process }; $procs | Where-Object { $_.ExecutablePath -ieq $env:PYTHON_EXE -and $_.CommandLine -match '^\s*(?:\x22[^\x22]+\x22|\S+)\s+\x22?main\.py\x22?\s*$' } | ForEach-Object { $null = taskkill /PID $_.ProcessId /T /F 2>$null }"

:: The installer deletes this folder when it ends, so finding it here means an installation is still running or was
:: closed partway through replacing onnxruntime. Text reading can't work until that is finished.
if not exist "%VENV_PATH%\onnx-download" goto :start
if defined FUZZY_AFTER_INSTALL goto :start
powershell -NoProfile -Command "exit [int][bool](Get-CimInstance Win32_Process | Where-Object { ($_.Name -ieq 'cmd.exe' -and $_.CommandLine -match 'install_dependencies\.bat') -or ($_.ExecutablePath -ieq $env:PYTHON_EXE -and $_.CommandLine -match '\s-m pip\s|modelManager') })"
if errorlevel 1 (
    echo An installation is already running. It opens Fuzzy Macro when it finishes.
    echo If it stopped with an error, close its window and run this again.
    pause
    exit /b 1
)
echo The last installation was interrupted. Finishing it first...
call "%PROJECT_ROOT%install_dependencies.bat" --no-launch
if errorlevel 1 exit /b 1
set "FUZZY_AFTER_INSTALL=1"

:start
:: Force Python to use certifi for SSL (fixes Discord/aiohttp)
if exist "%VENV_PATH%\Lib\site-packages\certifi\cacert.pem" set "SSL_CERT_FILE=%VENV_PATH%\Lib\site-packages\certifi\cacert.pem"

:: An update can replace this file while the older copy is waiting on main.py. cmd then carries on from the same
:: position in the new file, so stop here unless this copy ran from the top.
if not defined FUZZY_LAUNCHER_STARTED exit /b 0

cd /d "%PROJECT_ROOT%src"
:: One line, so cmd has nothing left to read from this file once the macro closes.
"%PYTHON_EXE%" main.py & (if errorlevel 1 pause) & exit /b
