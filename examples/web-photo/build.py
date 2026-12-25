"""Build the development Wasm and deterministic, offline photo lab; no JS compiler."""
import base64
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def main():
    wasm=HERE/'grade.wasm'
    subprocess.run([sys.executable,ROOT/'cicada.py','wasm',HERE/'grade.cicada',
                    '--web-arrays','--export','grade','-o',wasm],check=True)
    html=(HERE/'index.html').read_text(encoding='utf-8')
    bridge=(ROOT/'web/cicada-arrays.mjs').read_text(encoding='utf-8')
    host='import {openWebArrays} from "../../web/cicada-arrays.mjs";'
    source='const kernelSource = "./grade.wasm";'
    if html.count(host)!=1 or html.count(source)!=1 or '</script' in bridge.lower():
        raise ValueError('offline template markers changed')
    encoded=base64.b64encode(wasm.read_bytes()).decode('ascii')
    html=html.replace(host,bridge).replace(source,
        'const kernelSource = Uint8Array.from(atob("'+encoded+'"),c=>c.charCodeAt(0));')
    (HERE/'standalone.html').write_bytes(html.encode('utf-8'))
if __name__=='__main__':main()
