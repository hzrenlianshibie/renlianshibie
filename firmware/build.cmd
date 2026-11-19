@echo off
rem ==========================================================================
rem  Firmware build helper.
rem
rem  Why not build in place: this project lives under a path containing
rem  non-ASCII characters, and cmake 4.0.3 crashes on such paths (0xC0000409).
rem  So we mirror the sources to an ASCII path and build there.
rem
rem  IMPORTANT: this file must keep CRLF line endings. cmd.exe misparses
rem  LF-only batch files (set lines silently do nothing), which is exactly
rem  how we once spent an evening building stale code.
rem
rem  Usage:
rem    build.cmd                  build
rem    build.cmd menuconfig       open config menu
rem    build.cmd -p COM3 flash    flash
rem    build.cmd -p COM3 monitor  serial monitor
rem ==========================================================================
setlocal
set "DST=C:\esp\attendance-fw"

rem %~dp0 ends with a backslash; "C:\path\" makes robocopy swallow the quote
rem and fail silently. pushd gives us the clean path without the trailing slash.
pushd "%~dp0"
set "SRC=%CD%"
popd

echo [1/2] mirror sources to %DST%
robocopy "%SRC%" "%DST%" /E /XD build /NFL /NDL /NJH /NJS >nul
if not exist "%DST%\CMakeLists.txt" (
    echo mirror failed: %DST%\CMakeLists.txt not found
    exit /b 1
)
rem robocopy still "succeeds" with a broken path, so verify the mirror by hand.
py -3.13 "%SRC%\mirror_check.py" "%SRC%" "%DST%"
if errorlevel 1 (
    echo Mirror check FAILED - refusing to build stale code.
    exit /b 1
)

echo [2/2] build
set "ARGS=%*"
if "%ARGS%"=="" set "ARGS=build"
powershell -NoProfile -ExecutionPolicy Bypass -Command ". 'C:\esp\v6.1\esp-idf-env.ps1'; Set-Location '%DST%'; idf.py %ARGS%; exit $LASTEXITCODE"

if errorlevel 1 (
    echo.
    echo BUILD FAILED - see the last 20 lines above
    exit /b 1
)
py -3.13 "%SRC%\mirror_check.py" "%SRC%" "%DST%" --bin "%DST%\build\attendance_cam.bin"
if errorlevel 1 (
    echo Build produced no fresh binary - treat as failure.
    exit /b 1
)
echo.
echo BUILD OK -^> %DST%\build\attendance_cam.bin
