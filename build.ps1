param(
    [switch]$SkipIrecoveryCheck
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "==> Installing build dependencies"
python -m pip install -r requirements-build.txt

Write-Host "==> Downloading pinned tsschecker + futurerestore"
python scripts/fetch_tools.py

if (-not (Test-Path "tools\windows\irecovery.exe") -and -not $SkipIrecoveryCheck) {
    Write-Warning "tools\windows\irecovery.exe is missing. Run scripts/copy_irecovery_msys2.sh from an MSYS2 UCRT64 shell after installing mingw-w64-ucrt-x86_64-libirecovery."
}

Write-Host "==> Running unit tests"
python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw "Tests failed" }

Write-Host "==> Building single-file executable"
pyinstaller --noconfirm --clean Checkm8Downgrader.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Write-Host "==> Packaging release ZIP"
$stage = "release\Checkm8Downgrader"
if (Test-Path "release") { Remove-Item "release" -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Copy-Item "dist\Checkm8Downgrader.exe" $stage
Copy-Item "README.md" $stage
Copy-Item "THIRD_PARTY_NOTICES.md" $stage
Copy-Item "LICENSE" $stage
Copy-Item "licenses" $stage -Recurse
Copy-Item "docs" $stage -Recurse
Copy-Item "research" $stage -Recurse
Compress-Archive -Path "$stage\*" -DestinationPath "release\Checkm8Downgrader-windows-x64.zip" -Force
Write-Host "==> Done: release\Checkm8Downgrader-windows-x64.zip"
