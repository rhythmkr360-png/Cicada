/** Real Chromium interaction, scoped DOM safety and source-token receipt.
 * CICADA_CHROMIUM=/path/to/chromium CICADA_RECEIPT=verification.json node benchmarks/web-ui/verify-browser.cjs
 */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),
      http=require('node:http'),os=require('node:os'),cp=require('node:child_process'),
      crypto=require('node:crypto'),{pathToFileURL}=require('node:url'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),demo=path.join(root,'examples/web-bill'),tmp=fs.mkdtempSync(path.join(os.tmpdir(),'cicada-ui-'));
const bytes=p=>fs.readFileSync(p),sha=b=>crypto.createHash('sha256').update(b).digest('hex');
const probe=path.join(tmp,'probe.cicada'),probeWasm=path.join(tmp,'probe.wasm');
fs.writeFileSync(probe,`:names
@1:init()i=0
@2:event(id,k)i{
 ?id==2:label(1,0);:?id==3:setNum(4,90.0);:?id==5:label(99,0);
 ^0;
}
`);
cp.execFileSync(process.env.PYTHON||'python3',[path.join(root,'cicada.py'),'wasm',probe,'--web-ui','--ui-prelude','--export','init','--export','event','-o',probeWasm]);
const routes=new Map([
 ['/examples/web-bill/',[bytes(path.join(demo,'index.html')),'text/html']],
 ['/examples/web-bill/split.wasm',[bytes(path.join(demo,'split.wasm')),'application/wasm']],
 ['/web/cicada-ui.mjs',[bytes(path.join(root,'web/cicada-ui.mjs')),'text/javascript']],
 ['/probe.wasm',[bytes(probeWasm),'application/wasm']],
]);
const server=http.createServer((req,res)=>{
 const r=routes.get(req.url);if(!r){res.writeHead(404);res.end();return;}
 res.writeHead(200,{'Content-Type':r[1],'Cache-Control':'no-store'});res.end(r[0]);
});
// Independent exact arithmetic reference for the valid decimal cases.
function expected(cents,people,tip,service){
 const t=Math.floor((cents*tip+50)/100),fee=service?Math.floor((cents*5+50)/100):0,total=cents+t+fee,each=Math.floor(total/people),extra=total%people;
 return {base:cents,gratuity:t,fee,total,each,extra,high:each+1};
}
async function snapshot(page){
 return page.evaluate(()=>{
   const text=id=>document.querySelector('#'+id).textContent,paise=id=>Math.round(Number(text(id))*100);
   return {base:paise('base'),gratuity:paise('gratuity'),fee:paise('fee'),total:paise('total'),each:paise('each'),
     extra:document.querySelector('#extra').hidden?0:Number(text('extraPeople')),
     high:document.querySelector('#extra').hidden?null:paise('extraEach'),
     status:text('status'),aria:[...document.querySelectorAll('[aria-invalid="true"]')].map(x=>x.id)};
 });
}
function compare(s,cents,people,tip,service){
 const e=expected(cents,people,tip,service);
 for(const k of ['base','gratuity','fee','total','each','extra'])assert.equal(s[k],e[k],k);
 assert.equal(s.high,e.extra?e.high:null);assert.equal(s.each*people+s.extra,s.total);assert.deepEqual(s.aria,[]);
}
async function inspect(browser,mode,url,mobile){
 const page=await browser.newPage(mobile?{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}:
     {viewport:{width:1120,height:820}}),errors=[],network=[];
 try{
  page.on('pageerror',e=>errors.push(e.message));await page.route('**/*',r=>{
   const u=r.request().url();if(u.startsWith('file:')||u.startsWith('data:'))return r.continue();network.push(u);
   return u.startsWith('http://127.0.0.1:'+server.address().port+'/')?r.continue():r.abort();
  });
  await page.goto(url);await page.waitForFunction(()=>!document.querySelector('#controls').disabled,{},{timeout:10000});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert(await page.evaluate(()=>['bill','people','tip','service'].every(id=>document.getElementById(id).labels.length>0)));
  const initial=await snapshot(page);compare(initial,120000,3,10,false);
  const tip=page.locator('#tip');await tip.focus();await tip.press('ArrowRight');assert.equal(await tip.inputValue(),'11');
  compare(await snapshot(page),120000,3,11,false);
  const box=await tip.boundingBox();if(mobile)await page.touchscreen.tap(box.x+box.width*.68,box.y+box.height/2);
  else await page.mouse.click(box.x+box.width*.68,box.y+box.height/2);
  let chosen=Number(await tip.inputValue());assert(chosen>11&&chosen<=30);
  await page.locator('#toggle').click();assert.equal(await tip.inputValue(),'0');compare(await snapshot(page),120000,3,0,false);
  assert.equal(await page.locator('#toggleText').innerText(),'Restore tip');
  await page.locator('#toggle').click();assert.equal(Number(await tip.inputValue()),chosen);compare(await snapshot(page),120000,3,chosen,false);
  const serv=page.locator('#service');if(mobile)await serv.tap();else await serv.check();
  assert(await serv.isChecked());compare(await snapshot(page),120000,3,chosen,true);
  await page.locator('#bill').fill('0.01');await page.locator('#people').fill('3');await tip.fill('0');await serv.uncheck();
  let tiny=await snapshot(page);compare(tiny,1,3,0,false);assert.equal(tiny.each,0);assert.equal(tiny.high,1);
  await page.locator('#bill').fill('1.005');let invalid=await snapshot(page);assert.deepEqual(invalid.aria,['bill']);assert.match(invalid.status,/two decimal/);
  await page.locator('#bill').fill('100');await page.locator('#people').fill('2.5');invalid=await snapshot(page);
  assert.deepEqual(invalid.aria,['people']);assert.match(invalid.status,/whole people/);
  await page.locator('#people').fill('');assert.equal(await page.locator('#each').innerText(),'—');
  await page.locator('#reset').click();compare(await snapshot(page),120000,3,10,false);
  let rng=1234567;const random=()=>rng=(Math.imul(rng,1664525)+1013904223)>>>0;
  for(let i=0;i<20;i++){
   const c=random()%100000001,n=random()%100+1,t=random()%31,f=Boolean(random()&1);
   await page.locator('#bill').fill((c/100).toFixed(2));await page.locator('#people').fill(String(n));await tip.fill(String(t));await serv.setChecked(f);
   compare(await snapshot(page),c,n,t,f);
  }
  await page.locator('#reset').click();compare(await snapshot(page),120000,3,10,false);
  if(process.env.CICADA_PREVIEW&&mobile&&mode==='offline')await page.screenshot({path:process.env.CICADA_PREVIEW,fullPage:true});
  assert.deepEqual(errors,[]);
  if(mode==='offline')assert.deepEqual(network,[]);
  else assert.deepEqual(network.map(u=>new URL(u).pathname).sort(),
    ['/examples/web-bill/','/examples/web-bill/split.wasm','/web/cicada-ui.mjs'].sort());
  return {mode,mobile,initial,tiny,randomizedCases:20,typedAndTouch:true,ariaInvalidVerified:true,labelsVerified:true,unexpectedRequests:0};
 }finally{await page.close();}
}
async function safety(browser,url){
 const p=await browser.newPage({viewport:{width:900,height:800}}),network=[];
 try{
  await p.route('**/*',r=>{const u=r.request().url();network.push(u);
   return u.startsWith('http://127.0.0.1:'+server.address().port+'/')?r.continue():r.abort();});
  await p.goto(url);await p.waitForFunction(()=>!document.querySelector('#controls').disabled);
  const result=await p.evaluate(async()=>{
   const {mountUI}=await import('/web/cicada-ui.mjs'),mod=await WebAssembly.compile(await (await fetch('/probe.wasm')).arrayBuffer()),
       literal='<img src="https://example.invalid/forbidden.png" onerror="window.bad=1">',checks=[];
   function make(){
    const root=document.createElement('section');document.body.append(root);
    const el=(tag,decl)=>{const a=document.createElement(tag);a.setAttribute('data-ci',decl);root.append(a);return a;};
    const text=el('span','1 text'),btn=el('button','2 click'),write=el('button','3 click'),
       range=el('input','4 number write-number'),missing=el('button','5 click');
    btn.type=write.type=missing.type='button';range.type='range';range.max='30';range.value='15';
    return {root,text,btn,write,range,missing};
   }
   function ok(cond,label){if(!cond)throw new Error(label);checks.push(label);}
   async function rejects(fn){try{await fn();return false;}catch{return true;}}
   const x=make(),errors=[],ctrl=await mountUI(x.root,mod,{texts:[literal],onError:e=>errors.push(e.message)});
   ok(await rejects(()=>mountUI(x.root,mod,{texts:[literal]})),'duplicate root denied');
   x.btn.click();ok(x.text.textContent===literal&&x.text.childElementCount===0&&!window.bad,'literal text does not insert markup');
   x.write.click();ok(x.range.value==='15'&&!ctrl.mounted&&errors.length===1,'invalid write leaves input unchanged and unmounts');
   x.btn.click();ok(errors.length===1,'listeners removed after error');
   const remount=await mountUI(x.root,mod,{texts:['new'],onError:e=>errors.push(e.message)});
   const outside=document.createElement('div');document.body.append(outside);outside.append(x.text);
   x.btn.click();ok(!remount.mounted&&x.text.textContent===literal,'moved target cannot be written');
   x.root.remove();outside.remove();
   const y=make(),b=await mountUI(y.root,mod,{texts:['bound'],onError:e=>errors.push(e.message)});
   y.text.setAttribute('data-ci','99 text');y.missing.click();ok(!b.mounted&&y.text.textContent==='','changed ID does not grant access');
   y.root.remove();
   const z=make(),c=await mountUI(z.root,mod,{texts:['text'],onError:e=>errors.push(e.message)});
   z.range.type='password';z.write.click();ok(!c.mounted&&z.range.value==='15','changed sensitive input denied');
   z.root.remove();
   const w=make(),d=await mountUI(w.root,mod,{texts:['x'],onError:e=>errors.push(e.message)});
   w.root.remove();w.btn.click();ok(!d.mounted&&w.text.textContent==='','detached root denied');
   const bad=document.createElement('div');document.body.append(bad);
   const pwd=document.createElement('input');pwd.type='password';pwd.setAttribute('data-ci','1 number');bad.append(pwd);
   ok(await rejects(()=>mountUI(bad,mod)),'password binding denied at mount');bad.remove();
   return checks;
  });
  assert(network.every(u=>u.startsWith('http://127.0.0.1:'+server.address().port+'/')));
  return {checks:result,unexpectedRequests:0};
 }finally{await p.close();}
}
function sourceSizes(){
 const script=`
import json,sys,pathlib,tiktoken
import wasm_backend as wb
src=pathlib.Path('examples/web-bill/split.cicada').read_text()
js=pathlib.Path('benchmarks/web-ui/reference.mjs').read_text()
used=set(json.loads(sys.argv[1]))
lines=[]
for i,(alias,symbol) in enumerate(wb.UI_PRELUDE):
 if symbol not in used:continue
 args,ret=wb.UI[symbol];params=','.join(f'v{j}:{t}' for j,t in enumerate(args))
 lines.append(f'@{wb.UI_PRELUDE_BASE+i}:{alias}({params}){ret}=extern("cicada.ui","{symbol}")')
explicit=src.replace(':names',':names\\n'+'\\n'.join(lines),1)
result={}
for name,text in [('cicada_with_prelude',src),('cicada_explicit_declarations',explicit),('matched_js_reference',js)]:
 result[name]={'utf8Bytes':len(text.encode()),**{e:len(tiktoken.get_encoding(e).encode(text)) for e in ('o200k_base','cl100k_base')}}
print(json.dumps(result))
`;
 const imports=WebAssembly.Module.imports(new WebAssembly.Module(bytes(path.join(demo,'split.wasm')))).map(x=>x.name);
 return JSON.parse(cp.execFileSync(process.env.PYTHON||'python3',['-c',script,JSON.stringify(imports)],{cwd:root,encoding:'utf8'}));
}
(async()=>{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));let url='http://127.0.0.1:'+server.address().port+'/examples/web-bill/',
   offline=pathToFileURL(path.join(demo,'standalone.html')).href;
 const browser=await chromium.launch({headless:true,...(process.env.CICADA_CHROMIUM?{executablePath:process.env.CICADA_CHROMIUM}:{}),
  args:['--disable-dev-shm-usage','--disable-background-networking']});
 try{
  const checks=[];
  for(const mobile of [false,true])for(const [mode,target] of [['offline',offline],['served',url]])checks.push(await inspect(browser,mode,target,mobile));
  const safe=await safety(browser,url),wasm=bytes(path.join(demo,'split.wasm')),html=bytes(path.join(demo,'standalone.html'));
  const result={browser:browser.version(),wasm:{bytes:wasm.length,sha256:sha(wasm),imports:WebAssembly.Module.imports(new WebAssembly.Module(wasm))},
    standalone:{bytes:html.length,sha256:sha(html)},checks,safety:safe,
    sourceSize:{scope:'Complete app controller sources; both rely on generic host bindings. Counts include comments and whitespace. Not model billing or runtime comparison.',...sourceSizes()}};
  const body=JSON.stringify(result,null,2)+'\n';if(process.env.CICADA_RECEIPT)fs.writeFileSync(process.env.CICADA_RECEIPT,body);console.log(body);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{server.close();fs.rmSync(tmp,{recursive:true,force:true});});
