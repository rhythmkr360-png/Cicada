/** Real Chromium comparison for opt-in WebAssembly range optimizations.
 * Run CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-ranges/verify-browser.cjs
 * Set CICADA_RECEIPT to save the complete randomized paired timings.
 */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),
      http=require('node:http'),os=require('node:os'),cp=require('node:child_process'),
      {pathToFileURL}=require('node:url'),crypto=require('node:crypto'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),demo=path.join(root,'examples/web-photo-compact'),
  workdir=fs.mkdtempSync(path.join(os.tmpdir(),'cicada-web-ranges-'));
const bytes=f=>fs.readFileSync(f),sha=b=>crypto.createHash('sha256').update(b).digest('hex');
function compile(file,flags,mode,name){
 const out=path.join(workdir,name+'.wasm');
 cp.execFileSync(process.env.PYTHON||'python3',[path.join(root,'cicada.py'),'wasm',file,'--web-compact',...flags,
   ...(mode?['--web-opt-ranges']:[]),'-o',out]);
 return bytes(out);
}
const photo=path.join(demo,'grade.cicada'),signal=path.join(__dirname,'signal.cicada'),
  photoFlags=['--export','grade','--web-layout','grade=u8,u8,u32'],
  signalFlags=['--export','condition','--export','average','--web-layout','condition=f64,u32','--web-layout','average=u8,u8'];
const p0=compile(photo,photoFlags,false,'photo-base'),p1=compile(photo,photoFlags,true,'photo-fast'),
      s0=compile(signal,signalFlags,false,'signal-base'),s1=compile(signal,signalFlags,true,'signal-fast');
assert(p0.equals(bytes(path.join(demo,'grade.wasm'))));
const checked=bytes(path.join(demo,'standalone.html')).toString('utf8'),b64=p0.toString('base64');
assert.equal(checked.split(b64).length,2);
const standalone=path.join(workdir,'standalone.html');fs.writeFileSync(standalone,checked.replace(b64,p1.toString('base64')));
const routes=new Map([
 ['/examples/web-photo-compact/',[bytes(path.join(demo,'index.html')),'text/html']],
 ['/examples/web-photo-compact/grade.wasm',[p1,'application/wasm']],
 ['/web/cicada-compact.mjs',[bytes(path.join(root,'web/cicada-compact.mjs')),'text/javascript']],
 ['/photo-base.wasm',[p0,'application/wasm']],['/signal-base.wasm',[s0,'application/wasm']],['/signal-fast.wasm',[s1,'application/wasm']],
]);
const server=http.createServer((req,res)=>{
 const r=routes.get(req.url);if(!r){res.writeHead(404);res.end();return;}
 res.writeHead(200,{'Content-Type':r[1],'Cache-Control':'no-store'});res.end(r[0]);
});
async function inspect(browser,mode,url,mobile){
 const p=await browser.newPage(mobile?{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}:
   {viewport:{width:1120,height:820}}),errors=[],network=[];
 try{
  p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/*',r=>{let u=r.request().url();if(u.startsWith('file:')||u.startsWith('blob:')||u.startsWith('data:'))return r.continue();
   network.push(u);return u.startsWith('http://127.0.0.1:'+server.address().port+'/')?r.continue():r.abort();});
  await p.goto(url);await p.waitForFunction(()=>!document.querySelector('#controls').disabled,{},{timeout:12000});
  const start=await p.evaluate(()=>{
   const c=document.querySelector('#image'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
   window.pixelBaseline=d;return {width:c.width,height:c.height,noOverflow:document.documentElement.scrollWidth<=innerWidth};
  });
  assert(start.noOverflow);assert.equal(start.width*start.height,92160);
  const slider=p.locator('#ev'),box=await slider.boundingBox();
  if(mobile)await p.touchscreen.tap(box.x+box.width*.65,box.y+box.height/2);else await p.mouse.click(box.x+box.width*.65,box.y+box.height/2);
  const contrast=p.locator('#contrast');await contrast.focus();await contrast.press('ArrowRight');
  function compare(){
   const c=document.querySelector('#image'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data,
         ev=Number(document.querySelector('#ev').value),ct=Number(document.querySelector('#contrast').value)/100,
         before=document.querySelector('#before').getAttribute('aria-pressed')==='true',hist=new Uint32Array(32);
   let changed=0;
   for(let j=0;j<d.length;j+=4){for(let k=0;k<3;k++){
    const x=pixelBaseline[j+k],q=before?x:Math.floor(Math.max(0,Math.min(255,(x*2**ev-127.5)*ct+127.5))+.5);
    if(d[j+k]!==q)throw new Error('Pixel mismatch at '+(j+k));changed+=Number(d[j+k]!==x);
   }hist[Math.floor((54*d[j]+183*d[j+1]+19*d[j+2])/2048)]++;}
   const can=document.querySelector('#hist'),hd=can.getContext('2d').getImageData(0,0,can.width,can.height).data,peak=Math.max(...hist);
   for(let j=0;j<32;j++){let h=0;for(let y=0;y<can.height;y++)if(hd[(y*can.width+j*10+4)*4+3]>=128)h++;
    if(Math.abs(h-hist[j]/peak*(can.height-4))>1)throw new Error('Histogram mismatch');}
   return {components:d.length/4*3,changed,ev,ct};
  }
  const edited=await p.evaluate(compare);assert(edited.changed>10000);
  if(process.env.CICADA_PREVIEW&&mobile&&mode==='offline')await p.screenshot({path:process.env.CICADA_PREVIEW,fullPage:true});
  await p.locator('#before').click();assert.equal((await p.evaluate(compare)).changed,0);
  await p.locator('#before').click();assert.deepEqual(await p.evaluate(compare),edited);
  await p.locator('#reset').click();assert.equal((await p.evaluate(compare)).changed,0);
  const png=await p.evaluate(()=>{const c=document.createElement('canvas');c.width=800;c.height=400;
    const ctx=c.getContext('2d');ctx.fillStyle='rgb(60,70,80)';ctx.fillRect(0,0,800,400);return c.toDataURL().split(',')[1];});
  await p.locator('#file').setInputFiles({name:'test-local.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')});
  await p.waitForFunction(()=>document.querySelector('#name').textContent==='test-local.png');
  const imported=await p.evaluate(()=>{const c=document.querySelector('#image');return {w:c.width,h:c.height,rgb:[...c.getContext('2d').getImageData(0,0,1,1).data]};});
  assert.deepEqual(imported,{w:512,h:256,rgb:[60,70,80,255]});
  assert.deepEqual(errors,[]);
  if(mode==='offline')assert.deepEqual(network,[]);
  else assert.deepEqual(network.map(s=>new URL(s).pathname).sort(),
      ['/examples/web-photo-compact/','/examples/web-photo-compact/grade.wasm','/web/cicada-compact.mjs'].sort());
  return {mode,mobile,start,edited,imported,unexpectedRequests:0};
 }finally{await p.close();}
}
async function benchmark(browser,url){
 const p=await browser.newPage({viewport:{width:1120,height:820}});
 try{
  await p.goto(url);await p.waitForFunction(()=>!document.querySelector('#controls').disabled);
  return await p.evaluate(async()=>{
   const {openCompactArrays}=await import('/web/cicada-compact.mjs');
   async function load(url){return WebAssembly.compile(await (await fetch(url)).arrayBuffer());}
   const modules={photoBase:await load('/photo-base.wasm'),photoFast:await load('./grade.wasm'),
      signalBase:await load('/signal-base.wasm'),signalFast:await load('/signal-fast.wasm')};
   const mstats={};
   for(const [key,m] of Object.entries(modules)){const meta=WebAssembly.Module.customSections(m,'cicada.web-ranges.v1');
     mstats[key]={imports:WebAssembly.Module.imports(m),optimizations:meta.length?JSON.parse(new TextDecoder().decode(meta[0])):null};}
   const apps={};for(const [key,m] of Object.entries(modules))apps[key]=await openCompactArrays(m);
   const pn=92160,ph=Uint8Array.from({length:pn*3},(_,j)=>(j*17+Math.floor(j/97)*11)%256),
      pout=new Uint8Array(ph.length),phist=new Uint32Array(32);
   function photoBuffers(app){const a=app.allocate('I',ph.length,'u8'),b=app.allocate('I',ph.length,'u8'),h=app.allocate('I',32,'u32');a.write(ph);
     return {app,a,b,h,out:new Uint8Array(ph.length),hist:new Uint32Array(32)};}
   const pa=photoBuffers(apps.photoBase),pb=photoBuffers(apps.photoFast);
   function pjs(g,c){
    const tone=x=>Math.floor(Math.max(0,Math.min(255,(x*g-127.5)*c+127.5))+.5);
    phist.fill(0);for(let j=0;j<ph.length;j+=3){const r=tone(ph[j]),g=tone(ph[j+1]),b=tone(ph[j+2]);
      pout[j]=r;pout[j+1]=g;pout[j+2]=b;phist[Math.floor((54*r+183*g+19*b)/2048)]++;}
   }
   const ps=(x,g,c)=>x.app.run('grade',x.a,x.b,x.h,g,c),
         transfer=(x,g,c)=>{x.a.write(ph);ps(x,g,c);x.b.readInto(x.out);x.h.readInto(x.hist);};
   const n=180000,readings=Float64Array.from({length:n},(_,j)=>(j*7919%70000)-30000+.25),sout=new Uint32Array(n),
      raw=Uint8Array.from({length:n+1},(_,j)=>(j*97+11)%256),avg=new Uint8Array(n);
   function signalBuffers(app){
    const a=app.allocate('D',n),b=app.allocate('I',n,'u32'),x=app.allocate('I',n+1,'u8'),y=app.allocate('I',n,'u8');
    a.write(readings);x.write(raw);return {app,a,b,x,y,values:new Uint32Array(n),averages:new Uint8Array(n),total:0n};
   }
   const sa=signalBuffers(apps.signalBase),sb=signalBuffers(apps.signalFast);
   let jtotal=0;
   function sjs(g,c){let total=0;for(let j=0;j<n;j++){const x=Math.floor(Math.max(0,Math.min(65535,readings[j]*g+c))+.5);sout[j]=x;total+=x;}jtotal=total;}
   function ss(x,g,c){x.total=x.app.run('condition',x.a,x.b,g,c);}
   function ajs(){for(let j=0;j<n;j++)avg[j]=Math.floor((raw[j]+raw[j+1])/2);}
   function as(x){x.app.run('average',x.x,x.y,BigInt(n));}
   let seed=0x63756365;
   const rng=()=>(seed=(Math.imul(seed,1664525)+1013904223)>>>0);
   const median=v=>{v.sort((a,b)=>a-b);return(v[(v.length-1)>>1]+v[v.length>>1])/2;};
   function run(jobs,check,inputs,batch,count=24){
    const names=Object.keys(jobs),rows=[];
    for(let i=0;i<20;i++)for(const k of names)jobs[k](...inputs(i));
    for(let r=0;r<count;r++){
     const order=names.slice();for(let i=order.length-1;i>0;i--){const j=rng()%(i+1);[order[i],order[j]]=[order[j],order[i]];}
     const times={};
     for(const k of order){const t=performance.now();for(let j=0;j<batch;j++)jobs[k](...inputs(r+j));times[k]=(performance.now()-t)/batch;}
     check();rows.push(times);
    }
    return {batch,count,rows,medianMs:Object.fromEntries(names.map(k=>[k,median(rows.map(r=>r[k]))])),
      pairedWins:rows.filter(r=>r.fast<r.base).length,pairedSpeedup:median(rows.map(r=>r.base/r.fast))};
   }
   const pResult=run({base:(g,c)=>ps(pa,g,c),fast:(g,c)=>ps(pb,g,c),jsBytes:pjs,baseTransfer:(g,c)=>transfer(pa,g,c),fastTransfer:(g,c)=>transfer(pb,g,c)},
     ()=>{for(const x of [pa,pb]){x.b.readInto(x.out);x.h.readInto(x.hist);for(let j=0;j<pout.length;j++)if(x.out[j]!==pout[j])throw new Error('photo mismatch');
      for(let j=0;j<32;j++)if(x.hist[j]!==phist[j])throw new Error('histogram mismatch');}},j=>[1+(j%7)*.06,1.15],12);
   const sResult=run({base:(g,c)=>ss(sa,g,c),fast:(g,c)=>ss(sb,g,c),jsTyped:sjs},
     ()=>{for(const x of [sa,sb]){x.b.readInto(x.values);if(x.total!==BigInt(jtotal))throw new Error('sensor sum mismatch');
       for(let j=0;j<n;j++)if(x.values[j]!==sout[j])throw new Error('sensor value mismatch');}},j=>[.8+(j%7)*.1,9000+(j%5)*1000],12);
   const aResult=run({base:()=>as(sa),fast:()=>as(sb),jsBytes:ajs},
       ()=>{for(const x of [sa,sb]){x.y.readInto(x.averages);for(let j=0;j<n;j++)if(x.averages[j]!==avg[j])throw new Error('average mismatch');}},()=>[],24);
   return {measure:'Warm desktop Chromium; paired interleaving; no decoding, paint, or startup. Transfer rows include JS copies.',
       moduleStats:mstats,photo:{pixels:pn,componentsCompared:pn*3*24*2,histogramBinsCompared:32*24*2,...pResult},
       signal:{readings:n,valuesCompared:n*24*2,...sResult},average:{neighbors:n,valuesCompared:n*24*2,...aResult}};
  });
 }finally{await p.close();}
}
(async()=>{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const url='http://127.0.0.1:'+server.address().port+'/examples/web-photo-compact/';
 const browser=await chromium.launch({headless:true,...(process.env.CICADA_CHROMIUM?{executablePath:process.env.CICADA_CHROMIUM}:{}),
       args:['--disable-dev-shm-usage','--disable-background-networking']});
 try{
  const checks=[];
  for(const mobile of [false,true])for(const [mode,target] of [['offline',pathToFileURL(standalone).href],['served',url]])
    checks.push(await inspect(browser,mode,target,mobile));
  const result={browser:browser.version(),binaries:Object.fromEntries(Object.entries({p0,p1,s0,s1}).map(([k,b])=>[k,{bytes:b.length,sha256:sha(b)}])),
      checks,timing:await benchmark(browser,url)};
  const msg=JSON.stringify(result,null,2)+'\n';if(process.env.CICADA_RECEIPT)fs.writeFileSync(process.env.CICADA_RECEIPT,msg);console.log(msg);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{server.close();fs.rmSync(workdir,{recursive:true,force:true});});
