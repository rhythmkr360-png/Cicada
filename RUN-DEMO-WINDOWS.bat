@echo off
cd /d "%~dp0"
echo Running the Cicada native Windows x64 demo...
echo Expected output: 42, 5050, 6, 144, 3
py -3 cicada.py run examples\demo.nr
echo Process exit code: %errorlevel%
pause
