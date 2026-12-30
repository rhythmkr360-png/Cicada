"""Build the checked scope module and a deterministic offline page."""
from pathlib import Path
import subprocess
import sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'web'))
from bundle_pass import inline_pass

def main():
    wasm=HERE/'scopes.wasm'
    subprocess.run([sys.executable, ROOT/'cicada.py', 'wasm', HERE/'scopes.cicada',
                    '--web-compact','--web-layout','scope=u8,u32','--web-opt-ranges',
                    '--web-opt-updates','--export','scope','-o',wasm],check=True)
    html=inline_pass((HERE/'index.html').read_text(encoding='utf-8'),ROOT,wasm)
    marker='import {latestFrame,makePlots} from "./view.mjs";'
    view=(HERE/'view.mjs').read_text(encoding='utf-8')
    if html.count(marker)!=1 or '</script' in view.lower():raise ValueError('Invalid view marker')
    (HERE/'standalone.html').write_bytes(html.replace(marker,view).encode())
if __name__=='__main__':main()
