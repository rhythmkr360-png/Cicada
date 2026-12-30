/** Verify the shipped offline file and served modular entry in real Chromium. */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),os=require('node:os'),cp=require('node:child_process'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),prefix='/examples/web-photo-scopes/',assets=new Map();
for(const [name,mime] of [[prefix+'index.html','text/html'],[prefix+'view.mjs','text/javascript'],[prefix+'scopes.wasm','application/wasm'],['/web/cicada-compact.mjs','text/javascript'],['/web/cicada-pass.mjs','text/javascript']])assets.set(name,[fs.readFileSync(path.join(root,name)),mime]);
const server=http.createServer((req,res)=>{const v=assets.get(req.url);if(!v){res.writeHead(404);return res.end();}res.setHeader('Content-Type',v[1]);res.end(v[0]);});
async function check(browser,url,which,mobile){
 const p=await browser.newPage(mobile?{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}:{viewport:{width:1080,height:840}});
 const errors=[],network=[];if(process.env.CICADA_DEBUG)console.error('Entering',which,mobile);
 try{
 p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>network.push(r.url()));
 await p.addInitScript(()=>{
   const P=CanvasRenderingContext2D.prototype,oldRead=P.getImageData,oldDraw=P.drawImage;
   window.observe={reads:0,draws:0};
   P.getImageData=function(...a){if(this.canvas.id==='preview')observe.reads++;return oldRead.apply(this,a);};
   P.drawImage=function(...a){if(this.canvas.id==='preview')observe.draws++;return oldDraw.apply(this,a);};
 });
 await p.goto(url);await p.waitForFunction(()=>!document.querySelector('#controls').disabled);
 const state=()=>p.evaluate(()=>({rev:+preview.dataset.revision,w:preview.width,h:preview.height,
   noOverflow:document.documentElement.scrollWidth<=innerWidth,reads:observe.reads,draws:observe.draws,
   text:document.getElementById('status').textContent,caption:document.getElementById('caption').textContent,
   histogram:!histPanel.hidden,waveform:!wavePanel.hidden}));
 const next=r=>p.waitForFunction(r=>+preview.dataset.revision>r,r);
 const start=await state();assert(start.noOverflow);assert.equal(start.w,720);assert.equal(start.h,405);assert.equal(start.reads,1);assert.equal(start.draws,1);
 async function validate(){
 return p.evaluate(()=>{
  const $=s=>document.querySelector(s),c=$('#preview'),px=c.getContext('2d').getImageData(0,0,c.width,c.height).data,cols=Math.min(128,c.width),
    hist=new Uint32Array(256),wave=new Uint32Array(cols*256);
  for(let p=0,i=0;p<c.width*c.height;p++,i+=4){const y=Math.floor((54*px[i]+183*px[i+1]+19*px[i+2]+128)/256);
   hist[y]++;wave[Math.floor((p%c.width)*cols/c.width)*256+y]++;}
  const mode=+$('#mode').value,hdata=$('#hist').getContext('2d').getImageData(0,0,256,128).data;
  let checked=0;
  if(mode&1){const peak=Math.max(...hist,1);for(let x=0;x<256;x++){let h=0;for(let y=0;y<128;y++)h+=hdata[(256*y+x)*4+3]/255;
    if(Math.abs(h-hist[x]*128/peak)>.51)throw Error('Wrong histogram column '+x);checked++;}}
  if(mode&2){const peak=Math.max(1,...wave),gain=255/Math.log1p(peak),wd=$('#wave').getContext('2d').getImageData(0,0,cols,256).data;
   for(let x=0;x<cols;x++)for(let y=0;y<256;y++){
    const a=wd[((255-y)*cols+x)*4+3],expected=Math.log1p(wave[x*256+y])*gain;
    if(Math.abs(a-expected)>.501)throw Error('Wrong waveform bin '+[x,y,a,expected]);checked++;}}
  return {counts:checked,w:c.width,h:c.height,first:[...px.slice(0,4)]};
 });
 }
 const initial=await validate();
 // Mobile touch and keyboard both feed the actual latest-frame scheduler.
 const slider=p.locator('#exposure');await slider.scrollIntoViewIfNeeded();if(mobile){let box=await slider.boundingBox();await p.touchscreen.tap(box.x+box.width*.77,box.y+box.height/2);}else{await slider.focus();await slider.press('ArrowRight');}
 await next(start.rev);let edited=await validate();assert.notDeepEqual(edited.first,initial.first);
 // Several input events in one turn cause exactly one repaint with the last value.
 const beforeBurst=await state();await p.evaluate(()=>{const e=document.getElementById('exposure');for(const v of [-1.75,.5,1]){e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));}});
 await next(beforeBurst.rev);const burst=await state();assert.equal(burst.rev,beforeBurst.rev+1);assert.equal(burst.reads,beforeBurst.reads+1);assert.equal(burst.draws,beforeBurst.draws+1);await validate();
 const visStart=await state();let v=visStart;
 for(const mode of ['1','2','0','3']){await p.selectOption('#mode',mode);await next(v.rev);v=await state();
  assert.equal(v.histogram,!!(+mode&1));assert.equal(v.waveform,!!(+mode&2));assert.equal(v.reads,visStart.reads);assert.equal(v.draws,visStart.draws);}
 const modeCache={changes:4,extraReadbacks:v.reads-visStart.reads,extraPreviewDraws:v.draws-visStart.draws};
 await p.selectOption('#mode','0');await next(v.rev);const off=await state();await p.selectOption('#limit','1280');await next(off.rev);const largeOff=await state();
 assert.equal(largeOff.reads,off.reads);assert.equal(largeOff.w,1280);assert.equal(largeOff.h,720);
 await p.selectOption('#mode','3');await next(largeOff.rev);const full=await validate();assert.equal(full.h,720);
 const makePng=await p.evaluate(()=>{const c=document.createElement('canvas');c.width=9;c.height=3;const x=c.getContext('2d');x.fillStyle='#305070';x.fillRect(0,0,9,3);x.fillStyle='#fff';x.fillRect(0,0,4,1);return c.toDataURL().split(',')[1];});
 const png=Buffer.from(makePng,'base64');await p.locator('#file').setInputFiles({name:'Small strip.png',mimeType:'image/png',buffer:png});
 await p.waitForFunction(()=>document.querySelector('#caption').textContent==='Small strip.png');const imported=await validate();assert.equal(imported.w,9);assert.equal(imported.h,3);assert.deepEqual(imported.first,[255,255,255,255]);
 // A pending file decode that loses to Reset must not replace the restored sample.
 await p.evaluate(()=>{const decode=Image.prototype.decode;window.gate=null;
  Image.prototype.decode=async function(){await decode.call(this);await new Promise(r=>window.gate=r);};});
 await p.locator('#file').setInputFiles({name:'Stale file.png',mimeType:'image/png',buffer:png});await p.waitForFunction(()=>typeof window.gate==='function');
 await p.locator('#reset').click();await p.waitForFunction(()=>document.querySelector('#caption').textContent==='Field study: Last light');await p.evaluate(()=>{window.gate();});
 await p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));const recovered=await state();assert.equal(recovered.caption,'Field study: Last light');assert.equal(recovered.w,720);
 await p.locator('#file').setInputFiles({name:'bad.txt',mimeType:'text/plain',buffer:Buffer.from('not a photo')});await p.waitForFunction(()=>document.querySelector('#status').textContent.startsWith('Photo not opened.'));
 assert.equal((await state()).caption,'Field study: Last light');assert.deepEqual(errors,[]);
 if(process.env.CICADA_PREVIEW&&mobile&&which==='offline'){await p.locator('#reset').click();await p.waitForFunction(()=>!document.querySelector('#status').textContent.startsWith('Photo not opened.'));await p.screenshot({path:process.env.CICADA_PREVIEW,fullPage:true});}
 const web=network.filter(u=>/^https?:/.test(u)).map(u=>new URL(u).pathname);
 assert.deepEqual([...new Set(web)].sort(),which!=='served'?[]:[...assets.keys()].sort());
 return {which,mobile,width:start.w,height:start.h,initial,edited,full,imported,modeCache,latestBurstPaints:burst.rev-beforeBurst.rev,staleDecodeIgnored:true,unexpectedRequests:0,noOverflow:start.noOverflow};
 }finally{await p.close();}
}
(async()=>{let browser;const temp=fs.mkdtempSync(path.join(os.tmpdir(),'scope-js-entry-'));try{await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox']});
 const report={browser:browser.version(),runs:[]};
 for(const [which,url] of [['served','http://127.0.0.1:'+server.address().port+prefix+'index.html'],['offline',pathToFileURL(path.join(root,prefix,'standalone.html')).href]])for(const mobile of [false,true])report.runs.push(await check(browser,url,which,mobile));
 const jsPath=path.join(temp,'js.html');
 fs.writeFileSync(jsPath,cp.execFileSync(process.env.PYTHON||'python3',[path.join(__dirname,'footprint.py'),'--html']));
 const twin=await check(browser,pathToFileURL(jsPath).href,'js-offline',false);
 for(const r of report.runs)for(const k of ['initial','full','imported'])assert.deepEqual(r[k],twin[k]);
 report.jsTwin=twin;console.log(JSON.stringify(report,null,2));}finally{if(browser)await browser.close();server.close();fs.rmSync(temp,{recursive:true,force:true});}})().catch(e=>{console.error(e);process.exitCode=1;});
