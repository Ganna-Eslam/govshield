# Builds the Chrome Web Store zip from browser-extension\chrome. Run from the repo root:
#   powershell -ExecutionPolicy Bypass -File tools\make_store_zip.ps1
# The store refuses a manifest with a "key" field, so the copy in the zip has none. The repo manifest is not changed.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$src = Join-Path $root "browser-extension\chrome"
$tmp = Join-Path $env:TEMP "govshield-store"
$zip = Join-Path $root "GovShield-Store-Extension.zip"
Remove-Item $tmp, $zip -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $tmp | Out-Null
Copy-Item (Join-Path $src "*") $tmp -Recurse -Force
Remove-Item (Join-Path $tmp "INSTALL_AR.txt") -Force -ErrorAction SilentlyContinue
$mf = Join-Path $tmp "manifest.json"
$json = Get-Content $mf -Raw | ConvertFrom-Json
$json.PSObject.Properties.Remove("key")
($json | ConvertTo-Json -Depth 20) | Set-Content $mf -Encoding UTF8
# Compress-Archive in Windows PowerShell 5.1 writes "icons\icon16.png" with a backslash, which the store rejects.
# Build the zip by hand so every entry uses a forward slash.
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$fs = [System.IO.File]::Open($zip, [System.IO.FileMode]::Create)
$za = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create)
$base = (Resolve-Path $tmp).Path.TrimEnd("\") + "\"
foreach ($f in Get-ChildItem $tmp -Recurse -File) {
  $name = $f.FullName.Substring($base.Length).Replace("\", "/").TrimStart("/")
  [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($za, $f.FullName, $name, [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
}
$za.Dispose(); $fs.Dispose()
Write-Host "Store zip: $zip"
