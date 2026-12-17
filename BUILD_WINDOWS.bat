@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "BUILD=%~dp0.govshield-build"
set "DIST=%~dp0.govshield-pilot-dist"
set "GS_WINDOWS_FULL=0"
set "EXTRA="
set "ZIPNAME=GovShield-Windows-Pilot.zip"
if not "%~1"=="" if /i not "%~1"=="full" goto usage
if /i "%~1"=="full" (
  set "GS_WINDOWS_FULL=1"
  set "EXTRA=--full"
  set "ZIPNAME=GovShield-Windows-Full-Local-Only.zip"
)
set "PY=%BUILD%\venv\Scripts\python.exe"
set "PIP_REQUIRE_VIRTUALENV=1"
set "HF_HUB_OFFLINE=0"
set "HF_HUB_DISABLE_XET=1"
set "HF_HUB_DISABLE_IMPLICIT_TOKEN=1"
set "HF_HUB_DISABLE_TELEMETRY=1"
set "PYTHONPATH="
set "PYTHONHOME="
if not exist "local-service\main.py" goto wrong_folder
py -3.12 -c "import platform, struct, sys; sys.exit(not (platform.machine().lower() in ('amd64','x86_64') and struct.calcsize('P') == 8))" || goto python_missing
if exist "%DIST%\%ZIPNAME%" if not exist "%DIST%\%ZIPNAME%.previous" move /y "%DIST%\%ZIPNAME%" "%DIST%\%ZIPNAME%.previous" || goto failed
if exist "%DIST%\%ZIPNAME%" del "%DIST%\%ZIPNAME%" || goto failed
if not exist "%PY%" py -3.12 -m venv "%BUILD%\venv" || goto failed
"%PY%" -m pip install --index-url https://download.pytorch.org/whl/cpu "torch==2.10.0+cpu" || goto failed
"%PY%" -m pip install --index-url https://pypi.org/simple -r "windows-pilot\requirements-build.txt" || goto failed
if "%GS_WINDOWS_FULL%"=="1" (
  "%PY%" -m pip install --index-url https://pypi.org/simple "PyMuPDF==1.28.2" || goto failed
)
"%PY%" -m pip check || goto failed
"%PY%" "windows-pilot\prepare.py" models "%BUILD%" || goto failed
"%PY%" -m PyInstaller --noconfirm --clean --workpath "%BUILD%\work" --distpath "%DIST%" "windows-pilot\GovShield.spec" || goto failed
"%PY%" "windows-pilot\prepare.py" release "%DIST%" %EXTRA% || goto failed
echo.
echo BUILD COMPLETE. Smoke-test the build before use. Only the Pilot ZIP is for sharing.
exit /b 0
:usage
echo Usage: BUILD_WINDOWS.bat or BUILD_WINDOWS.bat full
exit /b 1
:wrong_folder
echo Extract the kit into the GovShield repo root, next to README.md.
exit /b 1
:python_missing
echo Build PC only: install official Python 3.12 x64 with the py launcher, then open a fresh cmd.
exit /b 1
:failed
echo BUILD FAILED. Do not share a previous ZIP as if it were this build.
exit /b 1
