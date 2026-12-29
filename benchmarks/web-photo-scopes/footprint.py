"""Generate the matched JS demo in memory and compare exact source tokens.

Counts authored source, not tokens billed to an AI or a model's edit accuracy.
Use --html to emit the equivalent offline JavaScript page for entry checks.
"""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1].parent
DEMO=ROOT/'examples/web-photo-scopes'
HERE=Path(__file__).resolve().parent

def once(s,old,new):
    if s.count(old)!=1:raise ValueError('Changed source marker: '+old)
    return s.replace(old,new)
def sources():
    page=(DEMO/'index.html').read_text()
    script=page.split('<script type="module">')[1].split('</script>')[0]
    j=once(script,'import {openCompactArrays} from "../../web/cicada-compact.mjs";','import {reference} from "./reference.mjs";')
    j=once(j,'const kernelSource="./scopes.wasm";\n','')
    j=once(j,'app,pixels,bins,counts','pixels,counts')
    j=once(j,"if(!pixels||pixels.length!==w*h*4||!counts||counts.length!==(cols+1)*256){\n      pixels?.close();bins?.close();pixels=app.allocate('I',w*h*4,'u8');bins=app.allocate('I',(cols+1)*256,'u32');counts=new Uint32Array(bins.length);\n    }",
            "if(!counts||counts.length!==(cols+1)*256)counts=new Uint32Array((cols+1)*256);")
    j=once(j,'pixels.write(new Uint8Array(rgba.buffer,rgba.byteOffset,rgba.byteLength));','pixels=rgba;')
    j=once(j,"app.run('scope',pixels,bins,BigInt(w),BigInt(h),BigInt(cols),BigInt(mode))!==BigInt(w*h)","reference(pixels,counts,w,h,cols,mode)!==w*h")
    j=once(j,'bins.readInto(counts);available=mode;','available=mode;')
    j=once(j,'app=await openCompactArrays(kernelSource);','')
    js=once(page,script,j)
    reference=(HERE/'reference.mjs').read_text()
    common=(DEMO/'view.mjs').read_text()
    bridge=(ROOT/'web/cicada-compact.mjs').read_text()
    src=(DEMO/'scopes.cicada').read_text()
    offline=once(once(js,'import {reference} from "./reference.mjs";',reference),
                 'import {latestFrame,makePlots} from "./view.mjs";',common)
    return page,script,js,j,src,reference,common,bridge,offline
def main():
    p,c,pj,j,s,ref,view,bridge,off=sources()
    if '--html' in sys.argv:print(off,end='');return
    import tiktoken
    t=tiktoken.get_encoding('o200k_base')
    n=lambda v:len(t.encode(v))
    # File sums use independent encodes, not an invented concatenation boundary.
    print(json.dumps({'encoding':'o200k_base','method':'File-token sums including all authored comments; browser logic excludes shared host and HTML/CSS. Shared view counted once per version in cold sum. Build scripts and artifacts excluded.',
       'kernel':{'cicada':n(s),'js':n(ref)},'pageScript':{'cicadaHostGlueAndCommonUI':n(c),'jsAndCommonUI':n(j)},
       'logic':{'cicada':n(c)+n(s),'js':n(j)+n(ref)},'fullPageAndKernel':{'cicada':n(p)+n(s),'js':n(pj)+n(ref)},
       'shared':{'viewBoth':n(view),'compactHostCicada':n(bridge)},'coldFullSources':{'cicada':n(p)+n(s)+n(view)+n(bridge),'js':n(pj)+n(ref)+n(view)},
       'wasmBytes':(DEMO/'scopes.wasm').stat().st_size,'offlineBytes':(DEMO/'standalone.html').stat().st_size,'matchedJSOfflineBytes':len(off.encode())},indent=2))
if __name__=='__main__':main()
