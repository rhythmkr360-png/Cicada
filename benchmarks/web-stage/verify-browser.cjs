/** Real Chromium desktop/touch-layout and offline comparison. Clock is
 * stepped explicitly for deterministic pictures and paired cost measurement. */
const fs=require('node:fs'),http=require('node:http'),path=require('node:path'),os=require('node:os'),assert=require('node:assert/strict'),crypto=require('node:crypto'),
  {pathToFileURL}=require('node:url'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),dir='/examples/web-light-loom/',read=f=>fs.readFileSync(path.join(root,f)),hash=b=>crypto.createHash('sha256').update(b).digest('hex');
// --batch selects the exact generated bundle and its served Wasm, without
// modifying the normal fixture or comparing a hand-recreated scene.
const cached=process.argv.includes('--cache-math'),batchTarget=cached||process.argv.includes('--batch'),
 wasmFile=cached?'loom-math.wasm':batchTarget?'loom-batch.wasm':'loom.wasm',offlineFile=cached?'math.html':batchTarget?'batch.html':'standalone.html';
const page=read(dir+'index.html').toString().replace('"./loom.wasm"','"./'+wasmFile+'"'),script=/<script type="module">[\s\S]*?<\/script>/;
const jsPage=page.replace(script,'<script type="module" src="/benchmarks/web-stage/reference-bootstrap.mjs"></script>');
const served=new Map([[dir,[page,'text/html']],['/reference/',[jsPage,'text/html']],['/empty/',['<!doctype html><html lang="en"><title>check</title>','text/html']]]);
for(const f of [dir+wasmFile,...(batchTarget?['/web/cicada-stage-batch.mjs']:[]),'/web/cicada-ui.mjs','/web/cicada-stage.mjs','/web/cicada-canvas.mjs','/benchmarks/web-stage/reference.mjs','/benchmarks/web-stage/reference-bootstrap.mjs'])
  served.set(f,[read(f),f.endsWith('.wasm')?'application/wasm':'text/javascript']);
const server=http.createServer((req,res)=>{if(!served.has(req.url)){res.writeHead(404);return res.end();}const [b,t]=served.get(req.url);res.writeHead(200,{'Content-Type':t,'Cache-Control':'no-store'});res.end(b);});
const base=()=>'http://127.0.0.1:'+server.address().port;
function clock(){let seq=0;const pending=new Map();window.requestAnimationFrame=f=>{pending.set(seq,f);return seq++;};window.cancelAnimationFrame=i=>pending.delete(i);
 window.stepStage=t=>{const c=Array.from(pending.values());pending.clear();c.forEach(f=>f(t));return c.length;};window.pendingStage=()=>pending.size;}
async function test(browser,where,mobile){
 const p=await browser.newPage(mobile?{viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2}:{viewport:{width:1140,height:880}});
 const errors=[],requests=[];p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(r.url().startsWith('http'))requests.push(r.url());});
 await p.addInitScript(clock);
 try{
  const url=where==='offline'?pathToFileURL(path.join(root,dir,offlineFile)).href:base()+(where==='js'?'/reference/':dir);
  await p.goto(url);await p.waitForFunction(()=>document.querySelector('canvas').width!==300,{},{timeout:10000,polling:25});
  const state=async()=>p.evaluate(async()=>{const c=document.querySelector('canvas'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
   return [c.width,c.height,...[...document.querySelectorAll('output')].map(x=>x.textContent),[...new Uint8Array(await crypto.subtle.digest('SHA-256',d))].map(v=>v.toString(16).padStart(2,'0')).join('')];});
  const frame=t=>p.evaluate(t=>window.stepStage(t),t);
  const states=[await state()];await frame(1000);await frame(1016);states.push(await state());
  await p.locator('#threads').fill('17');await p.locator('#speed').fill('1.7');await frame(1032);states.push(await state());
  assert.deepEqual(states.at(-1).slice(2,4),['17','1.7']);
  await p.locator('input[type=checkbox]').uncheck();await frame(1048);states.push(await state());
  const frozen=states.at(-1);await frame(9999);assert.deepEqual(await state(),frozen);
  const c=p.locator('canvas'),box=await c.boundingBox();
  await c.dispatchEvent('pointerdown',{pointerId:21,clientX:box.x+60,clientY:box.y+40});await frame(10000);states.push(await state());
  assert.notEqual(states.at(-1)[4],frozen[4]);
  await c.dispatchEvent('pointercancel',{pointerId:21});await frame(10001);assert.deepEqual(await state(),frozen);
  await p.locator('input[type=checkbox]').check();await frame(10020);assert.deepEqual(await state(),frozen);await frame(10036);states.push(await state());
  await p.emulateMedia({reducedMotion:'reduce'});await p.waitForTimeout(75);await frame(11000);const reduced=await state();await frame(12000);assert.deepEqual(await state(),reduced);
  await p.locator('#threads').fill('6');await frame(12001);states.push(await state());assert.equal(states.at(-1)[2],'6');
  await p.setViewportSize(mobile?{width:430,height:850}:{width:900,height:700});await p.waitForTimeout(80);await frame(12002);states.push(await state());
  assert.notEqual(states.at(-1)[0],states[0][0]);assert.equal(await p.locator('#notice').isHidden(),true);
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));assert.deepEqual(errors,[]);
  const paths=[...new Set(requests.map(u=>new URL(u).pathname))].sort(),expect=where==='offline'?[]:where==='js'?['/reference/','/benchmarks/web-stage/reference-bootstrap.mjs','/benchmarks/web-stage/reference.mjs','/web/cicada-stage.mjs','/web/cicada-canvas.mjs']:[dir,dir+wasmFile,...(batchTarget?['/web/cicada-stage-batch.mjs']:[]),'/web/cicada-ui.mjs','/web/cicada-stage.mjs','/web/cicada-canvas.mjs'];
  assert(requests.every(x=>x.startsWith(base()+'/')));assert.deepEqual(paths,expect.sort());return {where,mobile,states,unexpectedRequests:0};
 }finally{await p.close();}
}
async function nativeClock(browser,mobile){
 const p=await browser.newPage(mobile?{viewport:{width:390,height:844},isMobile:true,hasTouch:true}:{viewport:{width:1140,height:880}});
 await p.addInitScript(()=>{const clear=CanvasRenderingContext2D.prototype.clearRect;window.paintCount=0;
  CanvasRenderingContext2D.prototype.clearRect=function(...a){window.paintCount++;return clear.apply(this,a);};});
 try{
  await p.goto(base()+dir);await p.waitForFunction(()=>paintCount>=6,null,{polling:20,timeout:8000});
  const image=()=>p.locator('canvas').evaluate(c=>c.toDataURL());
  const before=await image();await p.waitForTimeout(130);assert.notEqual(await image(),before);
  await p.locator('input[type=checkbox]').uncheck();await p.waitForTimeout(110);const paused=await image(),count=await p.evaluate(()=>paintCount);
  await p.waitForTimeout(120);assert.equal(await image(),paused);assert.equal(await p.evaluate(()=>paintCount),count);
  await p.locator('input[type=checkbox]').check();await p.waitForFunction(n=>paintCount>n+3,count,{polling:20,timeout:8000});assert.notEqual(await image(),paused);
  return {mobile,observedChangingPictures:true,noFramesDuringPause:true,resumed:true};
 }finally{await p.close();}
}
async function timing(browser){
 const p=await browser.newPage({viewport:{width:1000,height:800}});await p.addInitScript(clock);await p.goto(base()+'/empty/');
 try{return await p.evaluate(async({dir})=>{
  const {mountUI}=await import('/web/cicada-ui.mjs'),{mountLoom}=await import('/benchmarks/web-stage/reference.mjs'),module=await WebAssembly.compile(await (await fetch(dir+'loom.wasm')).arrayBuffer());
  const fixture='<canvas style="width:360px;height:184px"></canvas><input type="range" min="3" max="22" value="12" data-ci="1 number input"><input type="range" min="0" max="3" step=".1" value="1" data-ci="2 number input"><input type="checkbox" checked data-ci="3 checked change"><output data-ci="4 text"></output><output data-ci="5 text"></output>';
  const panels=[]; // Isolate RAF queues; modules see otherwise identical, attached canvases.
  for(const mode of ['wasm','js']){
   const i=document.createElement('iframe');i.width=420;i.height=260;document.body.append(i);const d=i.contentDocument,w=i.contentWindow;const pending=new Map();let id=0;
   w.requestAnimationFrame=fn=>{pending.set(id,fn);return id++;};w.cancelAnimationFrame=id=>pending.delete(id);
   d.body.innerHTML='<main>'+fixture+'</main>';const el=d.querySelector('main');
   const error=e=>{throw e;};const app=mode==='wasm'?await mountUI(el,module,{canvas:el.querySelector('canvas'),state:[0n,1,0],onError:error}):mountLoom(el,error);
   let t=1000;panels.push({app,step(){t+=16;const arr=[...pending.values()];pending.clear();if(arr.length!==1)throw Error('Expected one frame');arr[0](t);},canvas:el.querySelector('canvas')});
  }
  const [a,b]=panels,batch=4;function run(x){const start=performance.now();for(let i=0;i<batch;i++)x.step();return(performance.now()-start)/batch;}
  for(let i=0;i<8;i++){run(a);run(b);}const wasm=[],js=[];
  for(let i=0;i<20;i++){if(i%2){js.push(run(b));wasm.push(run(a));}else{wasm.push(run(a));js.push(run(b));}}
  if(a.canvas.toDataURL()!==b.canvas.toDataURL())throw Error('Unequal final timed pixels');
  for(const x of panels)x.app.destroy();const med=v=>{const s=[...v].sort((a,b)=>a-b);return(s[9]+s[10])/2;},num=v=>+v.toFixed(4);
  return {fixture:'360×184 CSS px, 12 threads / 576 segments, 12 beads and clear per frame',pairedRounds:20,framesPerRound:batch,wasmMs:num(med(wasm)),javascriptMs:num(med(js)),wasmWins:wasm.filter((a,i)=>a<js[i]).length,wasmSamplesMs:wasm.map(num),javascriptSamplesMs:js.map(num),scope:'Warm CPU time from controlled RAF callback through Canvas2D command submission (same checked stage adapter). No presentation, raster-completion guarantee, startup or network; not FPS or phone timings.'};
 },{dir});}finally{await p.close();}
}
(async()=>{await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;
 try{browser=await chromium.launch({headless:true,executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox']});
 const cases=[];for(const mobile of [false,true]){const reference=await test(browser,'js',mobile);for(const experiment of ['served','offline']){
 const run=await test(browser,experiment,mobile);assert.deepEqual(run.states,reference.states);cases.push(run);}}
 const result={chromium:browser.version(),cpu:os.cpus()[0]?.model,wasmSha256:hash(read(dir+wasmFile)),wasmBytes:read(dir+wasmFile).length,standaloneBytes:read(dir+offlineFile).length,cases,nativeScheduler:[await nativeClock(browser,false),await nativeClock(browser,true)],...(batchTarget?{target:cached?'--web-stage-batch --web-cache-math':'--web-stage-batch',timingReceipt:cached?'benchmarks/web-stage-math/primary.json':'benchmarks/web-stage-batch/primary.json'}:{timing:await timing(browser)})};
 process.stdout.write(JSON.stringify(result,null,2)+'\n');
 }finally{if(browser)await browser.close();server.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
