// Private bridge for the explicitly opted-in stage-batch.v1 ABI. The page
// never receives this instance, memory, or any backing typed-array view.
export function openDrawPacket(ink,active) {
  if(new Uint8Array(new Uint16Array([1]).buffer)[0]!==1)throw Error('Drawing packets require a little-endian host');
  const cap=768, stride=10, start=2; // 16-byte header; 80 bytes per record
  let mem,words,args,live=false,draining=false,broken=false;
  function bind(memory) {
    if(!(memory instanceof WebAssembly.Memory)||!(memory.buffer instanceof ArrayBuffer)||
       memory.buffer.byteLength!==65536)throw new TypeError('Invalid private Cicada drawing memory');
    mem=memory;words=new Uint32Array(mem.buffer);args=new Float64Array(mem.buffer);
  }
  function drain() {
    if(broken)throw Error('Cicada drawing packet already failed');
    if(draining)throw Error('Reentrant Cicada drawing packet');
    if(mem.buffer!==words.buffer)throw Error('Cicada drawing memory changed');
    const n=words[0];
    if(n>cap)throw RangeError('Invalid Cicada drawing packet length');
    if(!n)return;
    // Nonshared private memory + synchronous dispatch: no Wasm or external
    // reader/writer can run while mountUI is busy. Reset before replay so a
    // thrown Canvas operation cannot be issued twice by the frame finalizer.
    words[0]=0;draining=true;
    try {
      for(let j=0,k=start;j<n;j++,k+=stride){
        const tag=words[2*k];let r;
        // 5–8 carry calls whose source did not consume the returned status.
        switch(tag>4&&tag<=8?tag-4:tag){
          case 0: ink.clear(NaN,0,0,1);continue; // consume the invalid attempt
          case 1: r=ink.clear(args[k+1],args[k+2],args[k+3],args[k+4]);break;
          case 2: r=ink.circle(args[k+1],args[k+2],args[k+3],args[k+4],args[k+5],args[k+6],args[k+7]);break;
          case 3: r=ink.rect(args[k+1],args[k+2],args[k+3],args[k+4],args[k+5],args[k+6],args[k+7],args[k+8]);break;
          case 4: r=ink.line(args[k+1],args[k+2],args[k+3],args[k+4],args[k+5],args[k+6],args[k+7],args[k+8],args[k+9]);break;
          default:throw RangeError('Invalid Cicada drawing opcode');
        }
        if(r!==0n&&tag<=4)throw RangeError('Invalid Cicada drawing payload');
      }
    } catch(e){broken=true;throw e;} finally{draining=false;}
  }
  function flush(why){
    active();if(!live||why===1)throw Error('Cicada stage drawing outside frame');
    if(why!==0&&why!==2)throw RangeError('Invalid Cicada packet flush reason');
    drain();if(why===2)throw RangeError('Cicada draw limit exceeded');
  }
  function around(fn){
    return (...xs)=>{
      active();if(live)throw Error('Reentrant Cicada batch frame');
      if(!mem||mem.buffer!==words.buffer)throw Error('Cicada drawing memory changed');
      words[0]=0;words[1]=1;words[2]=8192;live=true;broken=false;
      try{return fn(...xs);}
      finally{
        // Preserve prior successful draws even when the program traps or
        // returns a failure status after constructing a partial frame.
        try{if(!broken)drain();}finally{words[1]=0;live=false;}
      }
    };
  }
  // A DOM/state call can observe the canvas or change its ownership.
  // Flush earlier queued primitives before such calls, not before pure math.
  function before(fn){return (...xs)=>{if(live&&words[0])drain();return fn(...xs);};}
  return {bind,around,before,flush};
}
