# Builds GovShield-Setup.exe. Run from the repo root:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# Needs: py -m pip install pyinstaller   and   Inno Setup 6 or 7 (iscc.exe)
param(
  [string]$Version = "0.1.4",
  [string]$ReviewCopy = "",
  [string]$Iscc = ""
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$root = Split-Path $here
if (-not $ReviewCopy) { $ReviewCopy = Join-Path $root "GovShield-Full-Local-ReviewCopy" }
$appSrc = Join-Path $here "build\app"        # assembled below from the repo code
$tessSrc = Join-Path $ReviewCopy "Tesseract-OCR"
$extSrc = Join-Path $root "browser-extension\chrome"
foreach ($p in (Join-Path $root "local-service"), (Join-Path $root "privacy-engine"), $tessSrc, $extSrc) { if (-not (Test-Path $p)) { throw "Missing: $p" } }
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { throw "Port 8000 is busy: close the running GovShield first." }

$work = Join-Path $here "build"
$stage = Join-Path $here "stage\GovShield"
Remove-Item $work, (Join-Path $here "stage"), (Join-Path $here "out") -Recurse -Force -ErrorAction SilentlyContinue

# The app is the code of this repo (local-service + privacy-engine). Only Tesseract comes from the review copy.
New-Item -ItemType Directory -Force $appSrc | Out-Null
foreach ($d in "local-service", "privacy-engine") { Copy-Item (Join-Path $root $d) (Join-Path $appSrc $d) -Recurse -Force }
Get-ChildItem $appSrc -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

Write-Host "1/5 reading the imports of the app"
$mods = & py (Join-Path $here "collect_imports.py") $appSrc
$args = @("--noconfirm", "--clean", "--onedir", "--console", "--name", "GovShield",
          "--distpath", (Join-Path $work "dist"), "--workpath", (Join-Path $work "tmp"), "--specpath", $work,
          "--collect-all", "pypdfium2", "--collect-submodules", "uvicorn", "--hidden-import", "scipy.ndimage")
foreach ($m in $mods) { if ($m) { $args += @("--hidden-import", $m) } }
foreach ($x in "fitz", "pymupdf", "torch", "transformers", "tensorflow", "tokenizers", "huggingface_hub", "safetensors", "matplotlib", "tkinter") { $args += @("--exclude-module", $x) }
$args += (Join-Path $here "service_launcher.py")

Write-Host "2/5 PyInstaller (a few minutes)"
& py -m PyInstaller @args
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Write-Host "3/5 assembling the folder"
New-Item -ItemType Directory -Force $stage | Out-Null
Copy-Item (Join-Path $work "dist\GovShield\*") $stage -Recurse -Force
Copy-Item $appSrc (Join-Path $stage "app") -Recurse -Force
Get-ChildItem (Join-Path $stage "app") -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Copy-Item $tessSrc (Join-Path $stage "Tesseract-OCR") -Recurse -Force
Copy-Item $extSrc (Join-Path $stage "ChromeExtension") -Recurse -Force
Set-Content (Join-Path $stage "README.txt") "GovShield $Version. Start it from the shortcut, paste the token in the Chrome extension settings. Test with fake data only."

Write-Host "4/5 smoke test: does the service start?"
$env:GOVSHIELD_NO_CLIP = "1"
$p = Start-Process -FilePath (Join-Path $stage "GovShield.exe") -PassThru -WindowStyle Hidden
$ok = $false
for ($i = 0; $i -lt 120; $i++) {
  Start-Sleep 1
  if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { $ok = $true; break }
  if ($p.HasExited) { break }
}
Get-Process GovShield -ErrorAction SilentlyContinue | Stop-Process -Force
Remove-Item Env:GOVSHIELD_NO_CLIP
if (-not $ok) { throw "The service did not start. Run $stage\GovShield.exe in a console to see the error." }
Write-Host "   service started OK"

Write-Host "5/5 installer"
if (-not $Iscc) {
  $cands = @()
  foreach ($v in "7", "6") {
    $cands += "$env:LOCALAPPDATA\Programs\Inno Setup $v\ISCC.exe"
    $cands += "C:\Program Files (x86)\Inno Setup $v\ISCC.exe"
    $cands += "C:\Program Files\Inno Setup $v\ISCC.exe"
  }
  $Iscc = $cands | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $Iscc) { throw "Inno Setup (6 or 7) not found (ISCC.exe). Install it, or pass -Iscc <path>." }
& $Iscc "/DAppVersion=$Version" (Join-Path $here "installer.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "Done: $(Join-Path $here 'out\GovShield-Setup.exe')"
