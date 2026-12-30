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
    j=once(script,'import {openBufferPass} from "../../web/cicada-pass.mjs";','import {reference} from "./reference.mjs";')
    j=once(j,'const kernelSource="./scopes.wasm";\n','')
    j=once(j,'generation=0,pass,counts','generation=0,pixels,counts')
    j=once(j,'last=null,available=0','last=null,inputFresh=false,available=0')
    j=once(j,'last={source,w,h,ev};available=0;','last={source,w,h,ev};inputFresh=false;available=0;')
    start=j.index('    if((available&mode)!==mode){')
    end=j.index('    plot(counts',start)
    j=once(j,j[start:end],"""    if(!counts||counts.length!==(cols+1)*256)counts=new Uint32Array((cols+1)*256);
    if(!inputFresh){
      const rgba=ctx.getImageData(0,0,w,h).data;
      pixels=rgba;inputFresh=true;
    }
    if((available&mode)!==mode){
      if(reference(pixels,counts,w,h,cols,mode)!==w*h)throw Error('Unexpected buffer shape.');
      available=mode;
    }
""")
    j=once(j,"window.addEventListener('pagehide',e=>{if(!e.persisted)pass?.close();});\n",'')
    j=once(j,"pass=await openBufferPass(kernelSource,'scope',['u8'],['u32']);",'')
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
    adapter=(ROOT/'web/cicada-pass.mjs').read_text()
    # File sums use independent encodes, not an invented concatenation boundary.
    print(json.dumps({'encoding':'o200k_base','method':'File-token sums including all authored comments; browser logic excludes shared host and HTML/CSS. Shared view counted once per version in cold sum. Build scripts and artifacts excluded.',
       'kernel':{'cicada':n(s),'js':n(ref)},'pageScript':{'cicadaHostGlueAndCommonUI':n(c),'jsAndCommonUI':n(j)},
       'logic':{'cicada':n(c)+n(s),'js':n(j)+n(ref)},'fullPageAndKernel':{'cicada':n(p)+n(s),'js':n(pj)+n(ref)},
       'shared':{'viewBoth':n(view),'compactHostCicada':n(bridge),'passAdapter':n(adapter)},'coldFullSources':{'cicada':n(p)+n(s)+n(view)+n(bridge)+n(adapter),'js':n(pj)+n(ref)+n(view)},
       'wasmBytes':(DEMO/'scopes.wasm').stat().st_size,'offlineBytes':(DEMO/'standalone.html').stat().st_size,'matchedJSOfflineBytes':len(off.encode())},indent=2))
if __name__=='__main__':main()
