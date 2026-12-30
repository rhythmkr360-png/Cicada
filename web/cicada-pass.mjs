/** Opt-in adapter for a trusted compact export: input arrays, output arrays,
 * then scalars. Reuses private loans, not Wasm views. No implicit result cache.
 */
import {openCompactArrays} from './cicada-compact.mjs';

const passLayouts=new Map([
  ['u8',[Uint8Array,'I']],['u32',[Uint32Array,'I']],['i64',[BigInt64Array,'I']],
  ['f64',[Float64Array,'D']],['bool',[Uint8Array,'B']]
]);

export async function openBufferPass(source,name,inputs,outputs,imports={}) {
  if(typeof name!=='string'||!name||!Array.isArray(inputs)||!Array.isArray(outputs)||
      !inputs.length||!outputs.length||inputs.length+outputs.length>16)throw new TypeError('Expected input and output slots (16 total maximum)');
  function slot(storage) {
    const info=passLayouts.get(storage);
    if(!info)throw new TypeError('Unknown compact storage');
    return {storage,C:info[0],type:info[1],loan:null};
  }
  const ins=Array.from(inputs,slot),outs=Array.from(outputs,slot);
  let rt=await openCompactArrays(source,imports);
  let closed=false,busy=false;
  function idle() {
    if(closed||busy)throw new Error(closed?'Cicada pass is closed':'Cicada pass is busy');
  }
  const alloc=(s,n)=>rt.allocate(s.type,n,s.storage);
  // Expected, when supplied, is the exact JS scalar representation. A trap or
  // mismatch leaves the last JS output alone but does NOT undo Wasm writes.
  function call(reuse,lengths,args,expected){
    idle();busy=true;
    try{
      if(!Array.isArray(lengths)||lengths.length!==outs.length||!Array.isArray(args)||ins.some(s=>!s.loan))
        throw new TypeError('Missing inputs or invalid compact pass arguments');
      const sizes=Array.from(lengths,(n,i)=>{
        if(!Number.isSafeInteger(n)||n<0||n>(64<<20)/outs[i].C.BYTES_PER_ELEMENT)throw new RangeError('Invalid output length');
        return n;
      });
      const fresh=[];
      try{
        for(let i=0;i<outs.length;i++)if(outs[i].loan?.length!==sizes[i])fresh.push([outs[i],alloc(outs[i],sizes[i])]);
      }catch(e){for(const [,h] of fresh)h.close();throw e;}
      for(const [s,h] of fresh){s.loan?.close();s.loan=h;}
      const value=rt.run(name,...ins.map(s=>s.loan),...outs.map(s=>s.loan),...args);
      if(expected!==undefined&&!Object.is(expected,value))throw new RangeError('Unexpected Cicada pass result');
      const views=outs.map(s=>{
        const n=s.loan.length,bytes=n*s.C.BYTES_PER_ELEMENT;
        // Keep the backing store, not a caller-visible typed array object.
        // A transferred/detached or wrong-size result is replaced.
        return reuse&&bytes&&s.scratch?.byteLength===bytes?new s.C(s.scratch):new s.C(n);
      });
      for(let i=0;i<outs.length;i++){
        outs[i].loan.readInto(views[i]);if(reuse)outs[i].scratch=views[i].buffer;
      }
      return [value,...views];
    }finally{busy=false;}
  }
  return Object.freeze({
    // A matching key explicitly asks to KEEP the resident input, including
    // any prior kernel writes. Use a new key after editing in-place JS data.
    input(i,key,load) {
      idle();
      if(!Number.isInteger(i)||i<0||i>=ins.length||typeof load!=='function')throw new TypeError('Invalid input slot or reader');
      const s=ins[i];if(s.loan&&Object.is(key,s.key))return;
      busy=true;
      try{
        const data=load();
        if(!ArrayBuffer.isView(data)||!(data.buffer instanceof ArrayBuffer)||
            !(data instanceof s.C||(s.storage==='u8'&&data instanceof Uint8ClampedArray)))throw new TypeError('Expected local non-shared typed input');
        // Also checks for a detached backing store; preserve subarray offsets.
        const v=new s.C(data.buffer,data.byteOffset,data.length);
        if(s.loan&&s.loan.length===v.length)s.loan.write(v);
        else{
          const fresh=alloc(s,v.length);
          try{fresh.write(v);}catch(e){fresh.close();throw e;}
          s.loan?.close();s.loan=fresh;
        }
        s.key=key;
      }finally{busy=false;}
    },
    // Independent JS snapshots. Neither method exposes Wasm memory.
    run(lengths,args=[],expected){return call(false,lengths,args,expected);},
    // Reuse JS backing stores for live previews, overwritten on the next
    // successful update of that shape. A plain run() leaves those stores alone.
    update(lengths,args=[],expected){return call(true,lengths,args,expected);},
    close() {
      if(closed)return;idle();closed=true;
      for(const s of [...ins,...outs]){s.loan?.close();s.loan=null;delete s.key;delete s.scratch;}
      rt=null;
    }
  });
}
