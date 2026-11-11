@echo off
rem ==========================================================================
rem  Firmware build helper.
rem
rem  Why not build in place: this project lives under a path containing
rem  non-ASCII characters, and cmake 4.0.3 crashes on such paths (0xC0000409).
rem  So we mirror the sources to an ASCII path and build there.
rem
rem  Usage:
rem    build.cmd                  build
rem    build.cmd menuconfig       open config menu
rem    build.cmd -p COM3 flash    flash
rem    build.cmd -p COM3 monitor  serial monitor
rem ==========================================================================
setlocal
set "DST=C:\esp\attendance-fw"

echo [1/2] mirror sources to %DST%
robocopy "%~dp0" "%DST%" /E /XD build /NFL /NDL /NJH /NJS >nul
if not exist "%DST%\CMakeLists.txt" (
    echo mirror failed: %DST%\CMakeLists.txt not found
    exit /b 1
)

echo [2/2] build
powershell -NoProfile -ExecutionPolicy Bypass -Command ". 'C:\esp\v6.1\esp-idf-env.ps1'; Set-Location '%DST%'; if ($args.Count -eq 0) { idf.py build } else { idf.py @args }" %*

if errorlevel 1 (
    echo.
    echo BUILD FAILED - see the last 20 lines above
) else (
    echo.
    echo BUILD OK -^> %DST%\build\attendance_cam.bin
)
