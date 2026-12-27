"""Build the scoped stage and an offline page with its reviewed, fixed host."""
import base64
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def once(s,a,b):
    if s.count(a)!=1:raise ValueError('unexpected bundling marker '+a)
    return s.replace(a,b)

def build(batch=False,cache=False):
    wasm=HERE/('loom-math.wasm' if cache else 'loom-batch.wasm' if batch else 'loom.wasm')
    subprocess.run([sys.executable,ROOT/'cicada.py','wasm',HERE/'loom.cicada','--web-stage-batch' if batch else '--web-stage',*(['--web-cache-math'] if cache else []),'--ui-prelude',
                    '--export','init','--export','event','--export','frame','-o',wasm],check=True)
    def host(name):return (ROOT/'web'/name).read_text(encoding='utf-8')
    # Only the primitive factory is used, not the separate legacy mount.
    canvas=host('cicada-canvas.mjs').split('/** Frame contract:',1)[0].replace('export function canvasImports','function canvasImports')
    stage=once(host('cicada-stage.mjs'),"import {canvasImports} from './cicada-canvas.mjs';",
               'const canvasImports=(()=>{'+canvas+'\nreturn canvasImports;})();').replace('export function openStage','function openStage')
    ui=once(host('cicada-ui.mjs'),"const {openStage}=await import('./cicada-stage.mjs');",
            'const openStage=(()=>{'+stage+'\nreturn openStage;})();')
    if batch:
        packet=host('cicada-stage-batch.mjs').replace('export function openDrawPacket','function openDrawPacket')
        ui=once(ui,"const {openDrawPacket}=await import('./cicada-stage-batch.mjs');",
                'const openDrawPacket=(()=>{'+packet+'\nreturn openDrawPacket;})();')
    if '</script' in ui.lower():raise ValueError('HTML script delimiter in host')
    page=(HERE/'index.html').read_text(encoding='utf-8')
    page=once(page,'import {mountUI} from "../../web/cicada-ui.mjs";',ui)
    page=once(page,'const moduleSource = "./loom.wasm";','const moduleSource = Uint8Array.from(atob("'+
              base64.b64encode(wasm.read_bytes()).decode('ascii')+'"),c=>c.charCodeAt(0));')
    (HERE/('math.html' if cache else 'batch.html' if batch else 'standalone.html')).write_bytes(page.encode('utf-8'))

if __name__=='__main__':
    build();build(batch=True);build(batch=True,cache=True)
