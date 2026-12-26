/** Browser checks and small matched-controller timing, not actual phone/IME. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),
  cp=require('node:child_process'),http=require('node:http'),crypto=require('node:crypto'),
  {pathToFileURL}=require('node:url'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),demo=path.join(root,'examples/web-outline');
const read=p=>fs.readFileSync(p),sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const route='/examples/web-outline/',assets=new Map(Object.entries({
 [route]:[path.join(demo,'index.html'),'text/html'],[route+'outline.wasm']:[path.join(demo,'outline.wasm'),'application/wasm'],
 '/web/cicada-ui.mjs':[path.join(root,'web/cicada-ui.mjs'),'text/javascript'],
 '/web/cicada-ui-buffers.mjs':[path.join(root,'web/cicada-ui-buffers.mjs'),'text/javascript'],
 '/web/cicada-compact.mjs':[path.join(root,'web/cicada-compact.mjs'),'text/javascript'],
 '/reference.mjs':[path.join(__dirname,'reference.mjs'),'text/javascript'],
 '/reference-bootstrap.mjs':[path.join(__dirname,'reference-bootstrap.mjs'),'text/javascript'],
}));
const server=http.createServer((req,res)=>{
 if(req.url==='/js-reference/'){
  res.writeHead(200,{'Content-Type':'text/html','Cache-Control':'no-store'});
  res.end(read(path.join(demo,'index.html')).toString().replace(/<script type="module">[\s\S]*?<\/script>/,'<script type="module" src="/reference-bootstrap.mjs"></script>'));return;
 }
 const a=assets.get(req.url);if(!a){res.writeHead(404);res.end();return;}
 res.writeHead(200,{'Content-Type':a[1],'Cache-Control':'no-store'});res.end(read(a[0]));
});
const url=()=>`http://127.0.0.1:${server.address().port}`;
const seed='\uFEFF# Title\n\n> 字 — ₹50 🐍 e\u0301\nRoom #7, 2 * 3.\nLast line';
const large=Array.from({length:750},(_,i)=>`## Chapter ${i}\n> 字 ₹50 🐍 e\u0301\nRoom #7, 2 * 3.\n`).join('');
function expected(s){
 const lines=s.replace(/^\uFEFF/,'').split(/\r\n|[\r\n]/),out=lines.map(v=>v.replace(/^(?:#{1,6} |> )/,'')).join('\n');
 return [out,String(Buffer.byteLength(s)),String(Math.max(...lines.map(v=>[...v].length))),String(Buffer.byteLength(out))];
}
const snap=p=>p.evaluate(()=>['preview','bytes','longest','outbytes'].map(id=>document.getElementById(id).textContent));
async function test(browser,offline,mobile){
 const p=await browser.newPage(mobile?{viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2}:{viewport:{width:1120,height:820}});
 try{
  const requests=[],errors=[];p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/*',r=>{const u=r.request().url();if(u.startsWith('file:')||u.startsWith('data:'))return r.continue();requests.push(u);return u.startsWith(url()+'/')?r.continue():r.abort();});
  await p.goto(offline?pathToFileURL(path.join(demo,'standalone.html')).href:url()+route);
  await p.waitForFunction(()=>!document.querySelector('#document').disabled);
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(await snap(p),expected(seed));
  const editor=p.locator('#document');
  if(mobile)await editor.tap();else await editor.focus();
  await editor.press('End');await editor.press('A');
  assert.deepEqual(await snap(p),expected(await editor.inputValue()));
  // HTML-looking strings are literal preview bytes, not executable DOM.
  const cases=['','## short','<img src="https://example.invalid/image"><script>alert(1)</script>',
   '\ufeff\ufeff# keep','> 字 — ₹50 🐍 e\u0301\n\n## A\n### B','x'.repeat(65536),large,'tiny'];
  for(const value of cases){await editor.fill(value);assert.deepEqual(await snap(p),expected(await editor.inputValue()));}
  assert.equal(await p.locator('#preview').locator('*').count(),0);
  const previous=await snap(p);
  for(const value of ['字'.repeat(21846),'x'.repeat(65537),'\ud800','x\udc00']){
   // Set the DOM's actual UTF-16 value; browser keyboard APIs may normalize.
   await p.evaluate(s=>{const el=document.getElementById('document');el.value=s;el.dispatchEvent(new Event('input',{bubbles:true}));},value);
   assert.match(await p.locator('#status').innerText(),/Last valid preview/);
   assert.deepEqual(await snap(p),previous);assert(!(await editor.isDisabled()));
  }
  await editor.fill('back');assert.deepEqual(await snap(p),expected('back'));
  // Composition events are synthetic but use the browser's actual Event
  // dispatch and textarea. A physical input method is not exercised here.
  await p.evaluate(()=>{
   const a=document.getElementById('document');a.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));
   a.value='に';a.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true}));
  });
  assert.deepEqual(await snap(p),expected('back'));
  const committed=await p.evaluate(()=>{
   const a=document.getElementById('document'),out=document.getElementById('preview');let writes=0;
   const obs=new MutationObserver(rs=>writes+=rs.length);obs.observe(out,{childList:true});
   a.value='> 日本';a.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true,data:'日本'}));
   a.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:false}));
   return new Promise(r=>queueMicrotask(()=>{obs.disconnect();r(writes);}));
  });
  assert.equal(committed,1);assert.deepEqual(await snap(p),expected('> 日本'));
  // Remount after app page reload, restoring the original demo content.
  await p.reload();await p.waitForFunction(()=>!document.querySelector('#document').disabled);assert.deepEqual(await snap(p),expected(seed));
  if(process.env.CICADA_PREVIEW&&mobile&&offline)await p.screenshot({path:process.env.CICADA_PREVIEW,fullPage:true});
  assert.deepEqual(errors,[]);
  const allowed=[route,route+'outline.wasm','/web/cicada-ui.mjs','/web/cicada-ui-buffers.mjs','/web/cicada-compact.mjs'];
  assert(requests.every(s=>!offline&&allowed.includes(new URL(s).pathname)));
  assert(offline?requests.length===0:allowed.every(s=>requests.some(u=>new URL(u).pathname===s)));
  return {offline,mobile,largeBytes:Buffer.byteLength(large),exactCapacity:65536,invalidRecovered:true,compositionCommitOnce:true,
   keyboard:true,unexpectedRequests:0,localTextOnly:true};
 }finally{await p.close();}
}
async function testReference(browser){
 const p=await browser.newPage();
 try{
  await p.goto(url()+'/js-reference/');await p.waitForFunction(()=>!document.getElementById('document').disabled);
  assert.deepEqual(await snap(p),expected(seed));
  for(const value of [large,'# x','> 🐍','<img src=x>','']){
   await p.locator('#document').fill(value);assert.deepEqual(await snap(p),expected(value));
  }
  return true;
 }finally{await p.close();}
}
async function timing(browser){
 const p=await browser.newPage({viewport:{width:1120,height:820}});
 try{
  await p.goto(url()+route);await p.waitForFunction(()=>!document.querySelector('#document').disabled);
  return await p.evaluate(async large=>{
    const {mountReference}=await import('/reference.mjs'),{mountUI}=await import('/web/cicada-ui.mjs');
    function clone(){const root=document.getElementById('app').cloneNode(true);root.removeAttribute('id');root.hidden=true;
      for(const e of root.querySelectorAll('[id]'))e.removeAttribute('id');document.body.append(root);
      const get=id=>root.querySelector('[data-ci^="'+id+' "]');return {root,source:get(1),get};}
    const w=clone(),j=clone();w.source.value=j.source.value=large;
    const app=await mountUI(w.root,'./outline.wasm',{buffers:[{storage:'u8',length:65536},{storage:'u8',length:65536}],
      textBuffers:[{id:1,slot:0,lengthState:0,direction:'input'},{id:2,slot:1,lengthState:1,direction:'output'}],
      state:[0n,0n],texts:['ready'],onError:e=>{throw e;},onTextError:e=>{throw e;}});
    const js=mountReference(j.root);
    const values=[large,large+'x',large+'🐍',large+'\n> new'];
    const run=(panel,i)=>{panel.source.value=values[i%4];panel.source.dispatchEvent(new InputEvent('input',{bubbles:true}));};
    const same=()=>{for(let k=2;k<=5;k++)if(w.get(k).textContent!==j.get(k).textContent)throw Error('mismatched reference');};
    for(let i=0;i<24;i++){run(w,i);run(j,i);same();}
    function batch(panel,k){const start=performance.now();for(let i=0;i<12;i++)run(panel,k+i);return (performance.now()-start)/12;}
    const a=[],b=[];for(let k=0;k<20;k++){if(k%2){b.push(batch(j,k));a.push(batch(w,k));}else{a.push(batch(w,k));b.push(batch(j,k));}same();}
    const median=xs=>{const s=xs.slice().sort((a,b)=>a-b);return(s[9]+s[10])/2;},round=x=>+x.toFixed(5);
    const result={utf8Bytes:new TextEncoder().encode(large).length,pairedRounds:20,eventsPerBatch:12,
      cicadaMedianMs:round(median(a)),jsMedianMs:round(median(b)),cicadaPairedWins:a.filter((v,i)=>v<b[i]).length,
      cicadaSamplesMs:a.map(round),jsSamplesMs:b.map(round),
      scope:'Warm synthetic assignment + input dispatch + validation + encode/transfer/parse/decode for Cicada or ordinary JS strings + counters and textContent in attached hidden panels. No layout/paint, native typing, first compile, real-device benchmark or network.'};
    app.destroy();js.destroy();w.root.remove();j.root.remove();return result;
  },large);
 }finally{await p.close();}
}
async function main(){
 await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;
 try{
  browser=await chromium.launch({executablePath:process.env.CICADA_CHROMIUM||undefined,headless:true,args:['--no-sandbox']});
  const checks=[];for(const offline of [true,false])for(const mobile of [false,true]){checks.push(await test(browser,offline,mobile));console.error('checked',offline,mobile);}
  const referencePageChecked=await testReference(browser);
  const performance=await timing(browser);
  const paths=['examples/web-outline/outline.cicada','packages/apps/text-inspect.cicada','web-outline.nproj','web-outline.nlock',
    'benchmarks/web-outline/reference.mjs','benchmarks/web-outline/reference-bootstrap.mjs','packages/text/text.cicada','packages/web-ui/ui.cicada',
    'web/cicada-ui.mjs','web/cicada-ui-buffers.mjs','web/cicada-compact.mjs'];
  const appGlue=read(path.join(demo,'index.html')).toString().split('<script type="module">')[1].split('</script>')[0];
  const sources=paths.map(p=>[p,read(path.join(root,p)).toString()]);sources.push(['examples/web-outline/index.html (module script)',appGlue]);
  const tokens=JSON.parse(cp.execFileSync(process.env.PYTHON||'python3',['-c',
    'import json,sys,tiktoken;print(json.dumps([{"source":p,"bytes":len(s.encode()),**{enc:len(tiktoken.get_encoding(enc).encode(s)) for enc in ("o200k_base","cl100k_base")}} for p,s in json.load(sys.stdin)]))'],
    {input:JSON.stringify(sources),encoding:'utf8'}));
  const files=Object.fromEntries(['outline.cicada','outline.wasm','index.html','standalone.html'].map(p=>{const v=read(path.join(demo,p));return [p,{bytes:v.length,sha256:sha(v)}];}));
  const receipt={browser:await browser.version(),checks,referencePageChecked,performance,sourceTokens:tokens,files};
  if(process.env.CICADA_RECEIPT)fs.writeFileSync(process.env.CICADA_RECEIPT,JSON.stringify(receipt,null,2)+'\n');console.log(JSON.stringify(receipt,null,2));
 }finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
