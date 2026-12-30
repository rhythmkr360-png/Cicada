/** CPU/canvas submission on an actual Chromium page; not displayed FPS. */
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),http=require('node:http'),assert=require('node:assert/strict'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),assets=new Map([['/',['<!doctype html><body></body>','text/html']]]);
for(const f of ['web/cicada-pass.mjs','web/cicada-compact.mjs','examples/web-photo-scopes/view.mjs','examples/web-photo-scopes/scopes.wasm','examples/web-sensor-pass/sensor.wasm','benchmarks/web-buffer-pass/exam.mjs']){
 assets.set('/'+f,[fs.readFileSync(path.join(root,f)),f.endsWith('.wasm')?'application/wasm':'text/javascript']);
}
const server=http.createServer((req,res)=>{const a=assets.get(req.url);if(!a){res.writeHead(404);return res.end();}res.writeHead(200,{'Content-Type':a[1],'Cache-Control':'no-store','Cross-Origin-Opener-Policy':'same-origin','Cross-Origin-Embedder-Policy':'require-corp'});res.end(a[0]);});
(async()=>{let browser;try{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox']});
 const p=await browser.newPage(),errors=[];p.on('pageerror',e=>errors.push(e.message));await p.goto('http://127.0.0.1:'+server.address().port+'/');
 const out={browser:browser.version(),cpu:os.cpus()[0]?.model,affinity:process.platform==='linux'?fs.readFileSync('/proc/self/status','utf8').match(/^Cpus_allowed_list:\s*(.+)$/m)?.[1]:null,
  note:'10 warmups. Shuffled paired jobs. Each timed round checks all outputs and scalar. Same Wasm in manual and pass paths; JS uses local typed arrays and a precomputed column table for both photo scopes. Fresh input includes transfer. All paths reuse output storage. Isolated outputCopy also measures a new JS destination and a slice snapshot. Full photo includes Canvas brightness, readback and plot submission, not displayed FPS.',apps:[]};
 for(const k of ['photo','sensor'])out.apps.push(await p.evaluate(async k=>(await import('/benchmarks/web-buffer-pass/exam.mjs')).examine(k),k));
 assert.deepEqual(errors,[]);console.log(JSON.stringify(out));
}finally{await browser?.close();server.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
