import {mountUI} from '/web/cicada-ui.mjs';
import {openStage} from '/web/cicada-stage.mjs';
import {mountLoom} from '/benchmarks/web-stage/reference.mjs';
import {panel,same,must,fail} from '/benchmarks/web-stage-batch/exam.mjs';
const orders=[[0,1,2],[2,1,0],[1,2,0],[0,2,1],[2,0,1],[1,0,2]];
const rounds=30, batch=18, warm=12;
const num=x=>+x.toFixed(5),median=a=>{const s=a.slice().sort((a,b)=>a-b);return num((s[(s.length-1)>>1]+s[s.length>>1])/2);};
function dial(t,w,h,g,rotates){
 g.clear(13,20,30,1);
 for(let ring=0;ring<5;ring++)for(let j=0;j<80;j++){
  let angle=6.283185307179586*j/80;if(rotates)angle+=t*.24+ring*.37;
  const pulse=Math.sin(angle*3+t*2+ring*.8),radius=h*(.09+ring*.07)+3*pulse;
  g.rect(w*.5+radius*Math.cos(angle),h*.5+radius*Math.sin(angle),2,2,45+35*ring,146,190,.9);
 }
}
async function open(scene,n,mod){
 const p=panel(n);
 if(mod)p.app=await mountUI(p.root,mod,{canvas:p.canvas,state:scene==='loom'?[0n,1,0]:[],onError:fail});
 else if(scene==='loom')p.app=mountLoom(p.root,fail);
 else {const s=openStage(p.root,p.canvas,()=>{},fail);s.start((t,dt,w,h)=>dial(t,w,h,s.imports['cicada.browser'],scene==='sweep'));p.app=s;}
 return p;
}
async function counts(scene,n,mod){
 const raw=WebAssembly.instantiate,stats={};let p;
 WebAssembly.instantiate=(m,imports)=>raw(m,Object.fromEntries(Object.entries(imports).map(([ns,ops])=>[ns,Object.fromEntries(Object.entries(ops).map(([k,f])=>[k,(...a)=>{const key=ns+'.'+k;stats[key]=(stats[key]||0)+1;return f(...a);}]))])));
 try{p=await open(scene,n,mod);}finally{WebAssembly.instantiate=raw;}
 try{const cold={...stats};for(const k of Object.keys(stats)) delete stats[k];p.step();return {cold,warm:{...stats}};}finally{p.destroy();}
}
export async function test(mobile){
 const results=[];
 for(const [scene,n] of [['loom',3],['loom',12],['loom',22],['dial',0],['sweep',0]]){
  const mods=await Promise.all(['packet','cached'].map(async k=>WebAssembly.compile(await(await fetch('/'+scene+'-'+k+'.wasm')).arrayBuffer())));
  const ps=[];for(const m of [...mods,null])ps.push(await open(scene,n,m));
  const row={scene,threads:n||null,initial:await same(ps)};try{
   if(!mobile){
    const samples=ps.map(()=>[]);
    for(let i=0;i<warm+rounds;i++)for(const j of orders[i%orders.length]){
      const start=performance.now();for(let l=0;l<batch;l++)ps[j].step();
      const v=(performance.now()-start)/batch;if(i>=warm)samples[j].push(v);
    }
    row.samples=samples.map(s=>s.map(num));row.medians=samples.map(median);
    row.pairedDeltaMs=median(samples[0].map((v,i)=>v-samples[1][i]));row.cacheWins=samples[0].filter((v,i)=>v>samples[1][i]).length;
   }else for(let i=0;i<32;i++)for(const p of ps)p.step();
   row.final=await same(ps);must(row.initial!==row.final,'static picture');
   if(scene==='loom'){
    for(const p of ps){p.root.querySelector('input').value=19;p.root.querySelector('input').dispatchEvent(new Event('input'));p.step();
      p.canvas.dispatchEvent(new PointerEvent('pointerdown',{pointerId:4,clientX:110,clientY:55}));p.step();}
    row.dragged=await same(ps);
   }
  }finally{for(const p of ps)p.destroy();}
  row.imports=[];for(const m of mods)row.imports.push(await counts(scene,n,m));
  const trig=o=>Object.entries(o).filter(([k])=>/\.(sin|cos|atan2)$/.test(k)).reduce((a,[,p])=>a+p,0);
  const expected=scene==='loom'?[[3*49*n,3*49*n],[2*49*n+49,2*49*n]]:scene==='dial'?[[1200,1200],[560,400]]:[[1200,1200],[1200,1200]];
  for(let i=0;i<2;i++){must(trig(row.imports[i].cold)===expected[i][0],JSON.stringify([scene,n,i,row.imports,expected,'cold']));must(trig(row.imports[i].warm)===expected[i][1],JSON.stringify([scene,n,i,row.imports,expected,'warm']));}
  results.push(row);
 }
 return {mobileLayout:mobile,dpr:devicePixelRatio,rounds,batch,warm,results};
}
