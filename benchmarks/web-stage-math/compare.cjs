// Compile each comparison from the same input; only --web-cache-math differs.
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),os=require('node:os'),cp=require('node:child_process'),assert=require('node:assert/strict'),{createHash}=require('node:crypto'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),assets=new Map(),read=f=>fs.readFileSync(path.join(root,f));
const sha=b=>createHash('sha256').update(b).digest('hex'),add=(p,b,t='text/javascript')=>assets.set(p,[b,t]);
for(const f of ['web/cicada-ui.mjs','web/cicada-canvas.mjs','web/cicada-stage.mjs','web/cicada-stage-batch.mjs','benchmarks/web-stage/reference.mjs','benchmarks/web-stage-batch/exam.mjs','benchmarks/web-stage-math/exam.mjs'])add('/'+f,read(f));
add('/','<!doctype html><meta charset=utf-8><body>','text/html');
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'cicada-math-')),hashes={};
try {
 for(const scene of ['loom','dial','sweep']){
  let data=read(scene==='loom'?'examples/web-light-loom/loom.cicada':'benchmarks/web-stage-math/dial.cicada').toString();
  if(scene==='sweep')data=data.replace('d(j)/80.0;','d(j)/80.0+(t*0.24+d(ring)*0.37);');
  const source=path.join(temp,scene+'.cicada');fs.writeFileSync(source,data);hashes[scene]={source:sha(data)};
  for(const variant of ['packet','cached']){
   const dst=path.join(temp,scene+'-'+variant+'.wasm');
   cp.execFileSync(process.env.PYTHON||'python3',['cicada.py','wasm',source,'--web-stage-batch',...(variant==='cached'?['--web-cache-math']:[]),'--ui-prelude','--export','init','--export','event','--export','frame','-o',dst],{cwd:root});
   const b=fs.readFileSync(dst);add('/'+scene+'-'+variant+'.wasm',b,'application/wasm');hashes[scene][variant]={bytes:b.length,sha256:sha(b)};
  }
 }
 assert.equal(hashes.sweep.packet.sha256,hashes.sweep.cached.sha256);
} finally {fs.rmSync(temp,{recursive:true,force:true});}
const server=http.createServer((q,r)=>{const a=assets.get(q.url);if(!a){r.writeHead(404);return r.end();}r.writeHead(200,{'Content-Type':a[1],'Cache-Control':'no-store','Cross-Origin-Opener-Policy':'same-origin','Cross-Origin-Embedder-Policy':'require-corp'});r.end(a[0]);});
(async()=>{let b;try{await new Promise(r=>server.listen(0,'127.0.0.1',r));
 b=await chromium.launch({headless:true,executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox']});
 const base='http://127.0.0.1:'+server.address().port,out={browser:b.version(),cpu:os.cpus()[0]?.model,affinity:process.platform==='linux'?fs.readFileSync('/proc/self/status','utf8').match(/^Cpus_allowed_list:\s*(.+)$/m)?.[1]:null,scope:'Warm per-frame callback and checked Canvas2D submission including packet replay. Not startup, GPU completion, display, or a physical phone.',labels:['packet','cached-packet','JavaScript'],hashes,data:[]};
 for(const mobile of [false,true]){
  const p=await b.newPage(mobile?{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}:{viewport:{width:1024,height:768},deviceScaleFactor:1});
  let errors=[],external=[];p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(!r.url().startsWith(base+'/'))external.push(r.url());});
  await p.goto(base+'/');out.data.push(await p.evaluate(async m=>(await import('/benchmarks/web-stage-math/exam.mjs')).test(m),mobile));
  assert.deepEqual(errors,[]);assert.deepEqual(external,[]);await p.close();
 }
 console.log(JSON.stringify(out,null,2).replace(/\[\s*((?:-?[0-9.]+,\s*)+-?[0-9.]+)\s*\]/g,(_,s)=>'['+s.replace(/\s/g,'')+']'));
} finally {if(b)await b.close();server.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
