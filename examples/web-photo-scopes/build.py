"""Build the checked scope module and a deterministic offline page."""
import base64
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
def main():
    wasm = HERE / 'scopes.wasm'
    subprocess.run([sys.executable, ROOT/'cicada.py', 'wasm', HERE/'scopes.cicada',
                    '--web-compact','--web-layout','scope=u8,u32','--web-opt-ranges',
                    '--web-opt-updates','--export','scope','-o',wasm],check=True)
    html = (HERE/'index.html').read_text()
    encoded = base64.b64encode(wasm.read_bytes()).decode('ascii')
    for a,b in [('import {openCompactArrays} from "../../web/cicada-compact.mjs";',(ROOT/'web/cicada-compact.mjs').read_text()),
                ('import {latestFrame,makePlots} from "./view.mjs";',(HERE/'view.mjs').read_text()),
                ('const kernelSource="./scopes.wasm";','const kernelSource=Uint8Array.from(atob("'+encoded+'"),c=>c.charCodeAt(0));')]:
        if html.count(a)!=1 or '</script' in b.lower():raise ValueError('Invalid offline build marker')
        html=html.replace(a,b)
    (HERE/'standalone.html').write_bytes(html.encode())
if __name__=='__main__':main()
