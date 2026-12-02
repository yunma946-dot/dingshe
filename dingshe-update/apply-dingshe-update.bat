@echo off
chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
where py >nul 2>&1
if errorlevel 1 (
    python "%~dp0update_dingshe.py" %*
) else (
    py -3 "%~dp0update_dingshe.py" %*
)
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
