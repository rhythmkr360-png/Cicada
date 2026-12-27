/* Compare the unchanged Wasm on two checked hosts in one Chromium run.
 * The old host is read from the pinned git object, not from the network.
 * Usage: CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-stage-costs/compare.cjs
 */
const fs=require('node:fs'),os=require('node:os'),cp=require('node:child_process'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict'),{chromium}=require('playwright');
const digest=b=>require('node:crypto').createHash('sha256').update(b).digest('hex');
const root=path.resolve(__dirname,'../..'),base='30e121afd3bc4a0e2554c99b3957b4edc8e77d59',assets=new Map();
const put=(url,content,type='text/javascript')=>assets.set(url,[content,type]);
const read=f=>fs.readFileSync(path.join(root,f));
const old=f=>cp.execFileSync('git',['show',base+':'+f],{cwd:root,encoding:'utf8'});
for(const v of ['base','candidate','uncached','observe']) {
 for(const f of ['cicada-ui.mjs','cicada-stage.mjs','cicada-canvas.mjs']) {
  let code=['candidate','uncached'].includes(v)?read('web/'+f).toString():old('web/'+f);
  if(v==='uncached'&&f==='cicada-canvas.mjs'){
   // Ablation only: same fixed-arity path/checks but format every CSS string.
   const marker='const fillColor=lastColor(number), strokeColor=lastColor(number);';
   assert.equal(code.split(marker).length,2);
   code=code.replace(marker,'const fillColor=(r,g,b,a)=>formatColor(number,r,g,b,a), strokeColor=fillColor;');
  }
  if(v==='observe'&&f==='cicada-stage.mjs'){
   // Count full, actual Wasm import arguments/ordering on a separate mount only.
   const marker='  const live=()=>';assert.equal(code.split(marker).length,2);
   code=code.replace(marker,"  for(const [k,fn] of Object.entries(browser))browser[k]=(...a)=>{globalThis.observeStage(k,a);return fn(...a);};\n"+marker);
  }
  put('/'+v+'/'+f,code);
 }
 const ref=read('benchmarks/web-stage/reference.mjs').toString().replace('../../web/cicada-stage.mjs','./cicada-stage.mjs');
 put('/'+v+'/reference.mjs',ref);
}
put('/harness.mjs',read('benchmarks/web-stage-costs/harness.mjs'));put('/loom.wasm',read('examples/web-light-loom/loom.wasm'),'application/wasm');
const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'cicada-overlap-'));
try{
 const output=path.join(tmp,'overlap.wasm');cp.execFileSync(process.env.PYTHON||'python3',['cicada.py','wasm','benchmarks/web-stage-costs/overlap.cicada','--web-stage','--export','init','--export','event','--export','frame','-o',output],{cwd:root});
 put('/overlap.wasm',fs.readFileSync(output),'application/wasm');
}finally{fs.rmSync(tmp,{recursive:true,force:true});}
put('/','<!doctype html><meta charset=utf-8><title>Cicada animation costs</title><body>','text/html');
const server=http.createServer((q,r)=>{const a=assets.get(q.url);if(!a){r.writeHead(404);return r.end();}r.writeHead(200,{'Content-Type':a[1],'Cache-Control':'no-store','Cross-Origin-Opener-Policy':'same-origin','Cross-Origin-Embedder-Policy':'require-corp'});r.end(a[0]);});
(async()=>{await new Promise(r=>server.listen(0,'127.0.0.1',r));let b;
 try{
  b=await chromium.launch({headless:true,executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox']});
  const out={baseline:base,browser:b.version(),cpu:os.cpus()[0]?.model,affinity:process.platform==='linux'?fs.readFileSync('/proc/self/status','utf8').match(/^Cpus_allowed_list:\s*(.+)$/m)?.[1]:null,
   scope:'Controlled warm CPU callback/command submission, not presentation, startup, phone or GPU time. Counting contexts retain both Wasm/JS scene logic and all host validation. Ordered replay is a separate fixed frame, not a subtraction of costs.',
   sha256:Object.fromEntries(['/loom.wasm','/overlap.wasm','/base/cicada-stage.mjs','/base/cicada-canvas.mjs','/candidate/cicada-stage.mjs','/candidate/cicada-canvas.mjs'].map(k=>[k,digest(assets.get(k)[0])])),data:[]};
  for(const mobile of [false,true]){
   const p=await b.newPage(mobile?{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}:{viewport:{width:1024,height:768},deviceScaleFactor:1});
   const errors=[],bad=[];p.on('pageerror',e=>errors.push(e.message));
   p.on('request',r=>{if(new URL(r.url()).hostname!=='127.0.0.1')bad.push(r.url());});
   await p.goto('http://127.0.0.1:'+server.address().port+'/');
   out.data.push(await p.evaluate(async ({mobile,diagnosticOnly})=>(await import('/harness.mjs')).run(mobile,diagnosticOnly),{mobile,diagnosticOnly:process.argv.includes('--diagnose')}));
   await p.close();assert.deepEqual(errors,[]);assert.deepEqual(bad,[]);
  }
  console.log(JSON.stringify(out,null,2).replace(/\[\s*((?:-?[0-9.]+,\s*)+-?[0-9.]+)\s*\]/g,(_,xs)=>'['+xs.replace(/\s/g,'')+']'));
 }finally{if(b)await b.close();server.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
