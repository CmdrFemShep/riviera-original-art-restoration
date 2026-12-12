@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto folder_error
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 goto run_py
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 goto run_python
echo Python 3.10 or newer is required.
echo Install Python from https://www.python.org/downloads/windows/
echo Then double-click Install.cmd again.
set "RESULT=1"
goto finished
:folder_error
echo Could not open the installer folder. Extract the complete download first.
set "RESULT=1"
goto finished
:run_py
py -3 "%~dp0installer.py" install %*
set "RESULT=%ERRORLEVEL%"
goto finished
:run_python
python "%~dp0installer.py" install %*
set "RESULT=%ERRORLEVEL%"
:finished
echo.
pause
exit /b %RESULT%
