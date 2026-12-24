/** Optional real-browser verification. Requires Node and Playwright Chromium;
 * CICADA_CHROMIUM can point to an already installed local headless shell.
 * No website is published: the served variant is bound only to loopback,
 * all nonlocal browser requests are aborted.
 */
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const {pathToFileURL} = require('node:url');
const crypto = require('node:crypto');
const root = path.resolve(__dirname,'../..');
const example = path.join(root,'examples/browser-animation');
const bytes = p => fs.readFileSync(p);
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
const files = new Map([
  ['/examples/browser-animation/index.html',[path.join(example,'index.html'),'text/html']],
  ['/examples/browser-animation/orbits.wasm',[path.join(example,'orbits.wasm'),'application/wasm']],
  ['/web/cicada-canvas.mjs',[path.join(root,'web/cicada-canvas.mjs'),'text/javascript']],
]);
const server = http.createServer((req,res)=>{
  const f=files.get((req.url||'').split('?')[0]);
  if (!f) {res.writeHead(req.url==='/favicon.ico'?204:404);res.end();return}
  res.writeHead(200,{'Content-Type':f[1],'Cache-Control':'no-store'});res.end(bytes(f[0]));
});
function pixelFingerprint() {
  const canvas=document.querySelector('#canvas'),ctx=canvas.getContext('2d');
  const rgba=ctx.getImageData(0,0,canvas.width,canvas.height).data;
  let hash=2166136261,lit=0;
  for(let i=0;i<rgba.length;i+=4){
    if(rgba[i]>30||rgba[i+1]>35||rgba[i+2]>45)lit++;
    for(let j=0;j<4;j++)hash=Math.imul(hash^rgba[i+j],16777619);
  }
  return {hash:hash>>>0,lit,pixels:rgba.length/4};
}
async function inspect(page,url,screenshot) {
  const errors=[],external=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
    const target=route.request().url();
    if(target.startsWith('file:')||target.startsWith('http://127.0.0.1:'))return route.continue();
    external.push(target);return route.abort();
  });
  await page.goto(url);
  await page.waitForFunction(()=>window.orbits?.running===true,{},{timeout:10000});
  await page.waitForFunction(()=>window.orbits.time>0.07,{},{timeout:10000});
  await page.locator('#toggle').click();
  assert.equal(await page.evaluate(()=>window.orbits.running),false);
  const initial=await page.evaluate(()=>({time:window.orbits.time,size:window.orbits.size,
    wasmResult:String(window.orbits.instance.exports.ease(.5)),status:document.querySelector('#status').textContent}));
  assert.equal(initial.wasmResult,'0.5');assert(initial.time>0.07);
  await page.evaluate(()=>window.orbits.render(0,0));
  const p0=await page.evaluate(pixelFingerprint);
  await page.evaluate(()=>window.orbits.render(1.25,.016));
  const p1=await page.evaluate(pixelFingerprint);
  assert(p0.lit>100);assert(p1.lit>100);assert.notEqual(p0.hash,p1.hash);
  const box=await page.locator('canvas').boundingBox();
  await page.mouse.move(box.x+box.width*.27,box.y+box.height*.35);
  await page.mouse.down();
  assert.equal(await page.evaluate(()=>window.orbits.pointer.down),true);
  await page.evaluate(()=>window.orbits.render(1.25,.016));
  const pressed=await page.evaluate(pixelFingerprint);assert.notEqual(p1.hash,pressed.hash);
  const pointer=await page.evaluate(()=>window.orbits.pointer);
  if(screenshot)await page.screenshot({path:screenshot});
  await page.mouse.up();assert.equal(await page.evaluate(()=>window.orbits.pointer.down),false);
  await page.setViewportSize({width:650,height:680});
  await page.waitForFunction(()=>Math.abs(window.orbits.size.width-650)<2,{},{timeout:10000});
  await page.evaluate(()=>window.orbits.render(1.25,.016));
  const after=await page.evaluate(()=>{
    const canvas=document.querySelector('canvas');
    return {size:window.orbits.size,pixelWidth:canvas.width,pixelHeight:canvas.height,dpr:devicePixelRatio};
  });
  assert.equal(after.pixelWidth,Math.round(after.size.width*after.dpr));
  assert.equal(after.pixelHeight,Math.round(after.size.height*after.dpr));
  await page.locator('#toggle').click();assert.equal(await page.evaluate(()=>window.orbits.running),true);
  const t=await page.evaluate(()=>window.orbits.time);
  await page.waitForFunction(t=>window.orbits.time>t+.04,t,{timeout:10000});
  await page.evaluate(()=>window.orbits.destroy());
  assert.equal(await page.evaluate(()=>window.orbits.running),false);
  assert.deepEqual(errors,[]);assert.deepEqual(external,[]);
  return {initial,p0,p1,pressed,pointer,after,errors,external};
}
(async()=>{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const browser=await chromium.launch({headless:true,
    ...(process.env.CICADA_CHROMIUM?{executablePath:process.env.CICADA_CHROMIUM}:{}),
    args:['--disable-dev-shm-usage','--disable-background-networking']});
  try {
    const create=()=>browser.newPage({viewport:{width:900,height:720},deviceScaleFactor:1.5,
      reducedMotion:'no-preference'});
    const page=await create();
    const offline=await inspect(page,pathToFileURL(path.join(example,'standalone.html')).href,process.env.CICADA_PREVIEW);
    await page.close();
    const second=await create();
    const served=await inspect(second,`http://127.0.0.1:${server.address().port}/examples/browser-animation/index.html`);
    await second.close();
    const result={browser:browser.version(),wasm_sha256:sha(bytes(path.join(example,'orbits.wasm'))),
      standalone_sha256:sha(bytes(path.join(example,'standalone.html'))),
      checks:{offline,served},screenshot_sha256:process.env.CICADA_PREVIEW?sha(bytes(process.env.CICADA_PREVIEW)):null};
    const text=JSON.stringify(result,null,2)+'\n';
    if(process.env.CICADA_RECEIPT)fs.writeFileSync(process.env.CICADA_RECEIPT,text);
    process.stdout.write(text);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>server.close());
