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
                    '--web-compact','--web-layout','grade=u8,u8,u32','--export','grade','-o',wasm],check=True)
    # One authored UI for both benchmark variants. Only the host storage
    # and label differ; keep the generated modular and offline files.
    html=(HERE.parent/'web-photo'/'index.html').read_text(encoding='utf-8')
    for old,new,count in [
        ('openWebArrays','openCompactArrays',2),
        ('cicada-arrays.mjs','cicada-compact.mjs',1),
        ('new BigInt64Array(32)','new Uint32Array(32)',1),
        ("app.allocate('D',n*3)","app.allocate('I',n*3,'u8')",2),
        ("app.allocate('I',32)","app.allocate('I',32,'u32')",1),
        ('new Float64Array(n*3)','new Uint8Array(n*3)',2),
        ('Browser experiment 02','Compact web kernel',1),
    ]:
        if html.count(old)!=count:raise ValueError('compact UI source marker changed: '+old)
        html=html.replace(old,new)
    (HERE/'index.html').write_bytes(html.encode('utf-8'))
    bridge=(ROOT/'web/cicada-compact.mjs').read_text(encoding='utf-8')
    host='import {openCompactArrays} from "../../web/cicada-compact.mjs";'
    source='const kernelSource = "./grade.wasm";'
    if html.count(host)!=1 or html.count(source)!=1 or '</script' in bridge.lower():
        raise ValueError('offline template markers changed')
    encoded=base64.b64encode(wasm.read_bytes()).decode('ascii')
    html=html.replace(host,bridge).replace(source,
        'const kernelSource = Uint8Array.from(atob("'+encoded+'"),c=>c.charCodeAt(0));')
    (HERE/'standalone.html').write_bytes(html.encode('utf-8'))
if __name__=='__main__':main()
