@echo off
setlocal EnableExtensions DisableDelayedExpansion
title GovShield - Windows pilot
cd /d "%~dp0" || exit /b 1
if not exist "%~dp0GovShield.exe" (
  echo GovShield.exe is missing. Extract the whole ZIP to a normal folder first.
  pause
  exit /b 1
)
"%~dp0GovShield.exe"
set "GOVSHIELD_EXIT=%ERRORLEVEL%"
echo.
if not "%GOVSHIELD_EXIT%"=="0" echo GovShield stopped with code %GOVSHIELD_EXIT%. See the error above. Do not share the token.
pause
exit /b %GOVSHIELD_EXIT%
