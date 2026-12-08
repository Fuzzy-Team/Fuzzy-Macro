# Builds the Windows app (64-bit, Windows 10+) from the files git tracks in this checkout.
#
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
#
# Needs git, Visual Studio or its Build Tools with the C++ workload, and Inno Setup 6. The results
# are dist\Fuzzy-Macro-<version>-Windows-x64.zip, holding a "Fuzzy Macro" folder with
# Fuzzy Macro.exe, and the installer dist\Fuzzy-Macro-<version>-Windows-x64-Setup.exe.
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path "$PSScriptRoot\..\..").Path
$Here = "$Root\packaging\windows"
$Cache = "$Root\build\cache"
$Out = "$Root\build\windows"
$AppDir = "$Out\Fuzzy Macro"
$Res = "$AppDir\app"

$PythonRelease = "20261201"
$PythonVersion = "3.12.16"
$Triple = "x86_64-pc-windows-msvc"
$Sha256 = "67d952ecde2c1e0b8d1ccc2912944e44399a7b6d67e5d23184d63c8ae6e8f4fa"

# Libraries as install_dependencies.bat installs them. Keep the two lists the same.
$Packages = @(
    "numpy<2", "opencv-python-headless<4.11", "torch", "torchvision", "easyocr", "pyautogui",
    "pydirectinput", "mss", "pillow", "discord-webhook", "discord.py", "aiohttp==3.10.5", "pypresence",
    "fuzzywuzzy", "python-Levenshtein", "pyscreeze<0.1.29", "gevent", "eel", "requests", "pynput",
    "psutil", "certifi",
    # The app's own window (window.py), not part of install_dependencies.bat
    "pywebview"
)

# Native commands don't stop the script when they fail, so check each one
function Invoke-Checked {
    # No param block, so arguments like -m reach the command instead of binding to this function
    $Command, $Arguments = $args
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command failed with exit code $LASTEXITCODE" }
}

# Download the standalone Python, checked against its published SHA-256
New-Item -ItemType Directory -Force $Cache | Out-Null
$Archive = "$Cache\cpython-$PythonVersion+$PythonRelease-$Triple-install_only.tar.gz"
if (-not (Test-Path $Archive)) {
    $Url = "https://github.com/astral-sh/python-build-standalone/releases/download/$PythonRelease/cpython-$PythonVersion%2B$PythonRelease-$Triple-install_only.tar.gz"
    Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile "$Archive.download"
    Move-Item "$Archive.download" $Archive
}
if ((Get-FileHash $Archive -Algorithm SHA256).Hash -ne $Sha256) { throw "$Archive does not match its SHA-256" }

if (Test-Path $AppDir) { Remove-Item -Recurse -Force $AppDir }
New-Item -ItemType Directory -Force $Res | Out-Null
Invoke-Checked tar -xzf $Archive -C $Res
$Python = "$Res\python\python.exe"

Write-Host "Installing libraries"
Invoke-Checked $Python -m pip install --quiet --no-compile --disable-pip-version-check @Packages

# Compile ahead of time and never check the sources again, so Python never writes inside the app
Invoke-Checked $Python -W ignore -m compileall -q -j 0 --invalidation-mode unchecked-hash "$Res\python\Lib"

Write-Host "Building the launcher"
$Icon = "$Out\app.ico"
Invoke-Checked $Python -c "import sys; from PIL import Image; Image.open(sys.argv[1]).convert('RGBA').save(sys.argv[2], sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])" `
    "$Root\src\webapp\assets\icons\macro_icon.png" $Icon
Set-Content "$Out\app.rc" "1 ICON `"$($Icon -replace '\\', '\\')`""
$VsWhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$Vs = & $VsWhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $Vs) { throw "Visual Studio with the C++ workload is not installed" }
# vcvars64 sets up the compiler for this cmd session only
Set-Content "$Out\compile.bat" @"
@call "$Vs\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
rc /nologo /fo "$Out\app.res" "$Out\app.rc" || exit /b 1
cl /nologo /O2 /MT /I "$Res\python\include" /Fo"$Out\\" /Fe"$AppDir\Fuzzy Macro.exe" "$Here\launcher.c" "$Out\app.res" /link /LIBPATH:"$Res\python\libs" /SUBSYSTEM:WINDOWS /ENTRY:wmainCRTStartup /MANIFEST:EMBED /DELAYLOAD:python312.dll delayimp.lib
"@
Invoke-Checked cmd /c "$Out\compile.bat"
foreach ($Name in "Scripts", "include", "libs") { Remove-Item -Recurse -Force "$Res\python\$Name" }
Get-ChildItem $Res -Recurse -Filter *.pdb | Remove-Item -Force

Write-Host "Copying the macro's files"
Copy-Item "$Root\packaging\bootstrap.py", "$Here\window.py" $Res
New-Item -ItemType Directory -Force "$Res\macro" | Out-Null
Push-Location $Root
try {
    git ls-files | Set-Content -Encoding ascii "$Out\files.txt"
    if ($LASTEXITCODE -ne 0) { throw "git ls-files failed" }
    Invoke-Checked tar -cf "$Out\macro.tar" -T "$Out\files.txt"
    # A new build id makes the app copy its files into %LOCALAPPDATA% again
    $Build = (git rev-parse HEAD).Trim()
    git diff --quiet HEAD
    if ($LASTEXITCODE -ne 0) { $Build += "-" + [DateTimeOffset]::Now.ToUnixTimeSeconds() }
} finally {
    Pop-Location
}
Invoke-Checked tar -xf "$Out\macro.tar" -C "$Res\macro"
[IO.File]::WriteAllText("$Res\build.txt", $Build)
# Without it the app never copies a newer build's files over the old ones
if (-not (Get-Content "$Res\build.txt" -Raw)) { throw "build.txt was not written" }
Remove-Item "$Out\macro.tar", "$Out\files.txt", "$Out\compile.bat", "$Out\app.rc", "$Out\app.res", "$Out\launcher.obj"

$Version = (Get-Content "$Root\src\webapp\version.txt" -Raw).Trim()
New-Item -ItemType Directory -Force "$Root\dist" | Out-Null
$Zip = "$Root\dist\Fuzzy-Macro-$Version-Windows-x64.zip"
if (Test-Path $Zip) { Remove-Item $Zip }
Invoke-Checked tar -a -cf $Zip -C $Out "Fuzzy Macro"
Write-Host "Built $Zip"

Write-Host "Building the installer"
$Iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
if (-not $Iscc) { $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $Iscc)) { throw "Inno Setup 6 is not installed" }
Invoke-Checked $Iscc /Q "/DAppDir=$AppDir" "/DIcon=$Icon" "/DVersion=$Version" "/DOutputDir=$Root\dist" "$Here\installer.iss"
Remove-Item $Icon
Write-Host "Built $Root\dist\Fuzzy-Macro-$Version-Windows-x64-Setup.exe"
