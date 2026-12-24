@echo off
cd /d "%~dp0"
echo Running the native microbenchmark suite...
py -3 benchmark-suite.py
echo For the Niral/Rust/C 3D comparison, open x64 WSL2 at this checkout.
echo With Python, GCC and rustc installed there, run:
echo   python3 benchmarks/3d/bench_scene.py
pause
