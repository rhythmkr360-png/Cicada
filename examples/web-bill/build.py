"""Rebuild the modular Wasm app and its deterministic standalone page."""
import base64
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def main():
    wasm=HERE/'split.wasm'
    subprocess.run([sys.executable,ROOT/'cicada.py','wasm',HERE/'split.cicada',
                    '--web-ui','--ui-prelude','--export','init','--export','event','-o',wasm],check=True)
    page=(HERE/'index.html').read_text(encoding='utf-8')
    host=(ROOT/'web/cicada-ui.mjs').read_text(encoding='utf-8')
    imp='import {mountUI} from "../../web/cicada-ui.mjs";'
    src='const moduleSource = "./split.wasm";'
    if page.count(imp)!=1 or page.count(src)!=1 or '</script' in host.lower():
        raise ValueError('standalone UI markers changed')
    encoded=base64.b64encode(wasm.read_bytes()).decode('ascii')
    page=page.replace(imp,host).replace(src,'const moduleSource = Uint8Array.from(atob("'+encoded+'"),c=>c.charCodeAt(0));')
    (HERE/'standalone.html').write_bytes(page.encode('utf-8'))

if __name__=='__main__':main()
