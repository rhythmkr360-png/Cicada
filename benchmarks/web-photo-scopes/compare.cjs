/** Two process launches give independent browser samples.
 * CICADA_CHROMIUM=/path/to/chromium node benchmarks/web-photo-scopes/compare.cjs > run.json
 * Playwright is a development-only dependency. UI checks: see entry.cjs.
 */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),os=require('node:os'),cp=require('node:child_process'),assert=require('node:assert/strict'),{createHash}=require('node:crypto'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),temp=fs.mkdtempSync(path.join(os.tmpdir(),'cicada-scopes-')),assets=new Map(),hashes={};
const add=(p,b,t='text/javascript')=>assets.set(p,[b,t]),file=f=>fs.readFileSync(path.join(root,f)),sha=x=>createHash('sha256').update(x).digest('hex');
add('/','<!doctype html><meta charset=utf-8><body>','text/html');
for(const f of ['web/cicada-compact.mjs','examples/web-photo-scopes/view.mjs','benchmarks/web-photo-scopes/reference.mjs','benchmarks/web-photo-scopes/exam.mjs'])add('/'+f,file(f));
try{
 for(const [label,fn,f] of [['scope','scope','examples/web-photo-scopes/scopes.cicada'],['tally','tally','benchmarks/web-photo-scopes/counts.cicada']]){
  hashes[label]={source:sha(file(f))};
  for(const k of ['base','updates']){const out=path.join(temp,label+'-'+k+'.wasm');
   cp.execFileSync(process.env.PYTHON||'python3',['cicada.py','wasm',f,'--web-compact','--web-opt-ranges','--web-layout',fn+'=u8,u32','--export',fn,...(k==='updates'?['--web-opt-updates']:[]),'-o',out],{cwd:root});
   const b=fs.readFileSync(out);add('/'+label+'-'+k+'.wasm',b,'application/wasm');
   const mod=new WebAssembly.Module(b);assert.equal(WebAssembly.Module.imports(mod).length,0);
   hashes[label][k]={bytes:b.length,sha256:sha(b),updates:Number(new TextDecoder().decode(WebAssembly.Module.customSections(mod,'cicada.web-updates.v1')[0])||'0')};
   if(fn==='scope'&&k==='updates')assert(b.equals(file('examples/web-photo-scopes/scopes.wasm')));
  }
 }
}finally{fs.rmSync(temp,{recursive:true,force:true});}
const server=http.createServer((req,res)=>{const a=assets.get(req.url);if(!a){res.writeHead(404);return res.end();}res.writeHead(200,{'Content-Type':a[1],'Cache-Control':'no-store','Cross-Origin-Opener-Policy':'same-origin','Cross-Origin-Embedder-Policy':'require-corp'});res.end(a[0]);});
(async()=>{let b;try{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));b=await chromium.launch({headless:true,executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox']});const page=await b.newPage({viewport:{width:1100,height:760}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));await page.goto('http://127.0.0.1:'+server.address().port+'/');const out={browser:b.version(),cpu:os.cpus()[0]?.model,affinity:process.platform==='linux'?fs.readFileSync('/proc/self/status','utf8').match(/^Cpus_allowed_list:\s*(.+)$/m)?.[1]:null,scope:'Desktop headless Chromium. Per-job warmed wall time through CPU/Canvas submission, not GPU completion, paint, physical phone or displayed FPS.',hashes,images:[]};
 for(const dims of [[720,405],[1280,720]])out.images.push(await page.evaluate(async dims=>(await import('/benchmarks/web-photo-scopes/exam.mjs')).bench(...dims),dims));
 out.tally=await page.evaluate(async()=>(await import('/benchmarks/web-photo-scopes/exam.mjs')).tally());assert.deepEqual(errors,[]);
 console.log(JSON.stringify(out));}finally{if(b)await b.close();server.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
