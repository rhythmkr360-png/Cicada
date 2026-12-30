"""Inline a checked compact pass and local Wasm into one offline HTML module."""
import base64
def inline_pass(html,root,wasm):
    def once(s,old,new):
        if s.count(old)!=1 or '</script' in new.lower():raise ValueError('Invalid pass bundle marker')
        return s.replace(old,new)
    adapter=(root/'web/cicada-pass.mjs').read_text(encoding='utf-8')
    adapter=once(adapter,"import {openCompactArrays} from './cicada-compact.mjs';",(root/'web/cicada-compact.mjs').read_text(encoding='utf-8'))
    html=once(html,'import {openBufferPass} from "../../web/cicada-pass.mjs";',adapter)
    b64=base64.b64encode(wasm.read_bytes()).decode('ascii')
    return once(html,'const kernelSource="./'+wasm.name+'";','const kernelSource=Uint8Array.from(atob("'+b64+'"),c=>c.charCodeAt(0));')
