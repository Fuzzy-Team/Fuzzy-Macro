@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PYTHONUTF8=1"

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

:: Screen reading and game input need administrator rights, so relaunch elevated. The path goes through an
:: environment variable so apostrophes in folder names work.
fltmc >nul 2>&1
if not errorlevel 1 goto :elevated
set "FUZZY_LAUNCHER=%~f0"
powershell -NoProfile -Command "$p = @{ FilePath = $env:FUZZY_LAUNCHER; WorkingDirectory = $env:PROJECT_ROOT; Verb = 'RunAs' }; if ($env:FUZZY_AFTER_INSTALL) { $p.ArgumentList = '--after-install' }; Start-Process @p" >nul 2>&1
if errorlevel 1 (
    echo Fuzzy Macro needs administrator access. Run this again and choose Yes at the prompt.
    pause
    exit /b 1
)
exit /b 0

:elevated
:: Let dependency updates finish before stopping the old process tree from this virtual environment (/T).
powershell -NoProfile -Command "$procs = Get-CimInstance Win32_Process; $waited = $false; $procs | Where-Object { $_.Name -ieq 'cmd.exe' -and $_.CommandLine -match '(?:^|[\s\\\x22])install_dependencies\.bat\x22?\s+--no-launch\x22?\s*$' } | ForEach-Object { $waited = $true; Write-Host 'Waiting for dependency installation to finish...'; Wait-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }; if ($waited) { $procs = Get-CimInstance Win32_Process }; $procs | Where-Object { $_.ExecutablePath -ieq $env:PYTHON_EXE -and $_.CommandLine -match '^\s*(?:\x22[^\x22]+\x22|\S+)\s+\x22?main\.py\x22?\s*$' } | ForEach-Object { $null = taskkill /PID $_.ProcessId /T /F 2>$null }"

:: An installer started by hand may still be using this folder. Wait until it deletes it or is closed, so two of
:: them never change the same packages. After an installation, that installer can be the one that started this.
if not defined FUZZY_AFTER_INSTALL if exist "%VENV_PATH%\onnx-download" powershell -NoProfile -Command "$told = $false; while ((Test-Path -LiteralPath ($env:VENV_PATH + '\onnx-download')) -and (Get-CimInstance Win32_Process | Where-Object { ($_.Name -ieq 'cmd.exe' -and $_.CommandLine -match 'install_dependencies\.bat') -or ($_.ExecutablePath -ieq $env:PYTHON_EXE -and $_.CommandLine -match '\s-m pip\s') })) { if (-not $told) { $told = $true; Write-Host 'Another installation is running. Waiting for it to finish. If it stopped with an error, close its window.' }; Start-Sleep -Seconds 1 }"

:: The installer deletes this folder when it ends, so finding it now means it was closed partway through
:: replacing onnxruntime. Text reading can't work until that is finished.
if exist "%VENV_PATH%\onnx-download" (
    echo The last installation was interrupted. Finishing it first...
    call "%PROJECT_ROOT%install_dependencies.bat" --no-launch
    if errorlevel 1 exit /b 1
    set "FUZZY_AFTER_INSTALL=1"
)

:: Force Python to use certifi for SSL (fixes Discord/aiohttp)
if exist "%VENV_PATH%\Lib\site-packages\certifi\cacert.pem" set "SSL_CERT_FILE=%VENV_PATH%\Lib\site-packages\certifi\cacert.pem"

cd /d "%PROJECT_ROOT%src"
"%PYTHON_EXE%" main.py
if errorlevel 1 pause
