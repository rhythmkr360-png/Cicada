import {openBufferPass} from '/web/cicada-pass.mjs';
import {openCompactArrays} from '/web/cicada-compact.mjs';
import {makePlots} from '/examples/web-photo-scopes/view.mjs';

const median=xs=>{const a=xs.toSorted((a,b)=>a-b);return (a[(a.length-1)>>1]+a[a.length>>1])/2;};
let seed=82731;
const next=()=>seed=(Math.imul(1664525,seed)+1013904223)>>>0;
function order(keys){const k=keys.slice();for(let i=k.length-1;i>0;i--){const j=next()%(i+1);[k[i],k[j]]=[k[j],k[i]];}return k;}
function measure(jobs,rounds,batch,check) {
  const keys=Object.keys(jobs),rows=[];
  for(let j=0;j<10;j++)for(const k of order(keys))jobs[k](j);
  for(let i=0;i<rounds;i++){
    const row={};
    for(const k of order(keys)){
      const tic=performance.now();for(let j=0;j<batch;j++)jobs[k](i*batch+j);
      row[k]=(performance.now()-tic)/batch;
    }
    check?.();rows.push(row);
  }
  return {rounds,batch,ms:Object.fromEntries(keys.map(k=>[k,median(rows.map(r=>r[k]))])),rows};
}
function same(a,b){
  if(a.length!==b.length)throw Error('length mismatch');
  for(let i=0;i<a.length;i++)if(a[i]!==b[i])throw Error('output mismatch at '+i);
}
function context(w,h,opts={}){
  const c=document.createElement('canvas');c.width=w;c.height=h;document.body.append(c);return c.getContext('2d',opts);
}
export async function examine(kind) {
  const photo=kind==='photo',w=1280,h=720,cols=128,n=photo?w*h:32768,m=photo?(1+cols)*256:n;
  const src=photo?'/examples/web-photo-scopes/scopes.wasm':'/examples/web-sensor-pass/sensor.wasm',fn=photo?'scope':'condition',layout=photo?'u8':'f64';
  const data=Array.from({length:2},(_,k)=>photo?Uint8Array.from({length:n*4},(_,j)=>j%4===3?255:((Math.imul(j,1619)>>>7)+k*53)&255):
    Float64Array.from({length:n},(_,i)=>Math.sin(i/29+k)*221.25+103.75));
  const pass=await openBufferPass(src,fn,[layout],['u32']),raw=await openCompactArrays(src);
  const source=raw.allocate(photo?'I':'D',data[0].length,layout),dst=raw.allocate('I',m,'u32');
  const direct=new Uint32Array(m),jsOut=new Uint32Array(m),last={};
  const offs=photo?Uint32Array.from({length:w},(_,x)=>(1+Math.floor(x*cols/w))*256):null;
  const js=(input,args)=>{
    if(photo){
      jsOut.fill(0);let p=0;
      for(let y=0;y<h;y++)for(let x=0;x<w;x++,p+=4){
        const v=(54*input[p]+183*input[p+1]+19*input[p+2]+128)>>>8;jsOut[v]++;jsOut[offs[x]+v]++;
      }return n;
    }
    let total=0;const [gain,off]=args;
    for(let j=0;j<input.length;j++){const v=Math.floor(Math.max(0,Math.min(65535,input[j]*gain+off))+.5);jsOut[j]=v;total+=v;}
    return total;
  };
  const jobs={},newKey={pass:0,manual:0};let lastKey=null;
  function run(k,input,args,isNew){
    if(k==='js'){last.js=[js(input,args),jsOut];return;}
    const key=isNew?++newKey[k]:input;
    if(k==='manual'){
      if(key!==lastKey){
        source.write(input instanceof Uint8ClampedArray?new Uint8Array(input.buffer,input.byteOffset,input.byteLength):input);
        lastKey=key;
      }
      const value=raw.run(fn,source,dst,...args);
      if(photo&&value!==BigInt(n))throw Error('Old path returned wrong count');
      last.manual=[value,dst.readInto(direct)];
    }else{
      pass.input(0,key,()=>input);
      last.pass=pass.update([m],args,photo?BigInt(n):undefined);
    }
  }
  function check(){
    for(const k of ['manual','pass']){
      if(Number(last[k][0])!==last.js[0])throw Error('Scalar mismatch');
      same(last[k][1],jsOut);
    }
  }
  const args=i=>photo?[BigInt(w),BigInt(h),BigInt(cols),3n]:[[.75,1.5,2.25,3][i%4],[-40,10,0,25][i%4]];
  for(const isNew of [false,true]){
    const f={};for(const k of ['manual','pass','js'])f[k]=i=>run(k,data[isNew?(i&1):0],args(i),isNew);
    jobs[isNew?'freshInput':'residentInput']=measure(f,20,photo?2:8,check);
  }
  // Isolate the tradeoff: a caller-owned reusable array vs a new snapshot.
  let snap;
  jobs.outputCopy=measure({reuse:()=>dst.readInto(direct),newTarget:()=>snap=dst.readInto(new Uint32Array(m)),slice:()=>snap=dst.readPrefix(m)},20,12,()=>same(snap,direct));
  if(photo){
    const sample=context(w,h),view=context(w,h,{willReadFrequently:true});
    const pixels=new ImageData(new Uint8ClampedArray(data[0].buffer),w,h);sample.putImageData(pixels,0,0);
    const hist=context(256,128).canvas,wave=context(cols,256).canvas,plot=makePlots(hist,wave);
    const f={};for(const k of ['manual','pass','js'])f[k]=i=>{
      view.filter='brightness('+[.8,1.1,1,1.2][i%4]+')';view.drawImage(sample.canvas,0,0);
      const array=view.getImageData(0,0,w,h).data;run(k,array,args(i),true);plot(last[k][1],cols,3);
    };
    jobs.fullPhoto=measure(f,16,1,check);
    for(const c of [sample.canvas,view.canvas,hist,wave])c.remove();
  }
  pass.close();source.close();dst.close();
  return {kind,dimensions:photo?[w,h]:[n],inputBytes:data[0].byteLength,outputBytes:m*4,jobs};
}
