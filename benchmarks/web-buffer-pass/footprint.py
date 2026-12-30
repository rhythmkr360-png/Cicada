"""Count authored source for both applications and generate executable comparison pages."""
import base64
import importlib.util
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1].parent
HERE=Path(__file__).resolve().parent
def read(p):return (ROOT/p).read_text(encoding='utf-8')
def once(s,old,new):
    if s.count(old)!=1:raise ValueError('changed source boundary: '+old)
    return s.replace(old,new)
def script(s):return s.split('<script type="module">')[1].split('</script>')[0]
def photo_sources():
    spec=importlib.util.spec_from_file_location('photo_sizes',ROOT/'benchmarks/web-photo-scopes/footprint.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.sources()
def sensor_pages():
    demo=ROOT/'examples/web-sensor-pass';p=read('examples/web-sensor-pass/index.html')
    begin=p.index('let trace,pass;');end=p.index('function series',begin)
    header='import {openBufferPass} from "../../web/cicada-pass.mjs";'
    close="window.addEventListener('pagehide',e=>{if(!e.persisted)pass?.close();});"
    init="pass=await openBufferPass(kernelSource,'condition',['f64'],['u32']);"
    module='const kernelSource="./sensor.wasm";'
    manual=once(p,p[begin:end],"""let trace,runtime,input,output,previous,values;
function measure(src,gain,offset){
  if(!input||input.length!==src.length){
    input?.close();output?.close();input=runtime.allocate('D',src.length,'f64');
    output=runtime.allocate('I',src.length,'u32');values=new Uint32Array(src.length);
  }
  if(src!==previous){input.write(src);previous=src;}
  const total=runtime.run('condition',input,output,gain,offset);
  return [total,output.readInto(values)];
}
""")
    old='import {openCompactArrays} from "../../web/cicada-compact.mjs";'
    manual=once(once(once(manual,header,old),init,'runtime=await openCompactArrays(kernelSource);'),
                close,"window.addEventListener('pagehide',e=>{if(!e.persisted){input?.close();output?.close();}});")
    ref="""let trace,values;
function measure(src,gain,offset){
  if(values?.length!==src.length)values=new Uint32Array(src.length);
  let total=0;
  for(let i=0;i<src.length;i++){
    const v=Math.floor(Math.max(0,Math.min(65535,src[i]*gain+offset))+.5);
    values[i]=v;total+=v;
  }
  return [total,values];
}
"""
    js=once(once(once(once(once(p,p[begin:end],ref),header+'\n',''),module+'\n',''),close+'\n',''),'  '+init+'\n','')
    b64=base64.b64encode((demo/'sensor.wasm').read_bytes()).decode('ascii')
    old_offline=once(once(manual,old,read('web/cicada-compact.mjs')),module,'const kernelSource=Uint8Array.from(atob("'+b64+'"),c=>c.charCodeAt(0));')
    return p,manual,js,old_offline
def main():
    p,m,j,mo=sensor_pages()
    if sys.argv[1:]==['--html','sensor-js']:print(j,end='');return
    if sys.argv[1:]==['--html','sensor-manual']:print(mo,end='');return
    if sys.argv[1:]:raise SystemExit('Use --html sensor-js or --html sensor-manual, or no arguments for footprint')
    import tiktoken
    enc=tiktoken.get_encoding('o200k_base');n=lambda s:len(enc.encode(s))
    photo,c,jp,jc,k,ref,view,bridge,js_off=photo_sources()
    adapter=read('web/cicada-pass.mjs');shared=n(adapter)+n(bridge)
    signal=read('benchmarks/web-ranges/signal.cicada');active=signal.split('# Integer neighbor average:')[0]
    orig=json.loads(read('benchmarks/web-photo-scopes/footprint.json'))
    def set_(a,b,c):return dict(manualWasm=a,bufferPass=b,js=c)
    def size(p):return (ROOT/p).stat().st_size
    photo_sizes={'appLogic':set_(orig['logic']['cicada'],n(k)+n(c),n(ref)+n(jc)),
      'browserScript':set_(orig['pageScript']['cicadaHostGlueAndCommonUI'],n(c),n(jc)),
      'fullPageAndKernel':set_(orig['fullPageAndKernel']['cicada'],n(photo)+n(k),n(jp)+n(ref)),
      'coldFullSource':set_(orig['coldFullSources']['cicada'],n(photo)+n(k)+shared+n(view),n(jp)+n(ref)+n(view)),
      'offlineBytes':set_(orig['offlineBytes'],size('examples/web-photo-scopes/standalone.html'),len(js_off.encode())),
      'wasmBytes':size('examples/web-photo-scopes/scopes.wasm')}
    sensor_sizes={'appLogic':set_(n(script(m))+n(active),n(script(p))+n(active),n(script(j))),
      'browserScript':set_(n(script(m)),n(script(p)),n(script(j))),
      'fullPageAndKernel':set_(n(m)+n(active),n(p)+n(active),n(j)),
      'coldFullSource':set_(n(m)+n(signal)+n(bridge),n(p)+n(signal)+shared,n(j)),
      'offlineBytes':set_(len(mo.encode()),size('examples/web-sensor-pass/standalone.html'),len(j.encode())),
      'wasmBytes':size('examples/web-sensor-pass/sensor.wasm'),
      'activeCicadaKernel':n(active),'fullExistingCicadaInputFile':n(signal)}
    both={k:photo_sizes['coldFullSource'][k]+sensor_sizes['coldFullSource'][k]-dup for k,dup in [('manualWasm',n(bridge)),('bufferPass',shared),('js',0)]}
    print(json.dumps(dict(encoding='o200k_base',method='Exact authored source file sums incl. comments. App logic = browser module script + active kernel. Sensor JS kernel is inline in its browser script; Cicada uses existing condition/calibrate definitions. Cold includes entire kernel input file (including unused average) and shared dependencies. Build scripts/generated files excluded. Offline bytes shown separately. Photo manual baseline from 233126b50ad4ecf643c619b8aa22226882cce2df; corresponding plain JS twin unchanged.',
      sharedTokens=dict(compact=n(bridge),adapter=n(adapter),photoView=n(view)),photo=photo_sizes,sensor=sensor_sizes,twoAppsColdSharedCountedOnce=both),indent=2))
if __name__=='__main__':main()
