import {mountUI} from '/web/cicada-ui.mjs';
import {openStage} from '/web/cicada-stage.mjs';
import {mountLoom} from '/benchmarks/web-stage/reference.mjs';
const width=360,height=184,batch=16,rounds=24,fail=e=>{throw e;},must=(x,msg)=>{if(!x)throw Error(msg);};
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
function overlapJS(t,w,h,ink){
 ink.clear(18,17,31,1);const step=Math.trunc(t*60);
 for(let j=0;j<144;j++){
  const x=w*(8+(j*13+step*2)%80)/100,y=h*(7+(j*41+step)%80)/100;
  const r=(j*71+step*13)%280,g=(j*29+step*5)%256,b=(j*23+step*17)%256;
  ink.rect(x,y,17,11,r,g,b,.32);ink.circle(x+6,y+5,7,b,r,g,.47);
  ink.line(x-5,y+2,x+23,y+13,1.75,g,b,r,.68);
 }
}

async function picture(p){
 const c=p.canvas,bytes=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
 return [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(x=>x.toString(16).padStart(2,'0')).join('');
}
async function mount(scene,n,kind,module,ui=mountUI){
 const p=panel(n);
 if(kind!=='js')p.app=await ui(p.root,module,{canvas:p.canvas,state:scene==='loom'?[0n,1,0]:[],onError:fail});
 else if(scene==='loom')p.app=mountLoom(p.root,fail);
 else{const s=openStage(p.root,p.canvas,()=>{},fail);s.start((t,dt,w,h)=>overlapJS(t,w,h,s.imports['cicada.browser']));p.app=s;}
 return p;
}
async function observed(scene,n,kind,module){
 const raw=WebAssembly.instantiate,counts={};globalThis.packetSizes=[];
 WebAssembly.instantiate=(mod,imports)=>raw(mod,Object.fromEntries(Object.entries(imports).map(([ns,ops])=>[ns,Object.fromEntries(Object.entries(ops).map(([k,f])=>[k,(...a)=>{const key=ns+'.'+k;counts[key]=(counts[key]||0)+1;return f(...a); }]))])));
 let p;try{p=await mount(scene,n,kind,module,(await import('/probe/cicada-ui.mjs')).mountUI);}finally{WebAssembly.instantiate=raw;}
 try{for(const k of Object.keys(counts))delete counts[k];globalThis.packetSizes.length=0;p.step();return {imports:counts,groups:globalThis.packetSizes.slice()};}finally{p.destroy();delete globalThis.packetSizes;}
}
const same=async ps=>{const a=await Promise.all(ps.map(picture));must(a.every(v=>v===a[0]),'Different complete RGBA buffers: '+a.join(' '));return a[0];};
const median=a=>{const t=a.slice().sort((x,y)=>x-y);return(t[11]+t[12])/2;},num=v=>+v.toFixed(5);
export async function run(mobile){
 const out={mobileViewport:mobile,dpr:devicePixelRatio,labels:['scalar-wasm','packet-wasm','javascript'],rounds,batch,scenes:[]};
 for(const [scene,n] of [['loom',3],['loom',12],['loom',22],['overlap',0]]){
  const ps=[],mods=[];for(const kind of ['scalar','packet','js']){
   const mod=kind==='js'?null:await WebAssembly.compile(await(await fetch('/'+scene+'-'+kind+'.wasm')).arrayBuffer());mods.push(mod);ps.push(await mount(scene,n,kind,mod));
  }
  const row={scene,threads:n||null,initial:await same(ps)};
  try{
   if(!mobile){const samples=ps.map(()=>[]);
    for(let i=0;i<12+rounds;i++)for(let k=0;k<3;k++){const j=i%2?(i-k+3)%3:(i+k)%3;
     const start=performance.now();for(let l=0;l<batch;l++)ps[j].step();
     const v=(performance.now()-start)/batch;if(i>=12)samples[j].push(v);
    }
    row.medians=samples.map(a=>num(median(a)));row.samples=samples.map(a=>a.map(num));row.packetWins=samples[1].filter((v,j)=>v<samples[0][j]).length;
   }else for(let k=0;k<32;k++)for(const p of ps)p.step();
   row.final=await same(ps);must(row.initial!==row.final,'Picture did not move');
   if(scene==='loom'){
    for(const p of ps){const slider=p.root.querySelector('input');slider.value='19';slider.dispatchEvent(new Event('input'));p.step();
     p.canvas.dispatchEvent(new PointerEvent('pointerdown',{pointerId:4,clientX:110,clientY:55}));p.step();}
    row.controls=await same(ps);
   }
  }finally{for(const p of ps)p.destroy();}
  row.scalar=await observed(scene,n,'scalar',mods[0]);row.packet=await observed(scene,n,'packet',mods[1]);
  const draws=scene==='loom'?1+n*49:433;must(row.packet.groups.reduce((a,b)=>a+b,0)===draws,'packet count mismatch');
  must(Object.entries(row.scalar.imports).filter(([k])=>['clear','circle','line','rect'].some(x=>k==='cicada.browser.'+x)).reduce((s,[,v])=>s+v,0)===draws,'scalar count mismatch');out.scenes.push(row);
 }
 return out;
}

// Shared deterministic RAF / Canvas pixel fixture for stage transport comparisons.
export {panel,same,must,fail};
