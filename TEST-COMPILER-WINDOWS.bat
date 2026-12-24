@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3 is required to run the compiler.
  pause
  exit /b 1
)
py -3 cicada.py test examples\demo.nb
echo.
echo Process exit code: %errorlevel%
pause
