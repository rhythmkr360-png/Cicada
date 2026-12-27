// The browser runs all three versions on the same host. It sends no data
// off the loopback server. The separate instrumentation pass is not timed.
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),os=require('node:os'),cp=require('node:child_process'),assert=require('node:assert/strict'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),assets=new Map(),read=f=>fs.readFileSync(path.join(root,f));
const add=(u,b,type='text/javascript')=>assets.set(u,[b,type]);
for(const f of ['cicada-ui.mjs','cicada-canvas.mjs','cicada-stage.mjs','cicada-stage-batch.mjs']){
 const b=read('web/'+f),code=b.toString();add('/web/'+f,b);
 const marker='if(!n)return;';
 if(f==='cicada-stage-batch.mjs')assert.equal(code.split(marker).length,2);
 add('/probe/'+f,f==='cicada-stage-batch.mjs'?code.replace(marker,marker+'globalThis.packetSizes.push(n);'):b);
}
add('/benchmarks/web-stage/reference.mjs',read('benchmarks/web-stage/reference.mjs'));
add('/exam.mjs',read('benchmarks/web-stage-batch/exam.mjs'));
add('/loom-scalar.wasm',read('examples/web-light-loom/loom.wasm'),'application/wasm');
add('/loom-packet.wasm',read('examples/web-light-loom/loom-batch.wasm'),'application/wasm');
add('/batch.html',read('examples/web-light-loom/batch.html'),'text/html');
add('/','<!doctype html><meta charset=utf-8><title>Drawing transport test</title><body>','text/html');
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'cicada-batch-test-'));
try{for(const variant of ['scalar','packet']){
 const target=path.join(temp,variant+'.wasm');cp.execFileSync(process.env.PYTHON||'python3',['cicada.py','wasm','benchmarks/web-stage-costs/overlap.cicada',variant==='scalar'?'--web-stage':'--web-stage-batch','--export','init','--export','event','--export','frame','-o',target],{cwd:root});
 add('/overlap-'+variant+'.wasm',fs.readFileSync(target),'application/wasm');
}}finally{fs.rmSync(temp,{recursive:true,force:true});}
const server=http.createServer((q,r)=>{const a=assets.get(q.url);if(!a){r.writeHead(404);return r.end();}r.writeHead(200,{'Content-Type':a[1],'Cache-Control':'no-store','Cross-Origin-Opener-Policy':'same-origin','Cross-Origin-Embedder-Policy':'require-corp'});r.end(a[0]);});
(async()=>{let b;try{await new Promise(r=>server.listen(0,'127.0.0.1',r));
 b=await chromium.launch({headless:true,executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox']});
 const base='http://127.0.0.1:'+server.address().port,out={browser:b.version(),cpu:os.cpus()[0]?.model,affinity:process.platform==='linux'?fs.readFileSync('/proc/self/status','utf8').match(/^Cpus_allowed_list:\s*(.+)$/m)?.[1]:null,scope:'Paired warm JS/Wasm frame callbacks through Canvas2D submission, including command construction, validation and final replay. No presentation/GPU completion, startup or phone FPS.',data:[]};
 for(const mobile of [false,true]){
  const page=await b.newPage(mobile?{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}:{viewport:{width:1024,height:768},deviceScaleFactor:1});
  const errs=[],outside=[];page.on('pageerror',e=>errs.push(e.message));page.on('request',r=>{if(!r.url().startsWith(base+'/')&&!r.url().startsWith('file:'))outside.push(r.url());});
  await page.goto(base+'/');out.data.push(await page.evaluate(async m=>await(await import('/exam.mjs')).run(m),mobile));
  // Test actual offline file, not an ersatz fixture or only localhost.
  await page.goto(require('node:url').pathToFileURL(path.join(root,'examples/web-light-loom/batch.html')).href);
  await page.waitForFunction(()=>document.querySelector('canvas').width!==300,{},{timeout:7000});
  await page.locator('#threads').fill('19');assert.equal(await page.locator('output').first().textContent(),'19');
  await page.locator('input[type=checkbox]').uncheck();await page.waitForTimeout(100);const pic=()=>page.locator('canvas').evaluate(c=>c.toDataURL());
  const still=await pic();await page.waitForTimeout(100);assert.equal(await pic(),still);await page.locator('input[type=checkbox]').check();await page.waitForTimeout(110);assert.notEqual(await pic(),still);
  assert(await page.locator('#notice').isHidden());assert.deepEqual(errs,[]);assert.deepEqual(outside,[]);await page.close();
 }
 console.log(JSON.stringify(out,null,2).replace(/\[\s*((?:-?[0-9.]+,\s*)+-?[0-9.]+)\s*\]/g,(_,s)=>'['+s.replace(/\s/g,'')+']'));
}finally{if(b)await b.close();server.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
