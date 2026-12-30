"""Build the existing sensor calibration kernel as a compact pass."""
from pathlib import Path
import subprocess
import sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'web'))
from bundle_pass import inline_pass

def main():
    wasm=HERE/'sensor.wasm'
    subprocess.run([sys.executable,ROOT/'cicada.py','wasm',ROOT/'benchmarks/web-ranges/signal.cicada',
                    '--web-compact','--web-layout','condition=f64,u32','--web-opt-ranges','--export','condition','-o',wasm],check=True)
    html=inline_pass((HERE/'index.html').read_text(encoding='utf-8'),ROOT,wasm)
    (HERE/'standalone.html').write_bytes(html.encode())
if __name__=='__main__':main()
