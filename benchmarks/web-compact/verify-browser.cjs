/** Real Chromium checks of the photos, controls and JS/Wasm batch performance.
 * Run: CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-compact/verify-browser.cjs
 * Set CICADA_RECEIPT to save the JSON or CICADA_PREVIEW for a mobile screenshot.
 */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),crypto=require('node:crypto');
const {pathToFileURL}=require('node:url'),assert=require('node:assert/strict'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'), demo=path.join(root,'examples/web-photo-compact'), sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const routes=new Map([
 ['/examples/web-photo-compact/',[path.join(demo,'index.html'),'text/html']],
 ['/examples/web-photo-compact/grade.wasm',[path.join(demo,'grade.wasm'),'application/wasm']],
 ['/web/cicada-compact.mjs',[path.join(root,'web/cicada-compact.mjs'),'text/javascript']],
]);
const server=http.createServer((req,res)=>{
 const target=routes.get(req.url);if(!target){res.writeHead(404);res.end();return;}
 res.writeHead(200,{'Content-Type':target[1],'Cache-Control':'no-store'});res.end(fs.readFileSync(target[0]));
});
const contexts=[{size:'desktop',viewport:{width:1120,height:820},deviceScaleFactor:1},
                {size:'phone',viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}];
async function inspect(browser,context,url,mode){
 const {size,...options}=context,page=await browser.newPage(options),errors=[],net=[];
 try{
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',r=>{
   const u=r.request().url();
   if(u.startsWith('file:')||u.startsWith('blob:')||u.startsWith('data:'))return r.continue();
   net.push(u);
   if(!u.startsWith('http://127.0.0.1:'+server.address().port+'/'))return r.abort();
   return r.continue();
  });
  await page.goto(url);await page.waitForFunction(()=>!document.querySelector('#controls').disabled,{},{timeout:12000});
  const initial=await page.evaluate(()=>{
   const canvas=document.querySelector('#image');
   window.photoTestBefore=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
   return {w:canvas.width,h:canvas.height,pixels:window.photoTestBefore.length/4,hist:document.querySelector('#hist').getAttribute('aria-label'),
      noHorizontalOverflow:document.documentElement.scrollWidth<=window.innerWidth};
  });
  assert.equal(initial.pixels,92160);assert(initial.noHorizontalOverflow);
  assert(initial.hist.includes(String(initial.pixels)));
  // Keyboard works first; then verify a touch or mouse click actually moves a slider.
  const ev=page.locator('#ev'),contrast=page.locator('#contrast');await ev.focus();await ev.press('ArrowRight');
  assert.equal(await ev.inputValue(),'0.1');
  const box=await ev.boundingBox();
  if(size==='phone')await page.touchscreen.tap(box.x+box.width*.72,box.y+box.height/2);
  else await page.mouse.click(box.x+box.width*.72,box.y+box.height/2);
  assert(Number(await ev.inputValue())>.1);
  await contrast.focus();await contrast.press('ArrowRight');await contrast.press('ArrowRight');
  const control={ev:Number(await ev.inputValue()),contrast:Number(await contrast.inputValue())};
  function compare({ev,contrast}){
   const c=document.querySelector('#image'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data,prev=window.photoTestBefore;
   let differences=0,changed=0;const bins=new Uint32Array(32);
   for(let i=0;i<d.length;i+=4){
    for(let k=0;k<3;k++){
     const v=prev[i+k],q=Math.round(Math.max(0,Math.min(255,(v*2**ev-127.5)*(contrast/100)+127.5)));
     differences+=d[i+k]!==q;changed+=d[i+k]!==v;
    }
    bins[Math.floor((54*d[i]+183*d[i+1]+19*d[i+2])/2048)]++;
   }
   // Bars encode all 32 brightness bins. Check their actual canvas heights (antialias <=1px).
   const hc=document.querySelector('#hist'),hd=hc.getContext('2d').getImageData(0,0,hc.width,hc.height).data,peak=Math.max(...bins);
   for(let j=0;j<32;j++){let height=0;for(let y=0;y<hc.height;y++){if(hd[(y*hc.width+j*10+4)*4+3]>=128)height++;}
     if(Math.abs(height-(bins[j]/peak)*(hc.height-4))>1)throw new Error('Histogram mismatch at '+j);}
   return {differences,changed,components:d.length/4*3};
  }
  const after=await page.evaluate(compare,control);assert.equal(after.differences,0);assert(after.changed>10000);
  if(process.env.CICADA_PREVIEW && size==='phone' && mode==='standalone')await page.screenshot({path:process.env.CICADA_PREVIEW,fullPage:true});
  await page.locator('#before').click();assert.equal(await page.locator('#before').getAttribute('aria-pressed'),'true');
  const before=await page.evaluate(compare,{ev:0,contrast:100});assert.equal(before.differences,0);assert.equal(before.changed,0);
  await page.locator('#before').click();assert.deepEqual(await page.evaluate(compare,control),after);
  await page.locator('#reset').click();assert.equal(await ev.inputValue(),'0');assert.equal(await contrast.inputValue(),'100');
  assert.equal((await page.evaluate(compare,{ev:0,contrast:100})).changed,0);
  // Local one-colour PNG produced by this browser, then opened through the actual file field.
  const photo=await page.evaluate(()=>{const c=document.createElement('canvas');c.width=800;c.height=400;const p=c.getContext('2d');p.fillStyle='rgb(20,40,60)';p.fillRect(0,0,c.width,c.height);return c.toDataURL('image/png').split(',')[1];});
  await page.locator('#file').setInputFiles({name:'generated-test.png',mimeType:'image/png',buffer:Buffer.from(photo,'base64')});
  await page.waitForFunction(()=>document.querySelector('#name').textContent==='generated-test.png');
  const imported=await page.evaluate(()=>{const c=document.querySelector('#image');return {size:[c.width,c.height],pixel:[...c.getContext('2d').getImageData(0,0,1,1).data],hist:document.querySelector('#hist').getAttribute('aria-label')};});
  assert.deepEqual(imported.size,[512,256]);assert.deepEqual(imported.pixel,[20,40,60,255]);assert(imported.hist.includes('131072'));
  await page.locator('#file').setInputFiles({name:'broken.png',mimeType:'image/png',buffer:Buffer.from('not a png')});
  await page.waitForFunction(()=>document.querySelector('#status').textContent.startsWith('Photo not opened.'));
  assert.equal(await page.locator('#name').textContent(),'generated-test.png');
  assert.deepEqual(errors,[]);
  if(mode==='standalone')assert.deepEqual(net,[]);
  else assert.deepEqual(net.map(s=>new URL(s).pathname).sort(),Array.from(routes.keys()).sort());
  return {mode,size,initial,control,after,imported,externalRequests:0};
 }finally {await page.close();}
}
async function time(browser,url){
 const page=await browser.newPage({viewport:contexts[0].viewport});
 try{
  await page.goto(url);await page.waitForFunction(()=>!document.querySelector('#controls').disabled);
  // Compile independent v2 dynamic build from the exact same source; no
  // committed generated artifact required. v1 is the original frozen kernel.
  const os=require('node:os'),cp=require('node:child_process'),temp=fs.mkdtempSync(path.join(os.tmpdir(),'cicada-web-v2-'));
  let dynamic;
  try{
   const out=path.join(temp,'grade.wasm');
   cp.execFileSync(process.env.PYTHON||'python3',[path.join(root,'cicada.py'),'wasm',path.join(demo,'grade.cicada'),'--web-compact','--export','grade','-o',out]);
   dynamic=fs.readFileSync(out).toString('base64');
  }finally{fs.rmSync(temp,{recursive:true,force:true});}
  const v1=fs.readFileSync(path.join(root,'examples/web-photo/grade.wasm')).toString('base64'),
        bridgeV1=fs.readFileSync(path.join(root,'web/cicada-arrays.mjs'),'utf8');
  return await page.evaluate(async({v1,dynamic,bridgeV1})=>{
   const {openCompactArrays}=await import('/web/cicada-compact.mjs');
   const bridgeURL=URL.createObjectURL(new Blob([bridgeV1],{type:'text/javascript'}));
   const {openWebArrays}=await import(bridgeURL);URL.revokeObjectURL(bridgeURL);
   const decode=b=>Uint8Array.from(atob(b),c=>c.charCodeAt(0));
   const m=await WebAssembly.compile(await (await fetch('./grade.wasm')).arrayBuffer()),
       old=await WebAssembly.compile(decode(v1)),dyn=await WebAssembly.compile(decode(dynamic));
   const w=384,h=240,n=w*h,
         raw=new Float64Array(n*3),byteSrc=new Uint8Array(n*3),byteOut=new Uint8Array(n*3),
         byteBins=new Uint32Array(32),doubleOut=new Float64Array(n*3),bigHist=new BigInt64Array(32);
   for(let j=0;j<raw.length;j++)byteSrc[j]=raw[j]=(j*17+Math.floor(j/97)*11)%256;
   const oldApp=await openWebArrays(old),oldA=oldApp.allocate('D',raw.length),oldB=oldApp.allocate('D',raw.length),oldH=oldApp.allocate('I',32);
   oldA.write(raw);
   const alloc=async module=>{
    const app=await openCompactArrays(module),a=app.allocate('I',raw.length,'u8'),b=app.allocate('I',raw.length,'u8'),h=app.allocate('I',32,'u32');
    a.write(byteSrc);return {app,a,b,h,result:new Uint8Array(raw.length),hist:new Uint32Array(32)};
   };
   const compiled=await alloc(m),unfixed=await alloc(dyn);
   const grade=(x,g,c)=>Math.floor(Math.max(0,Math.min(255,(x*g-127.5)*c+127.5))+.5);
   function lean(g,c){
    byteBins.fill(0);
    for(let k=0;k<byteSrc.length;k+=3){
     const x=grade(byteSrc[k],g,c),y=grade(byteSrc[k+1],g,c),z=grade(byteSrc[k+2],g,c);
     byteOut[k]=x;byteOut[k+1]=y;byteOut[k+2]=z;
     byteBins[Math.floor((54*x+183*y+19*z)/2048)]++;
    }
   }
   const step=(s,g,c)=>s.app.run('grade',s.a,s.b,s.h,g,c);
   const jobs={v1:(g,c)=>oldApp.run('grade',oldA,oldB,oldH,g,c),
       v2Dynamic:(g,c)=>step(unfixed,g,c),v2Fixed:(g,c)=>step(compiled,g,c),jsBytes:lean,
       v1Transfers:(g,c)=>{oldA.write(raw);oldApp.run('grade',oldA,oldB,oldH,g,c);oldB.readInto(doubleOut);oldH.readInto(bigHist);},
       v2Transfers:(g,c)=>{compiled.a.write(byteSrc);step(compiled,g,c);compiled.b.readInto(compiled.result);compiled.h.readInto(compiled.hist);}};
   const names=Object.keys(jobs),batch=10,count=24,rows=[];
   for(let i=0;i<20;i++)for(const k of names)jobs[k](1+i*.005,1.15);
   let seed=0x63756365;
   const rng=()=>(seed=(Math.imul(seed,1664525)+1013904223)>>>0);
   let components=0,bins=0;
   for(let r=0;r<count;r++){
    const order=names.slice();for(let i=order.length-1;i>0;i--){const j=rng()%(i+1);[order[i],order[j]]=[order[j],order[i]];}
    const times={};
    for(const k of order){const t=performance.now();for(let j=0;j<batch;j++)jobs[k](1+((r+j)%7)*.06,1.15);times[k]=(performance.now()-t)/batch;}
    oldB.readInto(doubleOut);oldH.readInto(bigHist);
    for(const s of [compiled,unfixed]){
     s.b.readInto(s.result);s.h.readInto(s.hist);
     for(let i=0;i<s.result.length;i++)if(s.result[i]!==byteOut[i]||doubleOut[i]!==byteOut[i])throw new Error('RGB mismatch');
     for(let i=0;i<32;i++)if(s.hist[i]!==byteBins[i]||bigHist[i]!==BigInt(byteBins[i]))throw new Error('histogram mismatch');
     components+=s.result.length;bins+=32;
    }
    rows.push(times);
   }
   const median=v=>{v.sort((a,b)=>a-b);return(v[(v.length-1)>>1]+v[v.length>>1])/2;};
   const medianMs=Object.fromEntries(names.map(k=>[k,median(rows.map(r=>r[k]))]));
   const oldBytes=raw.length*16+32*8,compactBytes=compiled.a.byteLength+compiled.b.byteLength+compiled.h.byteLength;
   return {scope:'Desktop Chromium; warm thumbnail operation; transfers include JS copies in/out; excludes decode and paint.',
       pixels:n,batch,count,componentsCompared:components,binsCompared:bins,imports:WebAssembly.Module.imports(m),
       storage:{v1Bytes:oldBytes,compactBytes,jsBytes:byteSrc.byteLength+byteOut.byteLength+byteBins.byteLength,
           v1MinimumReservedBytes:Math.ceil(oldBytes/65536)*65536,compactReservedBytes:compiled.app.reservedBytes},
       medianMs,rows};
  },{v1,dynamic,bridgeV1});
 }finally{await page.close();}
}
(async()=>{
 await new Promise(done=>server.listen(0,'127.0.0.1',done));
 const browser=await chromium.launch({headless:true,...(process.env.CICADA_CHROMIUM?{executablePath:process.env.CICADA_CHROMIUM}:{}),args:['--disable-dev-shm-usage','--disable-background-networking']});
 try{
  const served='http://127.0.0.1:'+server.address().port+'/examples/web-photo-compact/',file=pathToFileURL(path.join(demo,'standalone.html')).href,
    results=[];
  for(const context of contexts)for(const [mode,url] of [['standalone',file],['served',served]])results.push(await inspect(browser,context,url,mode));
  const receipt={browser:browser.version(),wasm_bytes:fs.statSync(path.join(demo,'grade.wasm')).size,
    wasm_sha256:sha(fs.readFileSync(path.join(demo,'grade.wasm'))),standalone_bytes:fs.statSync(path.join(demo,'standalone.html')).size,
    standalone_sha256:sha(fs.readFileSync(path.join(demo,'standalone.html'))),checks:results,
    performance:process.env.CICADA_SKIP_TIMING?null:await time(browser,served)};
  const report=JSON.stringify(receipt,null,2)+'\n';if(process.env.CICADA_RECEIPT)fs.writeFileSync(process.env.CICADA_RECEIPT,report);
  console.log(report);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>server.close());
