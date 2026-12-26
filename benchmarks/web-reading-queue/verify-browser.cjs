/** Headless Chromium. Tests real event dispatch and DOM, not a physical handset. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),http=require('node:http'),
 cp=require('node:child_process'),crypto=require('node:crypto'),{pathToFileURL}=require('node:url'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),demo=path.join(root,'examples/web-reading-queue'),route='/examples/web-reading-queue/';
const html=fs.readFileSync(path.join(demo,'index.html'),'utf8'),titles=['A Field Guide to Light','The Stone Orchard','Letters from 京都','Building a Small Telescope','Café at Midnight','Light on the Lake','Notes on <time> & tide','A Pocket Atlas'];
const assets=new Map([[route,[path.join(demo,'index.html'),'text/html']],[route+'queue.wasm',[path.join(demo,'queue.wasm'),'application/wasm']]]);
for(const file of ['cicada-ui','cicada-ui-lists','cicada-ui-buffers','cicada-compact'])assets.set('/web/'+file+'.mjs',[path.join(root,'web',file+'.mjs'),'text/javascript']);
for(const file of ['reference','reference-bootstrap'])assets.set('/'+file+'.mjs',[path.join(__dirname,file+'.mjs'),'text/javascript']);
const server=http.createServer((req,res)=>{if(req.url==='/js-reference/'){res.writeHead(200,{'Content-Type':'text/html'});return res.end(html.replace(/<script type="module">[\s\S]*?<\/script>/,'<script type="module" src="/reference-bootstrap.mjs"></script>'));}
 const a=assets.get(req.url);if(!a){res.writeHead(404);return res.end();}res.writeHead(200,{'Content-Type':a[1],'Cache-Control':'no-store'});res.end(fs.readFileSync(a[0]));});
const url=()=>'http://127.0.0.1:'+server.address().port,read=p=>fs.readFileSync(p),sha=b=>crypto.createHash('sha256').update(b).digest('hex');
async function check(browser,mode,mobile){
 const p=await browser.newPage(mobile?{viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2}:{viewport:{width:1120,height:820}});
 try{
  const errors=[],requests=[];p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/*',r=>{const u=r.request().url();if(u.startsWith('file:'))return r.continue();requests.push(u);return u.startsWith(url()+'/')?r.continue():r.abort();});
  await p.goto(mode==='offline'?pathToFileURL(path.join(demo,'standalone.html')).href:url()+(mode==='js'?'/js-reference/':route));
  await p.waitForFunction(()=>!document.getElementById('query').disabled,{},{timeout:8000});
  const q=p.locator('#query'),rows=p.locator('#shelf li'),vals=()=>p.locator('#shelf li span:first-child').allTextContents();
  assert.deepEqual(await vals(),titles);assert.equal(await p.locator('#shelf time').count(),0);
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  // Keep identity and keyboard focus as a row moves, then focus the next action after removal.
  await p.evaluate(()=>{const r=document.querySelector('#shelf').children[2];window.testRow=r;r.children[2].focus();});
  await p.keyboard.press('Enter');
  assert(await p.evaluate(()=>document.querySelector('#shelf').firstElementChild===window.testRow&&document.activeElement===window.testRow.children[2]));
  assert.equal(await rows.first().locator('span').nth(1).innerText(),'Pinned');
  await rows.first().getByRole('button',{name:'Remove'}).focus();await p.keyboard.press('Space');
  assert(await p.evaluate(()=>document.activeElement===document.querySelector('#shelf li').children[3]));
  await p.locator('#restore').click();assert.deepEqual(await vals(),titles);
  for(const [word,want] of [['LIGHT',[titles[0],titles[5]]],['京都',[titles[2]]],['Café',[titles[4]]],['<time>',[titles[6]]],['not on shelf',[]],['',titles]]){
   await q.fill(word);assert.deepEqual(await vals(),want);assert.equal(await p.locator('[data-ci="4 text"]').innerText(),String(want.length));
  }
  await p.evaluate(()=>{const el=document.getElementById('query');el.value='字'.repeat(43);el.dispatchEvent(new Event('input',{bubbles:true}));});
  assert.deepEqual(await vals(),titles);assert.match(await p.locator('#message').innerText(),/128 UTF-8/);
  await q.fill('Stone');assert.deepEqual(await vals(),[titles[1]]);assert.equal(await p.locator('#message').innerText(),'');
  await p.evaluate(()=>{const e=document.getElementById('query');e.dispatchEvent(new CompositionEvent('compositionstart'));e.value='京';e.dispatchEvent(new InputEvent('input',{isComposing:true,bubbles:true}));});
  assert.deepEqual(await vals(),[titles[1]]);
  await p.evaluate(()=>{const e=document.getElementById('query');e.value='京都';e.dispatchEvent(new CompositionEvent('compositionend'));e.dispatchEvent(new InputEvent('input',{bubbles:true}));});
  assert.deepEqual(await vals(),[titles[2]]);await q.fill('');
  if(mobile){await rows.last().getByRole('button',{name:'Pin / unpin'}).tap();assert.equal((await vals())[0],titles[7]);await p.locator('#restore').tap();}
  await p.reload();await p.waitForFunction(()=>!document.getElementById('query').disabled);assert.deepEqual(await vals(),titles);
  if(process.env.CICADA_PREVIEW&&mobile&&mode==='offline')await p.screenshot({path:process.env.CICADA_PREVIEW,fullPage:true});
  const observed=[...new Set(requests.map(x=>new URL(x).pathname))].sort(),expected=mode==='offline'?[]:mode==='js'?['/js-reference/','/reference.mjs','/reference-bootstrap.mjs']:[...assets.keys()].filter(x=>!x.includes('reference'));
  assert.deepEqual(observed,expected.sort());assert.deepEqual(errors,[]);
  return {mode,viewport:mobile?'390x844 touch':'1120x820',unicodeSearch:true,literalMarkup:true,keyIdentity:true,keyboardFocus:true,oversizeRecovery:true,imeEventSequence:true,unexpectedRequests:0};
 }finally{await p.close();}
}
async function timed(browser){
 const p=await browser.newPage();try{
  await p.goto(url()+route);await p.waitForFunction(()=>!document.getElementById('query').disabled);
  return await p.evaluate(async()=>{
   const {mountUI}=await import('/web/cicada-ui.mjs'),{mountQueue}=await import('/reference.mjs');
   const titles=Array.from({length:64},(_,i)=>(i%2?'Light':'Stone')+' / '+String(i).padStart(2,'0')+(i%3?' — field notes':' — 京都')).join('\n');
   function panel(){const el=document.querySelector('main').cloneNode(true);el.removeAttribute('id');el.hidden=true;
    const ul=el.querySelector('ul'),q=el.querySelector('input'),reset=el.querySelector('#restore'),count=el.querySelector('[data-ci="4 text"]');
    ul.replaceChildren();document.body.append(el);return {el,ul,q,reset,count};}
   const w=panel(),j=panel(),src=new TextEncoder().encode(titles);
   const wc=await mountUI(w.el,'./queue.wasm',{state:Array(5).fill(0n),buffers:[{storage:'u8',data:src},{storage:'u8',length:128},{storage:'u8',length:64},{storage:'u32',length:320},{storage:'u8',length:src.length+6}],
    textBuffers:[{id:1,slot:1,lengthState:0,direction:'input'}],lists:[{id:3,columns:2,actions:['Pin / unpin','Remove'],rowsSlot:3,bytesSlot:4,countState:1,bytesState:2,keyState:3,actionState:4}],
    onTextError:e=>{throw e;},onError:e=>{throw e;}}),jc=mountQueue(j.el,titles);
   function query(x,s){x.q.value=s;x.q.dispatchEvent(new Event('input',{bubbles:true}));}
   const snapshot=x=>[x.count.textContent,...Array.from(x.ul.children,r=>Array.from(r.children,c=>c.textContent).join('|'))];
   function same(){if(JSON.stringify(snapshot(w))!==JSON.stringify(snapshot(j)))throw Error('Mismatched JS and Cicada');}
   same();let seed=71;
   for(let i=0;i<160;i++){
    seed=(Math.imul(seed,1664525)+1013904223)>>>0;
    const op=seed%7,row=w.ul.children.length?((seed>>>8)%w.ul.children.length):-1;
    for(const x of [w,j]){
     if(op<3)query(x,['','Stone','京都','05','xyz'][(seed>>>12)%5]);
     else if(op===3)x.reset.click();
     else if(row>=0)x.ul.children[row].children[op===4?3:2].click();
    }same();
   }
   for(const x of [w,j]){query(x,'');x.reset.click();}
   const terms=['','Light','Light / 1','京都','Stone',''];
   const run=(x,k)=>{const t=performance.now();for(let i=0;i<12;i++)query(x,terms[(i+k)%terms.length]);return(performance.now()-t)/12;};
   for(let i=0;i<8;i++){run(w,i);run(j,i);same();}
   const a=[],b=[];for(let k=0;k<20;k++){if(k%2){b.push(run(j,k));a.push(run(w,k));}else{a.push(run(w,k));b.push(run(j,k));}same();}
   const med=z=>{const s=z.slice().sort((a,b)=>a-b);return(s[9]+s[10])/2;},round=x=>+x.toFixed(5);
   wc.destroy();jc.destroy();w.el.remove();j.el.remove();
   return {rows:64,matchedActions:160,pairedRounds:20,eventsPerBatch:12,cicadaMedianMs:round(med(a)),jsMedianMs:round(med(b)),cicadaPairedWins:a.filter((x,i)=>x<b[i]).length,cicadaSamplesMs:a.map(round),jsSamplesMs:b.map(round),
    scope:'Warm search events including query validation, Cicada encode/copies, filtering, reconciliation and DOM writes into attached hidden lists; ordinary keyed JS reference. Excludes layout, paint, startup, network and human input.'};
  });
 }finally{await p.close();}
}
async function main(){await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;
 try{
  browser=await chromium.launch({executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox'],headless:true});
  const checks=[];for(const m of ['offline','http','js'])for(const mobile of [false,true]){checks.push(await check(browser,m,mobile));console.error('checked',m,mobile);}
  const performance=await timed(browser),files={};
  for(const f of ['queue.cicada','queue.wasm','index.html','standalone.html']){const b=read(path.join(demo,f));files[f]={bytes:b.length,sha256:sha(b)};}
  const paths=['examples/web-reading-queue/queue.cicada','web-reading-queue.nproj','web-reading-queue.nlock','benchmarks/web-reading-queue/reference.mjs','benchmarks/web-reading-queue/reference-bootstrap.mjs',
   'web/cicada-ui-lists.mjs','web/cicada-ui.mjs','web/cicada-ui-buffers.mjs','web/cicada-compact.mjs','packages/web-ui/ui.cicada'];
  const sources=paths.map(f=>[f,read(path.join(root,f)).toString()]);
  sources.push(['examples/web-reading-queue/index.html (module script)',html.split('<script type="module">')[1].split('</script>')[0]]);
  const sourceTokens=JSON.parse(cp.execFileSync(process.env.PYTHON||'python3',['-c','import json,sys,tiktoken;print(json.dumps([{"source":p,"bytes":len(s.encode()),**{e:len(tiktoken.get_encoding(e).encode(s)) for e in ("o200k_base","cl100k_base")}} for p,s in json.load(sys.stdin)]))'],{input:JSON.stringify(sources),encoding:'utf8'}));
  const receipt={browser:await browser.version(),checks,performance,sourceTokens,files};
  if(process.env.CICADA_RECEIPT)fs.writeFileSync(process.env.CICADA_RECEIPT,JSON.stringify(receipt,null,2)+'\n');console.log(JSON.stringify(receipt,null,2));
 }finally{await browser?.close();await new Promise(r=>server.close(r));}}
main().catch(e=>{console.error(e);process.exitCode=1;});
