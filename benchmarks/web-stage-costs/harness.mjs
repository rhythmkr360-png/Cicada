// Timed code does not record import traces or read back pixels. Each panel
// has its own iframe clock; interleave equal work and rotate the first panel.
const rounds=24,batch=16,num=x=>+x.toFixed(5),must=(b,msg)=>{if(!b)throw Error(msg);};
const median=a=>{const s=a.slice().sort((x,y)=>x-y);return num((s[(s.length-1)>>1]+s[s.length>>1])/2);};
const variants=['base','candidate'],handlers={},modules={},width=360,height=184;
const meth=['setTransform','clearRect','fillRect','beginPath','arc','fill','stroke','moveTo','lineTo'];
const props=['fillStyle','strokeStyle','lineWidth'];
function sink(capture){
 const ctx={ops:0},list=capture?[]:null;
 for(const k of meth)ctx[k]=capture?((...a)=>list.push([k,...a])):(k==='setTransform'?()=>{}:()=>{ctx.ops++;});
 for(const k of props)Object.defineProperty(ctx,k,{set:capture?(v=>list.push([k,v])):(()=>{ctx.ops++;})});
 return {ctx,list};
}
function panel(threads,ctx){
 const f=document.createElement('iframe');f.width=width+24;f.height=height+80;document.body.append(f);
 const d=f.contentDocument,w=f.contentWindow;let ticket=0,time=1000;
 const queue=new Map();w.requestAnimationFrame=cb=>{queue.set(++ticket,cb);return ticket;};w.cancelAnimationFrame=k=>queue.delete(k);
 d.body.innerHTML='<main><canvas style="display:block;width:'+width+'px;height:'+height+'px"></canvas><input type="range" min="3" max="22" value="'+threads+'" data-ci="1 number input"><input type="range" min="0" max="3" step=".1" value="1" data-ci="2 number input"><input type="checkbox" checked data-ci="3 checked change"><output data-ci="4 text"></output><output data-ci="5 text"></output></main>';
 const root=d.querySelector('main'),canvas=d.querySelector('canvas');
 if(ctx)canvas.getContext=()=>ctx;
 return {root,canvas,ctx,step(){const a=Array.from(queue.values());queue.clear();must(a.length===1,'one pending callback');
  time+=16;a[0](time);},destroy(){this.app?.destroy();f.remove();}};
}
const fail=e=>{throw e;};
function overlapJS(t,w,h,ink){
 ink.clear(18,17,31,1);const step=Math.trunc(t*60);
 for(let j=0;j<144;j++){
  const x=w*(8+(j*13+step*2)%80)/100,y=h*(7+(j*41+step)%80)/100;
  const r=(j*71+step*13)%280,g=(j*29+step*5)%256,b=(j*23+step*17)%256;
  ink.rect(x,y,17,11,r,g,b,.32);ink.circle(x+6,y+5,7,b,r,g,.47);
  ink.line(x-5,y+2,x+23,y+13,1.75,g,b,r,.68);
 }
}
async function mount(v,scene,n,lang,s){
 const p=panel(n,s?.ctx),h=handlers[v];
 if(lang==='wasm')p.app=await h.mountUI(p.root,modules[scene],{canvas:p.canvas,state:scene==='loom'?[0n,1,0]:[],onError:fail});
 else if(scene==='loom')p.app=h.mountLoom(p.root,fail);
 else{const stage=h.openStage(p.root,p.canvas,()=>{},fail);stage.start((t,dt,w,h)=>overlapJS(t,w,h,stage.imports['cicada.browser']));p.app=stage;}
 return p;
}
const pixels=p=>p.canvas.getContext('2d').getImageData(0,0,p.canvas.width,p.canvas.height).data;
async function hash(p){const b=await crypto.subtle.digest('SHA-256',pixels(p));return Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join('');}
function equal(a,msg){must(a.every(x=>x===a[0]),msg+' '+a.join(' '));return a[0];}
function measure(panels){
 const run=p=>{const t=performance.now();for(let k=0;k<batch;k++)p.step();return (performance.now()-t)/batch;};
 const times=panels.map(()=>[]);
 for(let r=0;r<12+rounds;r++)for(let k=0;k<panels.length;k++){
  const j=r%2===0?(k+(r>>1))%panels.length:((r>>1)-k+panels.length)%panels.length;
  const v=run(panels[j]);if(r>=12)times[j].push(v);
 }
 return {medians:times.map(median),samples:times.map(a=>a.map(num)),secondFasterThanFirst:times[1]?.filter((t,i)=>t<times[0][i]).length};
}
async function record(scene,n){
 const commands=[],counts={},out=sink(true);
 globalThis.observeStage=(k,a)=>{counts[k]=(counts[k]??0)+1;if(!['sin','cos','atan2'].includes(k))commands.push([k,...a]);};
 const p=await mount('observe',scene,n,'wasm',out);
 // Initial paint is phase zero; exclude resizing from the primitive tape.
 const raw=out.list.filter(c=>c[0]!=='setTransform'),snap=await mount('base',scene,n,'wasm'),initial=await hash(snap);
 snap.destroy();p.destroy();delete globalThis.observeStage;
 const expected=scene==='loom'?{clear:1,line:48*n,circle:n,sin:98*n,cos:49*n}:{clear:1,rect:144,circle:144,line:144};
 for(const [k,v] of Object.entries(expected))must(counts[k]===v,k+' count');must(Object.keys(counts).length===Object.keys(expected).length,'unexpected import');
 return {commands,counts,raw,initial};
}
function replayPanel(version,captured){
 const p=panel(12),stage=handlers[version].openStage(p.root,p.canvas,()=>{},fail),ink=stage.imports['cicada.browser'];
 const tape=captured.commands.map(([k,...a])=>ink[k].bind(ink,...a));
 stage.start(()=>{for(let i=0;i<tape.length;i++)tape[i]();});
 p.app=stage;return p;
}
function nativeReplay(c){
 const p=panel(12),ctx=p.canvas.getContext('2d'),dpr=p.canvas.ownerDocument.defaultView.devicePixelRatio;
 p.canvas.width=Math.floor(width*dpr);p.canvas.height=Math.floor(height*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);
 const fields=new Set(props),tape=c.raw.map(([k,...a])=>fields.has(k)?()=>{ctx[k]=a[0];}:ctx[k].bind(ctx,...a));
 p.step=()=>{for(let i=0;i<tape.length;i++)tape[i]();};
 p.step();return p;
}
export async function run(mobile,diagnosticOnly=false){
 for(const k of ['base','candidate','uncached','observe']){
  const [ui,stage,ref]=await Promise.all([import('/'+k+'/cicada-ui.mjs'),import('/'+k+'/cicada-stage.mjs'),import('/'+k+'/reference.mjs')]);
  handlers[k]={...ui,...stage,...ref};
 }
 for(const s of ['loom','overlap'])modules[s]=await WebAssembly.compile(await(await fetch('/'+s+'.wasm')).arrayBuffer());
 const result={mobileViewport:mobile,cssCanvas:[width,height],dpr:devicePixelRatio,rounds,batch,rows:[]};
 for(const [scene,n] of [['loom',3],['loom',12],['loom',22],['overlap',0]]){
  const capture=await record(scene,n),row={scene,threads:scene==='loom'?n:null,observedImports:capture.counts,initialHash:capture.initial};
  for(const mode of ['canvas','counting']){
   const labels=diagnosticOnly?['base-wasm','base-js']:['base-wasm','candidate-wasm','uncached-wasm','base-js','candidate-js'];
   const panels=[],ss=[];
   for(const label of labels){const [v,lang]=label.split('-'),s=mode==='canvas'?null:sink(false);ss.push(s);panels.push(await mount(v,scene,n,lang,s));}
   if(mode==='canvas')equal(await Promise.all(panels.map(hash)),'initial '+scene);
   let timing=null;
   if(!mobile) timing=measure(panels);
   else for(let j=0;j<20;j++)for(const p of panels)p.step();
   const check=mode==='canvas'?equal(await Promise.all(panels.map(hash)),scene+' final pictures'):equal(ss.map(s=>s.ctx.ops),scene+' context calls');
   if(mode==='canvas')must(check!==row.initialHash,'animation did not change');
   for(const p of panels)p.destroy();
   row[mode]={labels,...timing,after:check};
  }
  const ps=diagnosticOnly?[replayPanel('base',capture),nativeReplay(capture)]:[...variants.map(v=>replayPanel(v,capture)),nativeReplay(capture)];
  const replay=mobile?null:measure(ps);
  must(equal(await Promise.all(ps.map(hash)),'replayed pictures')===capture.initial,'replay differs from original');
  for(const p of ps)p.destroy();
  row.replay={labels:diagnosticOnly?['base-checked','raw-native']:['base-checked','candidate-checked','raw-native'],...replay,
   note:'Replay includes dispatch over a fixed captured list. Raw replay dispatches more separate operations; this is not isolated per-call latency.'};
  result.rows.push(row);
 }
 return result;
}
