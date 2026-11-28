@echo off
setlocal
cd /d "%~dp0"
title ZoneSense
if exist ".venv-win\Scripts\python.exe" goto localenv
if exist ".venv\Scripts\python.exe" goto oldenv
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" goto python312
if exist "%USERPROFILE%\AppData\Local\Programs\Python\Python312\python.exe" goto userpython312
where py.exe >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; assert sys.version_info >= (3, 11)" >nul 2>nul
    if not errorlevel 1 goto pylauncher
)
for /f "delims=" %%P in ('where python.exe 2^>nul ^| findstr /i /v "WindowsApps"') do (
    "%%P" -c "import sys; assert sys.version_info >= (3, 11)" >nul 2>nul
    if not errorlevel 1 (
        "%%P" start_zonesense.py %*
        goto complete
    )
)
echo Python 3.11 or newer is required to launch ZoneSense.
echo Install Python 3.12 from python.org and run this file again.
pause
exit /b 1

:localenv
".venv-win\Scripts\python.exe" start_zonesense.py %*
goto complete
:oldenv
".venv\Scripts\python.exe" start_zonesense.py %*
goto complete
:python312
"%LocalAppData%\Programs\Python\Python312\python.exe" start_zonesense.py %*
goto complete
:userpython312
"%USERPROFILE%\AppData\Local\Programs\Python\Python312\python.exe" start_zonesense.py %*
goto complete
:pylauncher
py -3 start_zonesense.py %*
goto complete
:complete
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
