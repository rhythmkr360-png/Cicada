/** Real Signal Bench UI, four Cicada pathways plus offline manual/JS twins. */
const fs=require('node:fs'),http=require('node:http'),path=require('node:path'),os=require('node:os'),cp=require('node:child_process'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url'),{chromium}=require('playwright');
const root=path.resolve(__dirname,'../..'),prefix='/examples/web-sensor-pass/',assets=new Map();
for(const f of [prefix+'index.html',prefix+'sensor.wasm','/web/cicada-pass.mjs','/web/cicada-compact.mjs'])
 assets.set(f,[fs.readFileSync(path.join(root,f)),f.endsWith('.html')?'text/html':f.endsWith('.wasm')?'application/wasm':'text/javascript']);
const server=http.createServer((req,res)=>{const a=assets.get(req.url);if(!a){res.writeHead(404);return res.end();}res.writeHead(200,{'Content-Type':a[1]});res.end(a[0]);});
async function check(browser,kind,url,mobile){
 const p=await browser.newPage(mobile?{viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true}:{viewport:{width:1100,height:800}});
 const errors=[],requests=[];p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(/^https?:/.test(r.url()))requests.push(new URL(r.url()).pathname);});
 try{
  await p.goto(url);await p.waitForFunction(()=>!document.querySelector('#controls').disabled);
  async function validate(input){
   // Independent JS oracle verifies the displayed statistics AND every alpha pixel.
   return p.evaluate(input=>{
    const $=id=>document.getElementById(id),src=Array.isArray(input)?input:Array.from({length:input},(_,i)=>i%257===0?-3.75:i%521===0?71000.25:240+180*Math.sin(i/13)+30*Math.cos(i/7)),gain=Number($('gain').value),off=Number($('offset').value);
    const data=src.map(x=>Math.min(65535,Math.max(0,Math.round(x*gain+off)))),sum=data.reduce((a,b)=>a+b,0),lo=Math.min(...data),hi=Math.max(...data),mean=(sum/data.length).toFixed(2);
    for(const [k,v] of [['count',String(src.length)],['mean',mean],['range',lo+' to '+hi],['first','First readings: '+data.slice(0,6).join(', ')],['gainLabel',String(gain)],['offsetLabel',String(off)]])
      if($(k).textContent!==v)throw Error('Wrong '+k+': '+$(k).textContent+' vs '+v);
    const c=$('plot'),w=c.width,h=c.height,px=c.getContext('2d').getImageData(0,0,w,h).data;
    for(let x=0;x<w;x++){
      const a=Math.floor(x*data.length/w),b=Math.max(a+1,Math.floor((x+1)*data.length/w)),ys=data.slice(a,b).map(y=>Math.round((h-1)*(hi-y)/(hi-lo||1)));
      const first=Math.min(...ys),last=Math.max(...ys);
      for(let y=0;y<h;y++)if(px[(y*w+x)*4+3]!==((y>=first&&y<=last)?255:0))throw Error('Wrong chart pixel at '+[x,y]);
    }
    return {n:src.length,mean,lo,hi,pixelsChecked:w*h,noOverflow:document.documentElement.scrollWidth<=innerWidth};
   },input);
  }
  const initial=await validate(16);assert(initial.noOverflow);
  await p.selectOption('#preset','32768');const long=await validate(32768);assert(long.noOverflow);
  const slider=p.locator('#gain');await slider.scrollIntoViewIfNeeded();
  if(mobile){const b=await slider.boundingBox();await p.touchscreen.tap(b.x+b.width*.7,b.y+b.height/2);}else{await slider.focus();await slider.press('ArrowRight');}
  assert.notEqual(await slider.inputValue(),'1');await validate(32768);
  await p.locator('#offset').focus();await p.locator('#offset').press('ArrowRight');await validate(32768);
  await p.selectOption('#preset','2048');await validate(2048);await p.locator('summary').click();
  const fixture=[-8,-.5,0,.49,.5,1.49999,1.5,255,65534.5,65536,125000,-10000];
  const set=async text=>{await p.locator('#custom').fill(text);await p.locator('#apply').click();};
  await set(fixture.join(', '));const custom=await validate(fixture);
  const next=fixture.map(v=>v+100);await set(next.join('\n'));const sameSize=await validate(next);assert.notEqual(sameSize.mean,custom.mean);
  for(const bad of ['abc','1e999','0,'.repeat(32768)+'1']){await set(bad);assert.match(await p.locator('#status').textContent(),/^Trace not updated\./);await validate(next);}
  await set('3e1 +0.5 -.25');const recovered=await validate([30,.5,-.25]);
  await p.selectOption('#preset','16');await validate(16);assert.equal(await p.locator('#status').textContent(),'Trace updated.');
  assert.deepEqual(errors,[]);assert.deepEqual([...new Set(requests)].sort(),kind==='served'?[...assets.keys()].sort():[]);
  return {kind,mobile,initial,long,custom,sameSize,recovered,invalidKeptPrior:3,unexpectedRequests:0};
 }finally{await p.close();}
}
(async()=>{let browser;const dir=fs.mkdtempSync(path.join(os.tmpdir(),'sensor-check-'));try{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));browser=await chromium.launch({headless:true,executablePath:process.env.CICADA_CHROMIUM||undefined,args:['--no-sandbox']});
 const result={browser:browser.version(),runs:[]};for(const [kind,url] of [['served','http://127.0.0.1:'+server.address().port+prefix+'index.html'],['offline',pathToFileURL(path.join(root,prefix,'standalone.html')).href]])for(const mobile of [false,true])result.runs.push(await check(browser,kind,url,mobile));
 for(const kind of ['sensor-manual','sensor-js']){
  const dest=path.join(dir,kind+'.html');fs.writeFileSync(dest,cp.execFileSync(process.env.PYTHON||'python3',[path.join(__dirname,'footprint.py'),'--html',kind]));
  const row=await check(browser,kind,pathToFileURL(dest).href,false);
  for(const k of ['initial','long','custom','sameSize','recovered'])assert.deepEqual(row[k],result.runs[0][k]);result.runs.push(row);
 }
 console.log(JSON.stringify(result,null,2));
}finally{await browser?.close();server.close();fs.rmSync(dir,{recursive:true,force:true});}})().catch(e=>{console.error(e);process.exitCode=1;});
