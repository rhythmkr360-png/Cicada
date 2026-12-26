/** Checked, instance-local loans over the Cicada web-arrays v2 ABI.
 * No permanent views into linear memory escape, including across memory.grow.
 * The trusted host controls allocation. One run() is a synchronous Wasm call.
 */
const types = new Map([['D', 'f64'], ['I', 'i64'], ['B', 'bool']]);
const layouts = new Map([
  ['u8', [Uint8Array, 0, 'I']], ['u32', [Uint32Array, 2, 'I']],
  ['i64', [BigInt64Array, 3, 'I']], ['f64', [Float64Array, 3, 'D']],
  ['bool', [Uint8Array, 0, 'B']],
]);
const PAGE = 65536, MAX_ARRAY_BYTES = 64 * 1024 * 1024, MAX_MEMORY = 256 * 1024 * 1024;

// Wasm data is little-endian. Do not silently reinterpret it on a big-endian host.
const littleEndian = new Uint8Array(new Uint16Array([1]).buffer)[0] === 1;

export async function openCompactArrays(source, imports = {}) {
  if (!littleEndian) throw new Error('The Cicada typed-array bridge needs a little-endian host');
  if (typeof source === 'string' || source instanceof URL) {
    const url = new URL(source, document.baseURI);
    if (url.origin !== location.origin) throw new Error('Wasm URL must be same-origin; pass bytes for another source');
    const response = await fetch(url, {redirect: 'error'});
    if (!response.ok) throw new Error(`Wasm load failed: ${response.status}`);
    source = await response.arrayBuffer();
  }
  const module = source instanceof WebAssembly.Module ? source : await WebAssembly.compile(source);
  const sections = WebAssembly.Module.customSections(module, 'cicada.web-arrays.v2');
  if (sections.length !== 1) throw new TypeError('Missing or ambiguous Cicada web-arrays v2 ABI');
  const entries = JSON.parse(new TextDecoder().decode(sections[0]));
  const instance = await WebAssembly.instantiate(module, imports);
  const memory = instance.exports['cicada.memory'], api = new Map(), owned = new WeakMap();
  if (!(memory instanceof WebAssembly.Memory)) throw new TypeError('Missing Cicada linear memory');
  for (const [name, signature, result, contract] of entries) {
    const fn = instance.exports[name];
    if (typeof name !== 'string' || api.has(name) || typeof fn !== 'function' ||
        typeof signature !== 'string' || !/^[ibdIBD]*$/.test(signature) ||
        fn.length !== signature.length || !['i','b','d'].includes(result))
      throw new TypeError('Invalid Cicada export signature');
    if (contract!==undefined && (!Array.isArray(contract) || contract.length!==signature.length ||
       contract.some((v,i)=>types.has(signature[i]) ? layouts.get(v)?.[2]!==signature[i] : v!==null)))
      throw new TypeError('Invalid Cicada compact storage contract');
    api.set(name, {fn, signature, result, contract});
  }

  let high = 0, busy = false;
  const holes = []; // Sorted, disjoint, coalesced byte ranges [start, end).
  function idle() {
    if (busy) throw new Error('Cicada arrays are borrowed during a synchronous call');
  }
  function take(size) {
    if (!size) return 0;
    for (let i=0; i<holes.length; i++) {
      const h = holes[i];
      if (h[1]-h[0] < size) continue;
      const at = h[0]; h[0] += size;
      if (h[0] === h[1]) holes.splice(i,1);
      return at;
    }
    const at = high, end = at + size;
    if (end > MAX_MEMORY) throw new RangeError('Cicada array arena exceeds 256 MiB');
    const extra = end - memory.buffer.byteLength;
    if (extra > 0) memory.grow(Math.ceil(extra / PAGE)); // Commit only after successful growth.
    high = end;
    return at;
  }
  function give(start,end) {
    if (start === end) return;
    let i = 0; while (i<holes.length && holes[i][0] < start) i++;
    if (i>0 && holes[i-1][1]===start) start=holes.splice(--i,1)[0][0];
    if (i<holes.length && holes[i][0]===end) end=holes.splice(i,1)[0][1];
    if (end===high) high=start;
    else holes.splice(i,0,[start,end]);
  }
  function allocate(type, length, storage=types.get(type)) {
    idle();
    const layout = layouts.get(storage);
    if (!layout || layout[2]!==type) throw new TypeError('Invalid Cicada array type or compact storage');
    const [C, tag] = layout, stride = 1<<tag;
    if (!Number.isSafeInteger(length) || length<0 || length>MAX_ARRAY_BYTES/stride)
      throw new RangeError('Invalid Cicada array length');
    // Reserve to the next 8-byte boundary: no misaligned starts, even when
    // differently sized allocations are adjacent. Padding is not addressable.
    const size = Math.ceil(length*stride/8)*8;
    const start=take(size), span=(BigInt(tag)<<62n)|(BigInt(length)<<32n)|BigInt(start);
    let live = true;
    const view=()=>new C(memory.buffer,start,length);
    view().fill(storage==='i64' ? 0n : 0);
    function check(array) {
      idle();
      if (!live) throw new Error('Cicada buffer was released');
      if (!(array instanceof C) || array.length!==length) throw new TypeError(`Expected ${C.name} of length ${length}`);
    }
    const buffer = Object.freeze({
      type, length, storage, byteLength:length*stride,
      write(input) {
        check(input);
        if (type==='B') for (const x of input) if(x>1) throw new RangeError('Cicada B inputs must contain 0 or 1');
        view().set(input);
      },
      readInto(output) {
        check(output);
        const v=view();
        output.set(v);
        return output;
      },
      // Bounded snapshot of logical output, not a persistent Wasm view.
      readPrefix(count) {
        idle();
        if (!live) throw new Error('Cicada buffer was released');
        if(!Number.isSafeInteger(count)||count<0||count>length)throw new RangeError('Invalid Cicada snapshot length');
        return new C(memory.buffer,start,count).slice();
      },
      close() {
        idle(); if (!live) return;
        live=false; owned.delete(buffer); give(start,start+size);
      },
    });
    owned.set(buffer,{type,span,storage});
    return buffer;
  }
  function run(name,...args) {
    idle();
    const entry=api.get(name);
    if (!entry || args.length!==entry.signature.length) throw new TypeError('Unknown Cicada export or wrong argument count');
    const raw=args.map((value,i)=>{
      const t=entry.signature[i];
      if(types.has(t)) {
        const found=owned.get(value);
        if (!found || t!==found.type) throw new TypeError('Expected live, same-instance Cicada '+t+' buffer');
        if (entry.contract && entry.contract[i]!==found.storage) throw new TypeError('Cicada storage contract requires '+entry.contract[i]);
        return found.span;
      }
      if (t==='d' && typeof value==='number') return value;
      if (t==='i' && typeof value==='bigint' && BigInt.asIntN(64,value)===value) return value;
      if (t==='b' && (typeof value==='boolean' || value===0 || value===1)) return value?1:0;
      throw new TypeError('Invalid Cicada scalar '+t);
    });
    busy=true;
    try { const result=entry.fn(...raw); return entry.result==='b' ? Boolean(result) : result; }
    finally { busy=false; }
  }
  return Object.freeze({allocate,run,get reservedBytes(){return memory.buffer.byteLength;}});
}
