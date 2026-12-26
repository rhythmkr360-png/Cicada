/** Internal adapter used only by the --web-ui --web-compact mount.
 * The same instance and the same compact loans serve every handler.
 * No buffer, raw address, exported function or memory view leaves mountUI.
 */
import {openCompactArrays} from './cicada-compact.mjs';

const classes=new Map([
  ['u8',[Uint8Array,'I']],['u32',[Uint32Array,'I']],['i64',[BigInt64Array,'I']],
  ['f64',[Float64Array,'D']],['bool',[Uint8Array,'B']],
]);

// Keep each input stable during validation and copying. A shared backing
// store could be mutated by another worker between those operations.
function localInput(value,C){
  if(!(value instanceof C)||!ArrayBuffer.isView(value)||!(value.buffer instanceof ArrayBuffer))
    throw new TypeError('UI buffer input needs a matching non-shared typed array');
}
export async function openUIBuffers(module,imports,meta,specs){
  const sections=WebAssembly.Module.customSections(module,'cicada.web-arrays.v2');
  if(sections.length!==1)throw new TypeError('Missing or ambiguous compact array ABI');
  const entries=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(sections[0]));
  if(!Array.isArray(entries))throw new TypeError('Invalid compact array ABI');
  const get=name=>{
    const found=entries.filter(row=>Array.isArray(row)&&row[0]===name);
    if(found.length!==1)throw new TypeError('Missing or duplicate compact UI handler');
    return found[0];
  };
  const first=get(meta.init),next=get(meta.event),signature=first[1];
  if(typeof signature!=='string'||!/^[IDB]{1,16}$/.test(signature)||next[1]!=='ii'+signature||
      first[2]!=='i'||next[2]!=='i'||!Array.isArray(specs)||specs.length!==signature.length)
    throw new TypeError('Invalid compact UI handler slots');
  // Validate both contracts and all caller inputs before init can produce
  // any UI effects. Each slot owns a distinct allocation, even if initial
  // host data for two slots comes from the same typed array.
  const plan=Array.from(specs,(s,i)=>{
    if(!s||typeof s!=='object'||!Object.hasOwn(s,'storage')||
        Object.hasOwn(s,'data')===Object.hasOwn(s,'length'))throw new TypeError('Invalid compact UI buffer specification');
    const item=classes.get(s.storage),type=signature[i];
    if(!item||item[1]!==type||(first[3]&&first[3][i]!==s.storage)||(next[3]&&next[3][i+2]!==s.storage))
      throw new TypeError('UI buffer storage does not match handler contract');
    const [C]=item,hasData=Object.hasOwn(s,'data'),data=hasData?s.data:null;
    if(hasData)localInput(data,C);
    const length=hasData?data.length:s.length;
    if(!Number.isSafeInteger(length)||length<0||length>(64<<20)/C.BYTES_PER_ELEMENT)
      throw new RangeError('Invalid compact UI slot length');
    return {C,type,storage:s.storage,length,data};
  });
  if(plan.reduce((sum,p)=>sum+Math.ceil(p.length*p.C.BYTES_PER_ELEMENT/8)*8,0)>(256<<20))
    throw new RangeError('Combined UI buffers exceed the 256 MiB arena');
  const runtime=await openCompactArrays(module,{'cicada.ui':imports}),handles=[],slots=[];
  function close(){for(const h of handles)h.close();handles.length=slots.length=0;}
  try{
    for(const {C,type,storage,length,data} of plan){
      const h=runtime.allocate(type,length,storage);handles.push(h);
      if(data)h.write(data);
      slots.push({write(input){localInput(input,C);h.write(input);},read:()=>h.readInto(new C(length)),readPrefix:n=>h.readPrefix(n)});
    }
    return {
      init:()=>runtime.run(meta.init,...handles),event:(id,kind)=>runtime.run(meta.event,id,kind,...handles),
      slot(i){if(!Number.isInteger(i)||i<0||i>=slots.length)throw new RangeError('Invalid Cicada UI slot index');return slots[i];},
      close,
    };
  }catch(error){close();throw error;}
}
