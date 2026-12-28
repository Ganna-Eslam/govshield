@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "ISCC="
for %%V in (6 7) do (
  if exist "%ProgramFiles(x86)%\Inno Setup %%V\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup %%V\ISCC.exe"
  if exist "%ProgramFiles%\Inno Setup %%V\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup %%V\ISCC.exe"
  if exist "%LOCALAPPDATA%\Programs\Inno Setup %%V\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup %%V\ISCC.exe"
)
if not defined ISCC goto no_inno
if not exist ".govshield-pilot-dist\GovShield\GovShield.exe" goto no_dist
echo Using: %ISCC%
"%ISCC%" "windows-pilot\GovShield.iss" || goto failed
echo.
echo INSTALLER READY: .govshield-pilot-dist\GovShield-Setup.exe
for %%F in (".govshield-pilot-dist\GovShield-Setup.exe") do echo Size: %%~zF bytes
echo Smoke-test it on a clean PC before sharing. Do not share an older Setup as this build.
exit /b 0
:no_inno
echo Inno Setup is not installed (looked for versions 6 and 7). Install it from https://jrsoftware.org/isdl.php, then run this again.
exit /b 1
:no_dist
echo Run BUILD_WINDOWS.bat first: .govshield-pilot-dist\GovShield\GovShield.exe is missing.
exit /b 1
:failed
echo INSTALLER BUILD FAILED. If the message says the data is too big, set DiskSpanning=yes in windows-pilot\GovShield.iss.
exit /b 1
