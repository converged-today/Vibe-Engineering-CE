@echo off
setlocal
cd /d "%~dp0"
where uv.exe >nul 2>&1
if errorlevel 1 (
    if not exist "..\ve-tools\uv\uv.exe" (
        echo Please install uv and Node.js 24+, then reopen VibeEngineering.cmd.
        pause
        exit /b 1
    )
    set "PATH=%CD%\..\ve-tools\uv;%PATH%"
)
if not defined UV_PYTHON if exist "..\ve-tools\python-nuget\tools\python.exe" set "UV_PYTHON=%CD%\..\ve-tools\python-nuget\tools\python.exe"
uv.exe run --locked python -I -B scripts\launch_desktop.py %*
if errorlevel 1 (
    pause
    exit /b 1
)
