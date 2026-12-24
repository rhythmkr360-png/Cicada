"""Rebuild the Wasm module and a standalone, offline-openable animation page."""
import base64
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def main():
    wasm=HERE/'orbits.wasm'
    subprocess.run([sys.executable,ROOT/'cicada.py','wasm',HERE/'orbits.cicada',
                    '--browser','--export','frame','--export','ease','-o',wasm],check=True)
    html=(HERE/'index.html').read_text()
    bridge=(ROOT/'web/cicada-canvas.mjs').read_text()
    # The same authored host and page, not a second implementation. The
    # generated edition inlines its module and takes Wasm bytes directly,
    # so file:// works without a server, fetch, or external libraries.
    import_line='import {mountCanvas} from "../../web/cicada-canvas.mjs";'
    load='document.querySelector("#canvas"), "./orbits.wasm"'
    if html.count(import_line)!=1 or html.count(load)!=1 or '</script' in bridge.lower():
        raise ValueError('standalone template markers changed')
    data=base64.b64encode(wasm.read_bytes()).decode('ascii')
    html=html.replace(import_line,bridge+'\nconst wasmBytes = Uint8Array.from(atob("'+data+'"), c => c.charCodeAt(0));')
    html=html.replace(load,'document.querySelector("#canvas"), wasmBytes')
    (HERE/'standalone.html').write_text(html)
if __name__=='__main__':main()
