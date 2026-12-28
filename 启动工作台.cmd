@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    uv venv --python 3.12 .venv
    if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" ops\local.py start
if errorlevel 1 goto :failed
popd
exit /b 0
:failed
popd
pause
exit /b 1
