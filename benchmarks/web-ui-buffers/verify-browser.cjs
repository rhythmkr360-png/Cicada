/** Browser verification for the actual offline and modular demo. Optional
 * timing compares complete synchronous target-change handlers, not paint.
 * CICADA_CHROMIUM=... CICADA_RECEIPT=... node benchmarks/web-ui-buffers/verify-browser.cjs
 */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),
  cp=require('node:child_process'),http=require('node:http'),crypto=require('node:crypto'),
  {pathToFileURL}=require('node:url'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),demo=path.join(root,'examples/web-frame-budget');
const read=p=>fs.readFileSync(p),sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const assets=new Map(Object.entries({
  '/examples/web-frame-budget/':[path.join(demo,'index.html'),'text/html'],
  '/examples/web-frame-budget/frame.wasm':[path.join(demo,'frame.wasm'),'application/wasm'],
  '/web/cicada-ui.mjs':[path.join(root,'web/cicada-ui.mjs'),'text/javascript'],
  '/web/cicada-ui-buffers.mjs':[path.join(root,'web/cicada-ui-buffers.mjs'),'text/javascript'],
  '/web/cicada-compact.mjs':[path.join(root,'web/cicada-compact.mjs'),'text/javascript'],
  '/reference.mjs':[path.join(__dirname,'reference.mjs'),'text/javascript'],
}));
const server=http.createServer((req,res)=>{
  const a=assets.get(req.url);if(!a){res.writeHead(404);res.end();return;}
  res.writeHead(200,{'Content-Type':a[1],'Cache-Control':'no-store'});res.end(read(a[0]));
});
const url=()=>`http://127.0.0.1:${server.address().port}`,route='/examples/web-frame-budget/';
function expected(values,fps){
  const b=[0,0,0,0];for(const value of values)b[Math.min(3,Math.ceil(value*fps/1e6)-1)]++;
  const sum=values.reduce((a,v)=>a+v,0),n=values.length;
  return [(1e6*n/sum).toFixed(1),(sum/n/1000).toFixed(2),(Math.max(...values)/1000).toFixed(2),n-b[0],n,...b,values.filter(v=>Math.abs(v*fps-1e6)<=fps).length,values.filter(v=>v*fps>1e6+fps).length].map(String);
}
const snap=p=>p.evaluate(()=>['fps','mean','worst','missed','count','b0','b1','b2','b3','near','late'].map(id=>document.getElementById(id).textContent));
async function testPage(browser,offline,mobile){
  const p=await browser.newPage(mobile?{viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2}:{viewport:{width:1120,height:820}});
  const requests=[],errors=[],mode=offline?'offline':'served';
  try{
    p.on('pageerror',e=>errors.push(e.message));
    await p.route('**/*',r=>{
      const s=r.request().url();if(s.startsWith('file:')||s.startsWith('data:'))return r.continue();
      requests.push(s);return s.startsWith(url()+'/')?r.continue():r.abort();
    });
    await p.goto(offline?pathToFileURL(path.join(demo,'standalone.html')).href:url()+route);
    await p.waitForFunction(()=>!document.querySelector('#controls').disabled);
    const upload=async(name,data)=>{
      await p.locator('#file').setInputFiles({name,mimeType:'text/plain',buffer:Buffer.from(data)});
      await p.waitForFunction(n=>document.getElementById('source').textContent==='Local trace: '+n&&!document.getElementById('file').disabled,name);
    };
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert(await p.evaluate(()=>['file','target','skip'].every(id=>document.getElementById(id).labels.length)));
    const seed=[28300,24000,18700,16000,16000,17000,15000,16667,16500,17500,16000,16000,16667,32200,40000,16500,52000,15500];
    assert.deepEqual(await snap(p),expected(seed,60));
    const target=p.locator('#target'),skip=p.locator('#skip'),reset=p.locator('#reset');
    await target.focus();await target.press('ArrowUp');assert.deepEqual(await snap(p),expected(seed,61));
    if(mobile)await skip.tap();else await skip.check();assert.deepEqual(await snap(p),expected(seed.slice(10),61));
    if(mobile)await reset.tap();else await reset.click();assert.deepEqual(await snap(p),expected(seed,60));
    const values=[1,19999,20000,20001,39999,40000,40001,59999,60000,60001,1000000];
    await upload('edges.txt','\uFEFF'+values.map(v=>(v/1000).toFixed(3)).join('\r\n'));
    await target.fill('50');assert.deepEqual(await snap(p),expected(values,50));
    // A rounded timestamp difference is not necessarily a dropped refresh.
    for(const [name,fps,values,want] of [
      ['steady60',60,Array(600).fill(16667),[600,600,0]],
      ['steady120',120,Array.from({length:1200},(_,i)=>[8333,8334,8333][i%3]),[400,1200,0]],
      ['slow60',60,[16667,33333],[2,1,1]],['slow120',120,[8333,16667],[1,1,1]],
      ['inclusive',50,[19998,19999,20000,20001,20002],[2,3,1]]
    ]){
      await upload(name+'.txt',values.map(v=>(v/1000).toFixed(3)).join('\n'));await target.fill(String(fps));
      const actual=await snap(p);assert.deepEqual(actual,expected(values,fps));
      assert.deepEqual([actual[3],actual[9],actual[10]],want.map(String));
    }
    await upload('edges-again.txt',values.map(v=>(v/1000).toFixed(3)).join('\n'));
    await target.fill('1.5');assert.equal(await target.getAttribute('aria-invalid'),'true');assert.deepEqual(await snap(p),Array(11).fill('—'));
    await target.fill('');assert.equal(await target.getAttribute('aria-invalid'),'true');
    await target.fill('240');assert.deepEqual(await snap(p),expected(values,240));
    await upload('broken.txt','16.5\n1e3');assert.match(await p.locator('#status').innerText(),/Invalid trace/);
    assert.deepEqual(await snap(p),Array(11).fill('—'));
    await upload('bad-utf8.txt',Uint8Array.of(49,10,192,128));assert.match(await p.locator('#status').innerText(),/Invalid trace/);
    await upload('small.txt','16.666');await skip.check();assert.match(await p.locator('#status').innerText(),/No frames/);await reset.click();
    await upload('limit.txt','1\n'.repeat(32769));assert.match(await p.locator('#status').innerText(),/Too many frames/);
    const large=Array.from({length:32768},(_,i)=>1000+((i*12347+57)%80000));
    await upload('full.txt',large.map(v=>(v/1000).toFixed(3)).join('\n'));
    for(const t of [1,30,60,90,120,144,240]){
      await target.fill(String(t));assert.deepEqual(await snap(p),expected(large,t));
    }
    await target.fill('60');await skip.check();assert.deepEqual(await snap(p),expected(large.slice(10),60));await reset.click();
    const before=await snap(p);await p.locator('#file').setInputFiles({name:'large.txt',mimeType:'text/plain',buffer:Buffer.alloc(262145,49)});
    await p.waitForFunction(()=>document.getElementById('load').textContent.includes('Maximum file size'));
    assert.deepEqual(await snap(p),before);
    if(process.env.CICADA_PREVIEW&&mobile&&offline)await p.screenshot({path:process.env.CICADA_PREVIEW,fullPage:true});
    assert.deepEqual(errors,[]);const paths=requests.map(s=>new URL(s).pathname);
    assert.deepEqual(paths.sort(),offline?[]:[route,route+'frame.wasm','/web/cicada-ui.mjs','/web/cicada-ui-buffers.mjs','/web/cicada-compact.mjs'].sort());
    return {mode,mobile,seedFrames:18,boundaryCases:11,maxFrames:32768,maxFrameTargets:7,largeFileRejectedWithoutDataLoss:true,
      roundedClockFixtures:5,realFileImport:true,invalidAndRecovery:true,keyboardAndPointer:true,unexpectedRequests:0};
  }finally{await p.close();}
}
async function timing(browser){
 const p=await browser.newPage({viewport:{width:1120,height:820}});
 try{
  await p.goto(url()+route);await p.waitForFunction(()=>!document.getElementById('controls').disabled);
  return await p.evaluate(async()=>{
    const {reference}=await import('/reference.mjs'),{mountUI,prepareUIModule}=await import('/web/cicada-ui.mjs');
    const m=await prepareUIModule('./frame.wasm'),n=32768,values=Array.from({length:n},(_,i)=>1000+((i*12347+57)%80000));
    const source=new TextEncoder().encode(values.map(v=>(v/1000).toFixed(3)).join('\n')),texts=['—','ready','bad data','too many','bad target','empty'];
    const clone=()=>{
      const root=document.getElementById('app').cloneNode(true);root.removeAttribute('id');
      for(const el of root.querySelectorAll('[id]'))el.removeAttribute('id');root.hidden=true;document.body.append(root);
      const dom=new Map(Array.from(root.querySelectorAll('[data-ci]'),e=>[Number(e.getAttribute('data-ci').split(' ')[0]),e]));
      return {root,dom};
    };
    const w=clone(),j=clone(),state=[0];
    const app=await mountUI(w.root,m,{texts,state:[0n],buffers:[{storage:'u8',data:source},{storage:'u32',length:n},{storage:'u32',length:4}],onError:e=>{throw e;}});
    const js=reference({num:id=>j.dom.get(id).valueAsNumber,setNum:(id,x)=>j.dom.get(id).valueAsNumber=x,flag:id=>j.dom.get(id).checked,
      setFlag:(id,v)=>j.dom.get(id).checked=v,label:(id,k)=>(j.dom.get(id).textContent=texts[k],0),
      display:(id,v,d)=>(j.dom.get(id).textContent=v.toFixed(d),0),invalid:(id,v)=>v?j.dom.get(id).setAttribute('aria-invalid','true'):j.dom.get(id).removeAttribute('aria-invalid'),
      memory:id=>state[id],remember:(id,v)=>state[id]=v});
    const us=new Uint32Array(n),bins=new Uint32Array(4);js.init(source,us,bins);
    const fire=()=>js.event(1,1,source,us,bins);
    j.dom.get(1).addEventListener('input',fire);
    const run=(which,fps)=>{const t=which.dom.get(1);t.value=String(fps);t.dispatchEvent(new Event('input',{bubbles:true}));};
    function same(){for(const id of [10,11,12,13,14,15,16,17,18,19,20,21])if(w.dom.get(id).textContent!==j.dom.get(id).textContent)throw new Error('benchmark outputs differ');}
    const targets=[30,45,60,75,90,120,144,240];
    for(let i=0;i<64;i++){const v=targets[i%8];run(w,v);run(j,v);same();}
    function batch(which,k){const start=performance.now();for(let i=0;i<32;i++)run(which,targets[(i+k)%8]);return (performance.now()-start)/32;}
    const wasm=[],jsTimes=[];for(let k=0;k<20;k++){
      if(k%2){jsTimes.push(batch(j,k));wasm.push(batch(w,k));}else{wasm.push(batch(w,k));jsTimes.push(batch(j,k));}same();
    }
    function median(xs){const a=xs.slice().sort((x,y)=>x-y),m=Math.floor(a.length/2);return a.length%2?a[m]:(a[m-1]+a[m])/2;}
    const round=v=>Number(v.toFixed(5)),result={frames:n,pairedRounds:20,eventsPerBatch:32,
      cicadaMedianMs:round(median(wasm)),jsMedianMs:round(median(jsTimes)),pairedMedianJSOverCicada:round(median(wasm.map((v,i)=>jsTimes[i]/v))),
      cicadaPairedWins:wasm.filter((x,i)=>x<jsTimes[i]).length,cicadaSamplesMs:wasm.map(round),jsSamplesMs:jsTimes.map(round),
      scope:'Warm synchronous input dispatch, array analysis and text writes to attached hidden panels. Excludes parsing, paint/layout, startup, and real-device performance.'};
    app.destroy();j.dom.get(1).removeEventListener('input',fire);w.root.remove();j.root.remove();return result;
  });
 }finally{await p.close();}
}
async function timeFile(browser){
 const p=await browser.newPage();
 try{
  await p.goto(url()+route);await p.waitForFunction(()=>!document.getElementById('controls').disabled);
  return await p.evaluate(async()=>{
    const n=32768,data=new TextEncoder().encode(Array.from({length:n},(_,i)=>((1000+(i*12347+57)%80000)/1000).toFixed(3)).join('\n')),
      picker=document.getElementById('file'),label=document.getElementById('source'),samples=[];
    for(let i=0;i<15;i++){
      const name='in-memory-'+i+'.txt',dt=new DataTransfer();
      dt.items.add(new File([data],name,{type:'text/plain'}));picker.files=dt.files;
      const elapsed=await new Promise((resolve,reject)=>{
        const ob=new MutationObserver(()=>{
          if(label.textContent!=='Local trace: '+name)return;
          const delta=performance.now()-start;
          clearTimeout(timer);ob.disconnect();
          if(picker.disabled||document.getElementById('controls').disabled||document.getElementById('count').textContent!==String(n))reject(new Error('file result not ready'));
          else resolve(delta);
        });
        const timer=setTimeout(()=>{ob.disconnect();reject(new Error('file analysis timed out'));},10000);
        ob.observe(label,{childList:true});const start=performance.now();picker.dispatchEvent(new Event('change'));
      });
      if(i>=3)samples.push(elapsed);
    }
    const sorted=samples.slice().sort((a,b)=>a-b),round=x=>Number(x.toFixed(3));
    return {frames:n,fileBytes:data.length,warmups:3,measured:samples.length,medianMs:round((sorted[5]+sorted[6])/2),samplesMs:samples.map(round),
      scope:'Synthetic in-memory File change event to first checked DOM result. Includes File.arrayBuffer, controller teardown, new Wasm instance, input copies, Cicada parsing, analysis and DOM writes. Excludes initial compile, picker, disk I/O, layout, paint and real-device performance. No JS comparator.'};
  });
 }finally{await p.close();}
}
async function main(){
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 let browser;
 try{
  browser=await chromium.launch({executablePath:process.env.CICADA_CHROMIUM||undefined,headless:true,args:['--no-sandbox']});
  const checks=[];for(const offline of [true,false])for(const mobile of [false,true])checks.push(await testPage(browser,offline,mobile));
  const perf=await timing(browser),fileOpen=await timeFile(browser),sources=[path.join(demo,'frame.cicada'),path.join(__dirname,'reference.mjs'),...['web-frame-budget.nproj','packages/text/text.cicada','packages/web-ui/ui.cicada','web-frame-budget.nlock','packages/apps/text-inspect.cicada','packages/text-inspect.nproj'].map(f=>path.join(root,f))];
  const tokens=JSON.parse(cp.execFileSync(process.env.PYTHON||'python3',['-c',
    'import json,pathlib,sys,tiktoken;print(json.dumps([{enc:len(tiktoken.get_encoding(enc).encode(pathlib.Path(p).read_text())) for enc in ("o200k_base","cl100k_base")} for p in sys.argv[1:]]))',...sources],{encoding:'utf8'}));
  const files=Object.fromEntries(['frame.cicada','frame.wasm','index.html','standalone.html'].map(f=>{const data=read(path.join(demo,f));return [f,{bytes:data.length,sha256:sha(data)}];}));
  const counts=sources.map((p,i)=>({path:path.relative(root,p),bytes:read(p).length,...tokens[i]}));
  const receipt={browser:await browser.version(),tests:checks,files,controllerSource:counts.slice(0,2),otherSource:counts.slice(2),performance:perf,fileOpen};
  console.log(JSON.stringify(receipt,null,2));if(process.env.CICADA_RECEIPT)fs.writeFileSync(process.env.CICADA_RECEIPT,JSON.stringify(receipt,null,2)+'\n');
 }finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
