@echo off
REM Build script for debugpy Windows attach DLLs
REM
REM Requires Visual Studio or Build Tools with MSVC compiler (cl.exe).
REM Run from a "Developer Command Prompt" or after calling vcvarsall.bat.
REM
REM Usage:
REM   build_dlls.bat          - builds all architectures available
REM   build_dlls.bat x64      - builds 64-bit only
REM   build_dlls.bat x86      - builds 32-bit only
REM   build_dlls.bat arm64    - builds ARM64 only
REM
REM Output goes to: src/debugpy/server/injection/binaries/

setlocal

set SRC_DIR=%~dp0
set OUT_DIR=%SRC_DIR%..\binaries

if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"

set ARCH=%1
if "%ARCH%"=="" set ARCH=all

echo Building debugpy attach DLLs...
echo Source: %SRC_DIR%attach.c
echo Output: %OUT_DIR%

REM Common compiler flags. /guard:cf enables Control Flow Guard and
REM /DYNAMICBASE forces ASLR; both are required to clear binskim hardening
REM checks (parity with upstream debugpy#1856).
set CFLAGS=/nologo /O2 /LD /W3 /DWIN32 /D_WINDOWS /guard:cf
set LIBS=kernel32.lib psapi.lib
set LDFLAGS=/link /guard:cf /DYNAMICBASE

if "%ARCH%"=="all" goto build_all
if "%ARCH%"=="x64" goto build_x64
if "%ARCH%"=="x86" goto build_x86
if "%ARCH%"=="arm64" goto build_arm64
echo Unknown architecture: %ARCH%
exit /b 1

:build_all

:build_x64
echo.
echo --- Building x64 (attach_amd64.dll) ---
cl %CFLAGS% /DBITS_64 "%SRC_DIR%attach.c" %LIBS% /Fe:"%OUT_DIR%\attach_amd64.dll" /Fo:"%OUT_DIR%\attach_amd64.obj" %LDFLAGS%
if errorlevel 1 (
    echo ERROR: x64 build failed
    exit /b 1
) else (
    echo OK: attach_amd64.dll
    del /q "%OUT_DIR%\attach_amd64.obj" 2>nul
    del /q "%OUT_DIR%\attach_amd64.exp" 2>nul
    del /q "%OUT_DIR%\attach_amd64.lib" 2>nul
)
if not "%ARCH%"=="all" goto done

:build_x86
echo.
echo --- Building x86 (attach_x86.dll) ---
cl %CFLAGS% /DBITS_32 "%SRC_DIR%attach.c" %LIBS% /Fe:"%OUT_DIR%\attach_x86.dll" /Fo:"%OUT_DIR%\attach_x86.obj" %LDFLAGS%
if errorlevel 1 (
    echo ERROR: x86 build failed
    exit /b 1
) else (
    echo OK: attach_x86.dll
    del /q "%OUT_DIR%\attach_x86.obj" 2>nul
    del /q "%OUT_DIR%\attach_x86.exp" 2>nul
    del /q "%OUT_DIR%\attach_x86.lib" 2>nul
)
if not "%ARCH%"=="all" goto done

:build_arm64
echo.
echo --- Building ARM64 (attach_arm64.dll) ---
cl %CFLAGS% /DBITS_ARM64 "%SRC_DIR%attach.c" %LIBS% /Fe:"%OUT_DIR%\attach_arm64.dll" /Fo:"%OUT_DIR%\attach_arm64.obj" %LDFLAGS%
if errorlevel 1 (
    echo ERROR: ARM64 build failed
    exit /b 1
) else (
    echo OK: attach_arm64.dll
    del /q "%OUT_DIR%\attach_arm64.obj" 2>nul
    del /q "%OUT_DIR%\attach_arm64.exp" 2>nul
    del /q "%OUT_DIR%\attach_arm64.lib" 2>nul
)

:done
echo.
echo Build complete. DLLs in: %OUT_DIR%
dir /b "%OUT_DIR%\*.dll" 2>nul
endlocal
