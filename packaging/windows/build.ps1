# Builds the Windows installer: dist\ChessMistakeCoach-Setup-<version>.exe
#
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
#
# Steps:
#   1. a clean build environment with the app and PyInstaller (build\venv)
#   2. PyInstaller packs Python, the app and its libraries into
#      dist\Chess Mistake Coach\ (with Chess Mistake Coach.exe)
#   3. the official Stockfish release is downloaded, checked against its
#      published SHA-256, and put in dist\Chess Mistake Coach\stockfish\
#   4. Inno Setup turns that folder into one Setup .exe
#
# Options:
#   -Python <exe>     Python to build with (default: py -3.12, else python)
#   -SkipStockfish    don't bundle Stockfish (the app then looks for one installed)
#   -SkipInstaller    stop after step 3 (no Inno Setup needed)

param(
    [string]$Python = "",
    [switch]$SkipStockfish,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $root

# Stockfish release to bundle. To upgrade: change both lines; the digest is on
# the release's GitHub page (or: gh api repos/official-stockfish/Stockfish/releases/latest).
$StockfishUrl = "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip"
$StockfishSha256 = "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7"

$AppName = "Chess Mistake Coach"
$dist = Join-Path $root "dist"
$appDir = Join-Path $dist $AppName
$build = Join-Path $root "build"

function Say($message) { Write-Host "==> $message" -ForegroundColor Cyan }
function Fail($message) { Write-Host "ERROR: $message" -ForegroundColor Red; exit 1 }
function Check($what) { if ($LASTEXITCODE -ne 0) { Fail "$what failed (exit code $LASTEXITCODE)." } }

# 1. Build environment ------------------------------------------------------------
if (-not $Python) {
    if (Get-Command py -ErrorAction SilentlyContinue) { $pyCmd = @("py", "-3.12") } else { $pyCmd = @("python") }
} else {
    $pyCmd = @($Python)
}
$venv = Join-Path $build "venv"
$venvPython = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Say "Creating the build environment ($($pyCmd -join ' '))"
    $extra = @(); if ($pyCmd.Count -gt 1) { $extra = $pyCmd[1..($pyCmd.Count - 1)] }
    & $pyCmd[0] @extra -m venv $venv; Check "Creating the build environment"
}
Say "Installing the app and PyInstaller into the build environment"
& $venvPython -m pip install --disable-pip-version-check --quiet ".[web]" "pyinstaller>=6.16,<7"
Check "pip install"

$version = (& $venvPython -c "import importlib.metadata as m; print(m.version('chess-mistake-coach'))").Trim()
Check "Reading the version"
Say "Building Chess Mistake Coach $version"

# 2. PyInstaller -----------------------------------------------------------------
if (Test-Path $appDir) { Remove-Item -Recurse -Force $appDir }
$pkg = Join-Path $root "chess_mistake_coach"
& $venvPython -m PyInstaller --noconfirm --clean --windowed `
    --name $AppName `
    --icon (Join-Path $pkg "web\static\icon.ico") `
    --distpath $dist --workpath (Join-Path $build "pyinstaller") --specpath $build `
    --add-data "$(Join-Path $pkg 'web\templates');chess_mistake_coach\web\templates" `
    --add-data "$(Join-Path $pkg 'web\static');chess_mistake_coach\web\static" `
    --add-data "$(Join-Path $pkg 'templates');chess_mistake_coach\templates" `
    --collect-submodules chess_mistake_coach `
    --collect-submodules uvicorn `
    (Join-Path $PSScriptRoot "app_entry.py")
Check "PyInstaller"

Copy-Item (Join-Path $root "LICENSE") (Join-Path $appDir "LICENSE.txt")

# 3. Stockfish -------------------------------------------------------------------
if (-not $SkipStockfish) {
    $zip = Join-Path $build "stockfish.zip"
    if (-not (Test-Path $zip) -or (Get-FileHash $zip -Algorithm SHA256).Hash -ne $StockfishSha256) {
        Say "Downloading Stockfish"
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest -Uri $StockfishUrl -OutFile $zip
    }
    $hash = (Get-FileHash $zip -Algorithm SHA256).Hash
    if ($hash -ne $StockfishSha256) { Fail "The Stockfish download doesn't match its published checksum ($hash)." }

    $sfDir = Join-Path $appDir "stockfish"
    Expand-Archive -Path $zip -DestinationPath $sfDir -Force
    $exe = Get-ChildItem $sfDir -Recurse -Filter "stockfish*.exe" | Select-Object -First 1
    if (-not $exe) { Fail "No stockfish*.exe in the Stockfish download." }
    $reply = "uci`nquit`n" | & $exe.FullName
    if (-not ($reply -match "uciok")) { Fail "The bundled Stockfish didn't answer." }
    Say "Bundled $($exe.Name)"
    @"
Chess Mistake Coach bundles Stockfish, a free chess engine distributed under the
GNU General Public License version 3 (see the Copying.txt file in this folder,
or https://www.gnu.org/licenses/gpl-3.0.html). Stockfish's source code, for
exactly this release, is at https://github.com/official-stockfish/Stockfish
(tag sf_19).
"@ | Set-Content -Encoding utf8 (Join-Path $sfDir "README-Stockfish.txt")
}

if ($SkipInstaller) {
    Say "Done: $appDir"
    exit 0
}

# 4. Inno Setup ------------------------------------------------------------------
$iscc = @(
    (Get-Command iscc -ErrorAction SilentlyContinue | ForEach-Object Source),
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) { Fail "Inno Setup 6 isn't installed (https://jrsoftware.org/isinfo.php), or use -SkipInstaller." }

Say "Building the installer with Inno Setup"
& $iscc /Q "/DAppVersion=$version" (Join-Path $PSScriptRoot "installer.iss")
Check "Inno Setup"
Say "Done: $(Join-Path $dist "ChessMistakeCoach-Setup-$version.exe")"
