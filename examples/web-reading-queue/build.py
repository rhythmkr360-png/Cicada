"""Compile the app and inline its fixed, trust-reviewed hosts for offline use."""
import base64
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def once(text,old,new):
    if text.count(old)!=1:raise ValueError('unexpected standalone marker: '+old)
    return text.replace(old,new)

def build():
    wasm=HERE/'queue.wasm'
    subprocess.run([sys.executable,ROOT/'cicada.py','wasm',ROOT/'web-reading-queue.nproj',
                    '--web-ui','--web-compact','--web-layout','init=u8,u8,u8,u32,u8',
                    '--web-opt-ranges','--export','init','--export','event','-o',wasm],check=True)
    page=(HERE/'index.html').read_text(encoding='utf-8')
    def host(name):return (ROOT/'web'/name).read_text(encoding='utf-8')
    def bundle(text,fn):
        text=once(text,'export async function '+fn,'async function '+fn)
        return 'const '+fn+' = (()=>{\n'+text+'\nreturn '+fn+';\n})();'
    compact=bundle(host('cicada-compact.mjs'),'openCompactArrays')
    buffers=bundle(once(host('cicada-ui-buffers.mjs'),"import {openCompactArrays} from './cicada-compact.mjs';",compact),'openUIBuffers')
    ui=once(host('cicada-ui.mjs'),"const {openUIBuffers}=await import('./cicada-ui-buffers.mjs');",buffers)
    lists=once(host('cicada-ui-lists.mjs'),'export function openUILists','function openUILists')
    ui=once(ui,"const {openUILists}=await import('./cicada-ui-lists.mjs');",lists)
    for symbol in ('mountUI','prepareUIModule'):
        ui=once(ui,'export async function '+symbol,'async function '+symbol)
    ui='const {mountUI,prepareUIModule} = (()=>{\n'+ui+'\nreturn {mountUI,prepareUIModule};\n})();'
    if '</script' in ui.lower():raise ValueError('host contains HTML script delimiter')
    encoded=base64.b64encode(wasm.read_bytes()).decode('ascii')
    page=once(page,'import {mountUI} from "../../web/cicada-ui.mjs";',ui)
    page=once(page,'const moduleSource = "./queue.wasm";','const moduleSource = Uint8Array.from(atob("'+encoded+'"),c=>c.charCodeAt(0));')
    (HERE/'standalone.html').write_bytes(page.encode('utf-8'))

if __name__=='__main__':build()
