import {openCompactArrays} from '/web/cicada-compact.mjs';
import {makePlots} from '/examples/web-photo-scopes/view.mjs';
import {reference} from './reference.mjs';

const median=a=>{a=[...a].sort((x,y)=>x-y);return(a[(a.length-1)>>1]+a[a.length>>1])/2;};
function same(a,b){if(a.length!==b.length)throw Error('Different lengths');for(let i=0;i<a.length;i++)if(a[i]!==b[i])throw Error('Different bin at '+i);}
function canvas(w,h,opts){const c=document.createElement('canvas');c.width=w;c.height=h;document.body.append(c);return c.getContext('2d',opts);}
let seed=0x3343ab;function rng(){return seed=(Math.imul(seed,1664525)+1013904223)>>>0;}
function shuffle(l){for(let i=l.length-1;i>0;i--){const j=rng()%(i+1);[l[j],l[i]]=[l[i],l[j]];}return l;}
function measure(jobs,rounds,batch,check){
  const keys=Object.keys(jobs),rows=[];
  for(let i=0;i<12;i++)for(const k of shuffle([...keys]))jobs[k](i);
  for(let i=0;i<rounds;i++){
    const row={};
    for(const k of shuffle([...keys])){
      const start=performance.now();for(let j=0;j<batch;j++)jobs[k](i+j);
      row[k]=(performance.now()-start)/batch;
    }
    if(check)check();rows.push(row);
  }
  return {rounds,batch,ms:Object.fromEntries(keys.map(k=>[k,median(rows.map(r=>r[k]))])),
    ...(keys.includes('base')&&keys.includes('updates')?{updateWins:rows.filter(r=>r.updates<r.base).length}:{}),rows};
}
// A second idiomatic JS comparator for Both. Precompute exact x -> waveform
// offsets for this image width; no mode tests, cursor or division per pixel.
function tableReference(src,bins,w,h,offsets){
  bins.fill(0);let p=0;
  for(let r=0;r<h;r++)for(let x=0;x<w;x++,p+=4){
    const y=(54*src[p]+183*src[p+1]+19*src[p+2]+128)>>>8;
    bins[y]++;bins[offsets[x]+y]++;
  }
  return w*h;
}
export async function bench(w,h){
  const n=w*h,cols=128,count=(cols+1)*256;
  // Deterministic gradients, bounded high-frequency detail and opaque alpha.
  const src=new Uint8Array(n*4),offsets=Uint32Array.from({length:w},(_,x)=>(1+Math.floor(x*cols/w))*256);
  for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++,i+=4){const detail=(rng()>>>24)&31;
    src[i]=(190*x/w+detail)|0;src[i+1]=(180*y/h+45*x/w)|0;src[i+2]=Math.max(0,Math.min(255,120+85*Math.sin(x/83+y/51)+detail));src[i+3]=255;}
  const ref=new Uint32Array(count),tableOut=new Uint32Array(count),a={};
  const cx=canvas(w,h,{willReadFrequently:true}),image=canvas(w,h,{willReadFrequently:true}),data=new ImageData(new Uint8ClampedArray(src.buffer),w,h);
  image.putImageData(data,0,0);
  const hist=canvas(256,128).canvas,wave=canvas(cols,256).canvas,draw=makePlots(hist,wave);
  function grade(i){cx.filter='brightness('+[1,1.2,.9,1.1][i&3]+')';cx.drawImage(image.canvas,0,0);cx.filter='none';}
  function read(){const a=cx.getImageData(0,0,w,h).data;return new Uint8Array(a.buffer,a.byteOffset,a.byteLength);}
  for(const k of ['base','updates']){
    const app=await openCompactArrays('/scope-'+k+'.wasm'),input=app.allocate('I',src.length,'u8'),bins=app.allocate('I',count,'u32'),out=new Uint32Array(count);
    input.write(src);
    a[k]={app,input,bins,out,run:()=>app.run('scope',input,bins,BigInt(w),BigInt(h),128n,3n)};
  }
  const engine={
    base:i=>a.base.run(),updates:i=>a.updates.run(),
    js:i=>reference(src,ref,w,h,cols,3),jsTable:i=>tableReference(src,tableOut,w,h,offsets)
  };
  const check=()=>{same(ref,tableOut);for(const t of Object.values(a))same(ref,t.bins.readInto(t.out));};
  const resident=measure(engine,20,3,check);
  function complete(k,from){
    if(k==='js')return reference(from,ref,w,h,cols,3),ref;
    if(k==='jsTable')return tableReference(from,tableOut,w,h,offsets),tableOut;
    const t=a[k];t.input.write(from);t.run();return t.bins.readInto(t.out);
  }
  const transfer=measure(Object.fromEntries(Object.keys(engine).map(k=>[k,()=>complete(k,src)])),20,2,check);
  grade(0);
  let hold;
  const parts=measure({inputCopy:()=>a.updates.input.write(src),outputCopy:()=>a.updates.bins.readInto(a.updates.out),
      readback:()=>hold=read(),draw:()=>draw(ref,cols,3)},20,2);
  if(!hold?.length)throw Error('No readback');
  // All versions redraw the identical preview, read it back, analyze and draw.
  const cycle=measure(Object.fromEntries(Object.keys(engine).map(k=>[k,i=>{grade(i);draw(complete(k,read()),cols,3);}])),16,1,check);
  const budgets={input:src.byteLength,output:ref.byteLength,logical:src.byteLength+ref.byteLength,
    jsTableExtra:offsets.byteLength,wasmReserved:a.updates.app.reservedBytes};
  for(const t of Object.values(a)){t.input.close();t.bins.close();}for(const c of [cx.canvas,image.canvas,hist,wave])c.remove();
  return {w,h,columns:cols,budgets,resident,transfer,parts,cycle};
}
export async function tally(){
  const n=300001,keys=Uint8Array.from({length:n},()=>rng()>>>24),a={},ref=new Uint32Array(256);
  for(const k of ['base','updates']){
    const app=await openCompactArrays('/tally-'+k+'.wasm'),input=app.allocate('I',n,'u8'),out=app.allocate('I',256,'u32');
    input.write(keys);a[k]={run:()=>app.run('tally',input,out),out};
  }
  return measure({base:a.base.run,updates:a.updates.run,js:()=>{ref.fill(0);for(let j=0;j<n;j++)ref[keys[j]]++;}},20,8,()=>{
    for(const k of ['base','updates'])same(ref,a[k].out.readInto(new Uint32Array(256)));
  });
}
