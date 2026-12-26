/** Paired, same-Wasm before/after and ordinary JS controller timing.
 * Run against a local git history containing the reviewed initial lists commit.
 * --profile runs instrumented copies separately; no release timings are profiled.
 */
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),http=require('node:http'),cp=require('node:child_process'),assert=require('node:assert/strict'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),baseline='401d1f2a947d77a2106e0d313d87eb5ae88f0169',profile=process.argv.includes('--profile');
const files=['cicada-ui.mjs','cicada-ui-buffers.mjs','cicada-ui-lists.mjs','cicada-compact.mjs'],assets=new Map();
function instrument(file,s){
 const replace=(from,to)=>{assert(s.includes(from),file+' '+from);s=s.replace(from,to);};
 if(file==='cicada-ui.mjs'){
  replace('      let incoming;', '      let t=performance.now(),incoming;');
  replace('      listHost?.start(slots,hit);','      listHost?.start(slots,hit); window.tick("input",t);t=performance.now();');
  replace('      const outgoing=outputText.map(p=>{','      window.tick("wasm",t);t=performance.now();const outgoing=outputText.map(p=>{');
  replace('      const updates=listHost?.staged(slots,loans);','      window.tick("textOutput",t);t=performance.now();const updates=listHost?.staged(slots,loans);window.tick("stage",t);t=performance.now();');
  replace('      listHost?.publish(updates);','      listHost?.publish(updates);window.tick("publish",t);');
 }
 if(file==='cicada-ui-lists.mjs'){
  replace('      owned(p);','      let t=performance.now();owned(p);window.tick("scope",t);t=performance.now();');
  replace('seen=new Set(),items=[];','seen=new Set(),items=[];window.tick("copy",t);t=performance.now();');
  replace('      changes.push([p,items]);','      changes.push([p,items]);window.tick("decode",t);');
 }
 return s;
}
for(const f of files){
 let b=cp.execFileSync('git',['show',baseline+':web/'+f],{cwd:root,encoding:'utf8'});
 assets.set('/old/'+f,[profile?instrument(f,b):b,'text/javascript']);
 assets.set('/new/'+f,[fs.readFileSync(path.join(root,'web',f)),'text/javascript']);
}
assets.set('/queue.wasm',[fs.readFileSync(path.join(root,'examples/web-reading-queue/queue.wasm')),'application/wasm']);
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'cicada-list-check-'));
try {
 const output=path.join(temp,'test.wasm');
 cp.execFileSync(process.env.PYTHON||'python3',['cicada.py','wasm','tests/ui_list_mutation.cicada','--web-ui','--web-compact','--web-layout','init=u32,u8','--ui-prelude','--web-opt-ranges','--export','init','--export','event','-o',output],{cwd:root});
 assets.set('/test.wasm',[fs.readFileSync(output),'application/wasm']);
} finally {fs.rmSync(temp,{recursive:true,force:true});}
assets.set('/reference.mjs',[fs.readFileSync(path.join(root,'benchmarks/web-reading-queue/reference.mjs')),'text/javascript']);
const server=http.createServer((req,res)=>{
 if(req.url==='/'){res.writeHead(200,{'Content-Type':'text/html'});return res.end('<!doctype html><meta charset=utf-8><title>Benchmark</title><main></main>');}
 const a=assets.get(req.url);if(!a){res.writeHead(404);return res.end();}res.writeHead(200,{'Content-Type':a[1]});res.end(a[0]);
});
async function timing(page,profile){
 return page.evaluate(async profile=>{
  const old=await import('/old/cicada-ui.mjs'),next=await import('/new/cicada-ui.mjs'),{mountQueue}=await import('/reference.mjs'),source=await(await fetch('/queue.wasm')).arrayBuffer();
  const profileTotals={};window.tick=(k,t)=>{const a=(profileTotals[k]??={ms:0,calls:0});a.ms+=performance.now()-t;a.calls++;};
  const reduce=z=>{const a=z.slice().sort((a,b)=>a-b);return (a[a.length/2-1]+a[a.length/2])/2;};
  const out=[];
  for(const n of [64,256]){
   const titles=Array.from({length:n},(_,i)=>(i%2?'Light':'Stone')+' / '+String(i).padStart(3,'0')+(i%3?' — field notes':' — 京都')).join('\n');
   const src=new TextEncoder().encode(titles);
   const make=()=>{const el=document.createElement('main');el.hidden=true;el.innerHTML='<input type="text" autocomplete="off" data-ci="1 input utf8-input"><button type="button" data-ci="2 click">Reset</button><ul data-ci="3 list" tabindex="-1"></ul><span data-ci="4 text"></span><small id="message"></small>';
    document.body.append(el);return {el,q:el.querySelector('input'),ul:el.querySelector('ul'),reset:el.querySelector('button'),count:el.querySelector('span')};};
   const opt={state:Array(5).fill(0n),buffers:[{storage:'u8',data:src},{storage:'u8',length:128},{storage:'u8',length:n},{storage:'u32',length:n*5},{storage:'u8',length:src.length+6}],
    textBuffers:[{id:1,slot:1,lengthState:0,direction:'input'}],lists:[{id:3,columns:2,actions:['Pin / unpin','Remove'],rowsSlot:3,bytesSlot:4,countState:1,bytesState:2,keyState:3,actionState:4}],
    onError:e=>{throw e;},onTextError:e=>{throw e;}};
   const mount=[x=>old.mountUI(x.el,source,opt),x=>next.mountUI(x.el,source,opt),x=>mountQueue(x.el,titles)];
   const panels=[make(),make(),make()],apps=[],firstMount=[];
   for(let i=0;i<3;i++){const t=performance.now();apps[i]=await mount[i](panels[i]);firstMount.push(performance.now()-t);}
   const mounts=[[],[],[]];
   for(let k=0;k<16;k++)for(const i of [k%3,(k+1)%3,(k+2)%3]){
    const p=make(),t=performance.now(),app=await mount[i](p);
    mounts[i].push(performance.now()-t);app.destroy();p.el.remove();
   }
   out.push({n,caseName:'freshMount',firstMountMs:firstMount,medianMs:mounts.map(reduce),samples:mounts,
    scope:'New attached list and instance with preloaded code and bytes, including Wasm compilation/instantiation and initial DOM publication, not network/paint. Repeated mounts may benefit from engine caches.'});
   function query(x,s){x.q.value=s;x.q.dispatchEvent(new Event('input',{bubbles:true}));}
   const snap=x=>JSON.stringify([x.count.textContent,...Array.from(x.ul.children,r=>Array.from(r.children,c=>c.textContent))]);
   function same(){const a=panels.map(snap);if(a.some(v=>v!==a[0]))throw Error('Mismatch');}
   same();
   const terms=['','Light','Light / 1','京都','Stone',''];
   const cases={noChange:(x,i)=>query(x,''),search:(x,i)=>query(x,terms[i%6]),reorder:(x,i)=>x.ul.children[(i*17)%n].children[2].click()};
   for(const [caseName,fn] of Object.entries(cases)){
    for(const x of panels){query(x,'');x.reset.click();}
    const batch=(x,count=36)=>{const t=performance.now();for(let i=0;i<count;i++)fn(x,i);return (performance.now()-t)/count;};
    for(let i=0;i<12;i++){for(const x of panels)batch(x);same();}
    const values=[[],[],[]];for(const k of Array.from({length:24},(_,i)=>i)){
     for(const i of [k%3,(k+1)%3,(k+2)%3])values[i].push(batch(panels[i]));same();
    }
    out.push({n,caseName,medianMs:values.map(reduce),pairedWins:values[1].filter((v,i)=>v<values[0][i]).length,samples:values});
   }
   for(const app of apps)app.destroy();for(const p of panels)p.el.remove();
  }
  return {out,profileTotals:profile?profileTotals:null};
 },profile);
}
async function safety(page){
 return page.evaluate(async()=>{
  const {mountUI}=await import('/new/cicada-ui.mjs'),bytes=await(await fetch('/test.wasm')).arrayBuffer();
  const checked=[];
  for(const test of ['cache','synchronous-child','synchronous-button','detached-return','foreign-comment','external-write','after-delivery','record-overflow','focus-callback']){
   const root=document.createElement('main');root.innerHTML='<ul tabindex="-1" data-ci="1 list"></ul>'+Array.from({length:6},(_,i)=>'<button type="button" data-ci="'+(i+2)+' click">Action</button>').join('');
   document.body.append(root);const list=root.querySelector('ul'),buttons=root.querySelectorAll(':scope > button'),errors=[];
   const app=await mountUI(root,bytes,{layout:[['list',1,2,32,1,['Pin']]],onError:e=>errors.push(e.message)});
   const row=list.children[0],field=row.children[0],action=row.children[1];
   const ensure=(b,msg)=>{if(!b)throw Error(test+': '+msg);};const valid=()=>app.mounted&&errors.length===0;
   const invalid=()=>ensure(!app.mounted&&errors.length===1,'did not reject mutation');
   const values=()=>Array.from(list.children,r=>r.children[0].textContent).join(',');
   buttons[5].click();ensure(valid()&&values()==='A,B','initial/cache baseline');
   if(test==='cache'){
    buttons[0].click();ensure(valid()&&values()==='C,B'&&list.children[0]===row,'stale same-length text');
    buttons[4].click();ensure(valid()&&values()==='AB','stale changed span/key');
    buttons[5].click();ensure(valid()&&values()==='A,B','restore');
    buttons[1].click();invalid();
   }else if(test==='synchronous-child'){
    const child=document.createElement('strong');child.textContent='A';field.replaceChildren(child);buttons[5].click();invalid();
   }else if(test==='synchronous-button'){
    action.type='submit';action.click();invalid();
   }else if(test==='detached-return'){
    row.remove();action.textContent='bad';list.prepend(row);buttons[5].click();invalid();
   }else if(test==='foreign-comment'){
    list.append(document.createComment('unexpected'));buttons[5].click();invalid();
   }else if(test==='external-write'){
    field.textContent='external';buttons[5].click();ensure(valid()&&values()==='A,B','did not restore literal');
   }else if(test==='after-delivery'){
    action.textContent='bad';await new Promise(r=>setTimeout(r,0));buttons[5].click();invalid();
   }else if(test==='record-overflow'){
    for(let i=0;i<4200;i++)field.textContent=String(i);
    action.type='submit';buttons[5].click();invalid();
   }else if(test==='focus-callback'){
    // A trusted page can mutate a list during a synchronous browser focus
    // event. Its records must not be cleared as if only our own writes occurred.
    action.focus();let fired=false;action.addEventListener('blur',()=>{fired=true;const fake=document.createElement('li');list.append(fake);},{once:true});
    buttons[3].click(); // empty the list, triggering blur
    ensure(fired,'browser did not deliver blur');buttons[5].click();invalid();
   }
   app.destroy();root.remove();checked.push(test);
  }
  // High-churn list mode temporarily disables observation and must revert
  // to the complete scope scan, including a mutation before the next event.
  const root=document.createElement('main');
  root.innerHTML='<input type="text" autocomplete="off" data-ci="1 input utf8-input"><button data-ci="2 click" type="button">Reset</button><ul data-ci="3 list"></ul><span data-ci="4 text"></span>';
  document.body.append(root);const src=new TextEncoder().encode(Array.from({length:32},(_,i)=>'title '+i).join('\n')),errors=[];
  const app=await mountUI(root,'/queue.wasm',{layout:[src,['input',1,128],['u8',32],['list',3,32,src.length+6,2,['Pin','Remove']]],onError:e=>errors.push(e.message)});
  const input=root.querySelector('input'),list=root.querySelector('ul');
  const query=value=>{input.value=value;input.dispatchEvent(new Event('input',{bubbles:true}));};
  query('not found');query('');if(!app.mounted||list.children.length!==32)throw Error('churn recovery');
  list.children[0].children[2].type='submit';query('title');
  if(app.mounted||errors.length!==1)throw Error('unobserved churn failed scope check');
  root.remove();checked.push('high-churn-scope-fallback');
  return checked;
 });
}
(async()=>{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));let b;
 try{
  b=await chromium.launch({executablePath:process.env.CICADA_CHROMIUM||undefined,headless:true,args:['--no-sandbox']});
  const p=await b.newPage();await p.goto('http://127.0.0.1:'+server.address().port);
  const safetyChecks=profile?null:await safety(p);
  const result={baseline,browser:await b.version(),safetyChecks,order:['original','candidate','ordinary JS'],...(await timing(p,profile))};
  console.log(JSON.stringify(result,null,2));if(process.env.CICADA_RECEIPT)fs.writeFileSync(process.env.CICADA_RECEIPT,JSON.stringify(result,null,2)+'\n');
 }finally{await b?.close();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1;});
