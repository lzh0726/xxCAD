@echo off
setlocal
pushd "%~dp0" || exit /b 1
".venv\Scripts\python.exe" ops\local.py stop
if errorlevel 1 (
    popd
    pause
    exit /b 1
)
popd
