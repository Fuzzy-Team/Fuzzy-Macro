@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "helper=src\recover.py"
if not exist "%helper%" set "helper=src\data\user\updates\recover.py"
if exist "%USERPROFILE%\fuzzy-macro-env\Scripts\python.exe" (
    "%USERPROFILE%\fuzzy-macro-env\Scripts\python.exe" -s "%helper%"
) else (
    py -3 -s "%helper%"
)
pause
