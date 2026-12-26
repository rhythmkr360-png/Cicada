// Run by test_wasm_ui_buffers.py with real Wasm and a minimal Node DOM double.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {Elem} from './ui_mock.mjs';
import {mountUI} from '../web/cicada-ui.mjs';
import {reference} from '../benchmarks/web-ui-buffers/reference.mjs';

const [, , mode,file,...extra]=process.argv;
const module=new WebAssembly.Module(fs.readFileSync(file));
const abi=(m,n)=>JSON.parse(new TextDecoder().decode(WebAssembly.Module.customSections(m,n)[0]));
const main=()=>new Elem('main'),button=id=>new Elem('button','button',id+' click');
const spec=(storage,data)=>({storage,data});
if(mode==='raw'){
  assert.equal(WebAssembly.Module.customSections(module,'cicada.ui.v1').length,0);
  assert.deepEqual(abi(module,'cicada.ui-buffers.v1'),{init:'init',event:'event'});
  assert.deepEqual(abi(module,'cicada.web-arrays.v2'),[
    ['init','II','i',['u8','u32']],['event','iiII','i',[null,null,'u8','u32']]]);
  const {exports:e}=new WebAssembly.Instance(module);
  const m=new Uint8Array(e['cicada.memory'].buffer);
  const span=(tag,n,at)=>(BigInt(tag)<<62n)|(BigInt(n)<<32n)|BigInt(at),src=span(0,2,0),dst=span(2,2,8);
  m[0]=42;assert.equal(e.init(src,dst),0n);assert.equal(m[8],42);assert.equal(e.event(1n,1n,src,dst),0n);assert.equal(m[8],43);
  for(const [a,b] of [[span(1,2,0),dst],[src,span(2,2,1)],[src,span(2,2,0)],[span(0,4,65534),dst],[src,span(3,2,8)]]){
    for(const f of [()=>e.init(a,b),()=>e.event(1n,2n,a,b)]){
      const before=m.slice();assert.throws(f,WebAssembly.RuntimeError);assert.deepEqual(m,before);
    }
  }
}else if(mode==='copies'){
  const src=new Uint8Array([4]),float=new Float64Array([1.25]),flag=new Uint8Array([1]);
  const options={buffers:[spec('u8',src),spec('f64',float),spec('bool',flag)]};
  async function create(){const root=main(),b=button(1);root.append(b);return [await mountUI(root,module,options),b];}
  const [a,ba]=await create(),[b,bb]=await create();src[0]=99;float[0]=4;flag[0]=0;
  for(const c of [a,b]){assert.deepEqual([...c.readBuffer(0)],[4]);assert.deepEqual([...c.readBuffer(1)],[1.25]);assert.deepEqual([...c.readBuffer(2)],[1]);}
  ba.fire('click');assert.deepEqual([...a.readBuffer(0)],[5]);assert.deepEqual([...a.readBuffer(1)],[2.5]);assert.deepEqual([...a.readBuffer(2)],[0]);
  const copy=a.readBuffer(0);copy[0]=13;assert.equal(a.readBuffer(0)[0],5);assert.equal(b.readBuffer(0)[0],4);
  b.writeBuffer(0,new Uint8Array([97]));bb.fire('click');assert.equal(b.readBuffer(0)[0],98);assert.equal(a.readBuffer(0)[0],5);
  for(const x of [1n,0.5,-1,3,NaN])assert.throws(()=>a.readBuffer(x),RangeError);
  assert.throws(()=>a.writeBuffer(0,new Uint32Array(1)),TypeError);
  assert.throws(()=>a.writeBuffer(0,new Uint8Array(new SharedArrayBuffer(1))),TypeError);
  assert.throws(()=>a.writeBuffer(1,new Float64Array(2)),TypeError);
  assert.throws(()=>a.writeBuffer(2,new Uint8Array([2])),RangeError);assert.equal(a.readBuffer(2)[0],0);
  a.destroy();a.destroy();assert.equal(ba.listenerCount,0);assert.throws(()=>a.readBuffer(0));assert.throws(()=>a.writeBuffer(1,float));
  assert.equal(b.mounted,true);b.destroy();
}else if(mode==='busy'){
  const root=main(),btn=button(1),out=new Elem('output','','2 text'),errors=[];root.append(btn,out);
  const app=await mountUI(root,module,{buffers:[{storage:'u8',length:1}],onError:e=>errors.push(e)});
  let texts=[];
  Object.defineProperty(out,'textContent',{set(v){
    assert.throws(()=>app.readBuffer(0),/during a handler/);assert.throws(()=>app.writeBuffer(0,new Uint8Array([7])),/during a handler/);
    assert.throws(()=>app.destroy(),/borrowed/);btn.fire('click');texts.push(v);
  }});
  btn.fire('click');btn.fire('click');assert.deepEqual(texts,['1','2']);assert.equal(app.readBuffer(0)[0],2);
  assert.deepEqual(errors,[]);app.destroy();assert.equal(btn.listenerCount,0);
}else if(mode==='recovery'){
  const root=main(),a=button(2),b=button(3);root.append(a,b);
  const bool=spec('bool',new Uint8Array([1])),u8={storage:'u8',length:1};
  for(const buffers of [undefined,[],[bool], [u8,u8],[spec('bool',new Uint8Array([3])),u8],
    [bool,spec('u8',new Uint32Array(1))],[spec('bool',new Uint8Array(new SharedArrayBuffer(1))),u8],[bool,{storage:'u8',length:-1}],[bool,{storage:'u8',length:1,data:new Uint8Array(1)}],
    [bool,{storage:'u32',length:1}],[{storage:'bool',length:0},u8],[bool,{storage:'u8',length:0}],
    // Blank/sparse entry in the slot plan must not silently pass.
    Array(2)]){
    await assert.rejects(()=>mountUI(root,module,{buffers}));assert.equal(a.listenerCount,0);
  }
  for(const [btn,error] of [[a,WebAssembly.RuntimeError],[b,Error]]){
    const errors=[],app=await mountUI(root,module,{buffers:[bool,u8],onError:e=>errors.push(e)});
    assert.equal(app.readBuffer(1)[0],1);btn.fire('click');assert.equal(errors.length,1);assert(errors[0] instanceof error);
    assert.equal(app.mounted,false);assert.equal(btn.listenerCount,0);assert.throws(()=>app.readBuffer(0));app.destroy();
  }
}else if(mode==='oracle'){
  const mods=[module,...extra.map(f=>new WebAssembly.Module(fs.readFileSync(f)))];
  assert(abi(mods[0],'cicada.web-ranges.v1').loops>0);
  assert.equal(WebAssembly.Module.customSections(mods[1],'cicada.web-ranges.v1').length,0);
  assert.deepEqual(abi(mods[2],'cicada.ui-buffers.v1'),{init:'f4',event:'f5'});
  const texts=['—','ready','bad trace','too many','bad fps','empty'],enc=new TextEncoder();
  function dom(){
    const root=main(),node=new Map();
    for(const [id,t,k,cap] of [[1,'input','number','number write-number invalid input'],[2,'input','checkbox','checked write-checked change'],
        [3,'button','button','click'],...[10,11,12,13,14,15,16,17,18,19,20,21].map(i=>[i,'span','','text'])]){
      const e=new Elem(t,k,id+' '+cap);root.append(e);node.set(id,e);
    }
    node.get(1).value='60';return {root,node};
  }
  let seed=452311;const rand=()=>seed=(Math.imul(seed,1664525)+1013904223)>>>0;
  const cases=['','  \n\t\r','0','0.000','16.667',' \uFEFF16.7','1e2','1.','1.0030','-0.1','0.001\r1000.000','1000.001',
    '1. 2','۱۶','\uFEFF1\r\n2\n\t3.000 ','0x10','1\u2028','1,25','5\n2\n2-4','1\0','00.020','0'.repeat(768)+'1','9999999999999999999',
    '1\n'.repeat(32768),'1\n'.repeat(32769)];
  for(let c=0;c<72;c++){
    const n=rand()%61,rows=[];
    for(let i=0;i<n;i++){
      const us=1+rand()%999999;rows.push((rand()%3?' ':'\t')+(us/1000).toFixed(3)+(rand()%3?'':' '));
    }
    cases.push(rows.join(c%2?'\n':'\r\n'));
  }
  for(const str of cases){
    const data=enc.encode(str),us=new Uint32Array(Math.min(32768,data.length)),bins=new Uint32Array(4);
    const out=new Map(),args={fps:60,skip:false,invalid:false,n:0};
    const ref=reference({num:()=>args.fps,setNum:(id,v)=>args.fps=v,flag:()=>args.skip,setFlag:(id,v)=>args.skip=v,
      label:(id,k)=>(out.set(id,texts[k]),0),display:(id,v,d)=>(out.set(id,v.toFixed(d)),0),invalid:(id,v)=>args.invalid=v,
      memory:()=>args.n,remember:(id,v)=>args.n=v});
    assert.equal(ref.init(data,us,bins),0);
    const apps=[];
    for(const m of mods){
      const t=dom(),app=await mountUI(t.root,m,{buffers:[spec('u8',data),{storage:'u32',length:us.length},{storage:'u32',length:4}],
        texts,state:[0n],onError:e=>{throw e;}});
      apps.push({...t,app});
    }
    function check(){
      for(const {app,node} of apps){
        assert.equal(app.mounted,true);
        assert.equal(node.get(1).getAttribute('aria-invalid'),args.invalid?'true':null);
        for(const [id,v] of out)assert.equal(node.get(id).textContent,v,'output '+id);
        assert.deepEqual(app.readBuffer(1),us);assert.deepEqual(app.readBuffer(2),bins);
      }
    }
    check();
    for(const fps of [240,1,2.5,NaN]){
      args.fps=fps;ref.event(1,1,data,us,bins);
      for(const {node} of apps){const t=node.get(1);t.value=Number.isNaN(fps)?'':String(fps);t.fire('input');}
      check();
    }
    args.skip=true;ref.event(2,2,data,us,bins);for(const {node} of apps){node.get(2).checked=true;node.get(2).fire('change');}check();
    ref.event(3,3,data,us,bins);for(const {node} of apps)node.get(3).fire('click');check();
    for(const {app} of apps)app.destroy();
  }
}else throw new Error('unknown mode');
