/** Scoped, explicit Cicada UI v1 host. Wasm receives only scalar bindings,
 * never selectors, arbitrary JavaScript, HTML markup, Events or DOM nodes.
 */
const HTML = 'http://www.w3.org/1999/xhtml';
const MAX_ID = 2147483647n, LIMIT = 512;
const claims = new WeakSet();
const events = new Map([['input',1n],['change',2n],['click',3n]]);
const textTags = new Set(['span','p','output','strong','small','div','dd','dt','h1','h2','h3']);
const hiddenTags = new Set([...textTags,'section','fieldset','label','input','button']);
const utf8Caps=['utf8-input','utf8-output'];
const MAX_TEXT_BYTES=1<<20; // per slot; slot and state counts remain bounded.
const capabilities = new Set(['list','number','write-number','checked','write-checked','text','hidden','enabled','invalid',...utf8Caps,...events.keys()]);

const numeric = el => el.localName==='input' && (el.type==='number'||el.type==='range');
const checkbox = el => el.localName==='input' && el.type==='checkbox';
const button = el => el.localName==='button' && el.type==='button';
// Text bindings are intentionally explicit, plain non-form fields. HTML
// cannot identify all sensitive text; the page author must never bind it.
const plain = el => (el.localName==='textarea'||(el.localName==='input'&&el.type==='text'))&&
  !el.form&&!el.hasAttribute('name')&&!el.hasAttribute('form')&&!el.hasAttribute('contenteditable')&&
  (!el.hasAttribute('autocomplete')||el.getAttribute('autocomplete')==='off');
function allowed(el,cap,textMode=false,listMode=false) {
  if(el.namespaceURI!==HTML||el.hasAttribute('is'))return false;
  switch(cap){
    case 'list':return listMode&&(el.localName==='ul'||el.localName==='ol');
    case 'utf8-input':return textMode&&plain(el);
    case 'utf8-output':return textMode&&(textTags.has(el.localName)||el.localName==='pre')&&el.childElementCount===0;
    case 'number':case 'write-number':return numeric(el);
    case 'checked':case 'write-checked':return checkbox(el);
    case 'text':return textTags.has(el.localName)&&el.childElementCount===0;
    case 'hidden':return hiddenTags.has(el.localName);
    case 'enabled':return numeric(el)||checkbox(el)||button(el);
    case 'invalid':return numeric(el)||checkbox(el);
    case 'input':case 'change':return numeric(el)||checkbox(el)||(textMode&&plain(el));
    case 'click':return button(el);
    default:return false;
  }
}
function index(id,length) {
  if(typeof id!=='bigint'||id<0n||id>=BigInt(length))throw new RangeError('Invalid Cicada table index');
  return Number(id);
}
function bool(value) {
  if(value!==0&&value!==1)throw new TypeError('Cicada UI expected a boolean');
  return value===1;
}
function signed(value) {
  if(typeof value!=='bigint'||BigInt.asIntN(64,value)!==value)throw new TypeError('Cicada UI expected signed i64');
  return value;
}
function finite(value) {
  if(typeof value!=='number'||!Number.isFinite(value))throw new RangeError('Cicada UI needs a finite number');
  return value;
}
function scalarType(value) {
  if(typeof value==='bigint'){signed(value);return 'i';}
  if(typeof value==='number')return 'd';
  if(typeof value==='boolean')return 'b';
  throw new TypeError('Cicada UI state slots must be BigInt, Number or boolean');
}
function bind(root,textMode,listMode) {
  if(!root||root.nodeType!==1||root.namespaceURI!==HTML||!root.isConnected||root.hasAttribute('data-ci'))
    throw new TypeError('Cicada UI root must be a connected, unbound HTML element');
  const result=new Map();
  for(const el of root.querySelectorAll('[data-ci]')){
    const [key,...caps]=el.getAttribute('data-ci').trim().split(/\s+/);
    if(!/^[1-9][0-9]{0,9}$/.test(key)||BigInt(key)>MAX_ID||result.has(BigInt(key))||
        !caps.length||new Set(caps).size!==caps.length||caps.some(c=>!capabilities.has(c)||!allowed(el,c,textMode,listMode)))
      throw new TypeError('Invalid or duplicate Cicada UI binding: '+key);
    if((caps.includes('list')&&caps.length!==1)||
       (caps.includes('utf8-input')&&(!caps.includes('input')||caps.includes('utf8-output')) )||
       (caps.includes('utf8-output')&&(caps.includes('text')||caps.some(c=>events.has(c))) )||
       (plain(el)&&caps.some(c=>events.has(c))&&!caps.includes('utf8-input')))
      throw new TypeError('Invalid Cicada UTF-8 binding capabilities');
    if(result.size>=LIMIT)throw new RangeError('Too many Cicada UI bindings');
    result.set(BigInt(key),{el,caps:new Set(caps)});
  }
  return result;
}
// Each managed byte slot is mapped once to a binding and signed length
// state. Plans are copied at mount; JS/DOM strings never enter Wasm itself.
function textPlan(bindings,specs,types,buffers){
  if(specs===undefined)return [];
  if(!Array.isArray(specs)||!specs.length||specs.length>16||!Array.isArray(buffers))
    throw new TypeError('Invalid Cicada text buffer plan');
  const ids=new Set(),used=new Set(),lengths=new Set();
  const plan=Array.from(specs,s=>{
    if(!s||typeof s!=='object'||!Number.isSafeInteger(s.id)||s.id<1||BigInt(s.id)>MAX_ID||
        !Number.isInteger(s.slot)||s.slot<0||s.slot>=buffers.length||
        !Number.isInteger(s.lengthState)||s.lengthState<0||types[s.lengthState]!=='i'||
        !['input','output'].includes(s.direction)||ids.has(s.id)||used.has(s.slot)||lengths.has(s.lengthState))
      throw new TypeError('Invalid or duplicate Cicada UTF-8 slot');
    const id=BigInt(s.id),cap='utf8-'+s.direction,binding=bindings.get(id),buffer=buffers[s.slot];
    if(!binding?.caps.has(cap)||!buffer||buffer.storage!=='u8'||Object.hasOwn(buffer,'data')||
        !Number.isSafeInteger(buffer.length)||buffer.length<0||buffer.length>MAX_TEXT_BYTES)
      throw new TypeError('Cicada UTF-8 needs a matching binding and bounded u8 slot');
    ids.add(s.id);used.add(s.slot);lengths.add(s.lengthState);
    return {id,cap,slot:s.slot,lengthState:s.lengthState,capacity:buffer.length,direction:s.direction,el:binding.el};
  });
  for(const [id,{caps}] of bindings)
    if(utf8Caps.some(c=>caps.has(c))&&!ids.has(Number(id)))throw new TypeError('Unmapped Cicada UTF-8 binding');
  return plan;
}
class TextInputError extends RangeError{
  constructor(id,reason){super('Cicada text input '+id+': '+reason);this.binding=Number(id);}
}
function encodeField(value,id,capacity){
  if(typeof value!=='string')throw new TypeError('Cicada UTF-8 input must be a DOM string');
  if(value.length>capacity)throw new TextInputError(id,'byte limit exceeded');
  // TextEncoder alone silently substitutes lone surrogates. Reject them.
  for(let i=0;i<value.length;i++){
    const c=value.charCodeAt(i);
    if(c>=0xd800&&c<=0xdbff){const d=value.charCodeAt(++i);if(!(d>=0xdc00&&d<=0xdfff))throw new TextInputError(id,'unpaired surrogate');}
    else if(c>=0xdc00&&c<=0xdfff)throw new TextInputError(id,'unpaired surrogate');
  }
  const bytes=new Uint8Array(capacity),{read,written}=new TextEncoder().encodeInto(value,bytes);
  if(read!==value.length)throw new TextInputError(id,'byte limit exceeded');
  return {bytes,length:BigInt(written)};
}

export async function prepareUIModule(source) {
  if(typeof source==='string'||source instanceof URL){
    const url=new URL(source,document.baseURI);
    if(!['http:','https:'].includes(url.protocol)||url.origin!==location.origin)
      throw new Error('Cicada UI Wasm URL must be same-origin HTTP(S); use bytes for offline files');
    const r=await fetch(url,{redirect:'error',credentials:'same-origin'});
    if(!r.ok)throw new Error('Cicada UI Wasm load failed: '+r.status);
    source=await r.arrayBuffer();
  }
  return source instanceof WebAssembly.Module?source:WebAssembly.compile(source);
}

// A compact declaration expands to the same checked plans; its order is the
// handler's array order and managed state follows any author-provided state.
function expandSlots(layout,state){
  if(!Array.isArray(layout)||!layout.length||layout.length>16||!Array.isArray(state)||state.length>LIMIT)
    throw new TypeError('Invalid Cicada compact slot declaration');
  const buffers=[],texts=[],lists=[],slots=Array.from(state);
  const storage=new Map([[Uint8Array,'u8'],[Uint32Array,'u32'],[BigInt64Array,'i64'],[Float64Array,'f64']]);
  for(const part of layout){
    const slot=buffers.length,lengthState=slots.length;
    if(Array.isArray(part)){
      const [kind,a,b,c,d,e]=part;
      if((kind==='input'||kind==='output')&&part.length===3){
        buffers.push({storage:'u8',length:b});slots.push(0n);
        texts.push({id:a,slot,lengthState,direction:kind});
      }else if(kind==='list'&&part.length===6){
        // Validate multiplication operands before constructing capacities.
        if(!Number.isSafeInteger(b)||b<0||b>512||!Number.isInteger(d)||d<1||d>4)throw new TypeError('Invalid Cicada list slot dimensions');
        buffers.push({storage:'u32',length:b*(1+2*d)},{storage:'u8',length:c});slots.push(0n,0n,0n,0n);
        lists.push({id:a,rowsSlot:slot,bytesSlot:slot+1,countState:lengthState,bytesState:lengthState+1,
          keyState:lengthState+2,actionState:lengthState+3,columns:d,actions:e});
      }else if(part.length===2&&['u8','u32','i64','f64','bool'].includes(kind)){
        buffers.push({storage:kind,length:a});
      }else throw new TypeError('Unknown Cicada compact slot declaration');
    }else if(ArrayBuffer.isView(part)){
      const kind=storage.get(part.constructor);
      if(!kind)throw new TypeError('Cicada slot needs supported typed data');
      buffers.push({storage:kind,data:part});
    }else buffers.push(part); // Explicit storage (e.g. bool) remains available.
    if(buffers.length>16||slots.length>LIMIT)throw new RangeError('Too many Cicada compact slots');
  }
  return {buffers,textBuffers:texts.length?texts:undefined,lists:lists.length?lists:undefined,state:slots};
}

/** The caller supplies trusted markup, literal strings and scalar initial
 * state. Bindings are snapshotted at mount and cannot be enlarged by Wasm.
 * No state, listeners or node references are shared between mounts.
 */
export async function mountUI(root,source,{texts=[],state=[],buffers,textBuffers,lists,layout,canvas,onTextError=()=>{},onError=error=>console.error(error)}={}) {
  if(layout!==undefined){
    if(buffers!==undefined||textBuffers!==undefined||lists!==undefined)throw new TypeError('Cannot mix Cicada layout with explicit plans');
    ({buffers,textBuffers,lists,state}=expandSlots(layout,state));
  }
  if(!Array.isArray(texts)||texts.length>LIMIT||!Array.isArray(state)||state.length>LIMIT||typeof onError!=='function'||typeof onTextError!=='function')
    throw new TypeError('Invalid Cicada UI options');
  const literals=Array.from(texts),slots=Array.from(state),types=slots.map(scalarType);
  if(literals.some(v=>typeof v!=='string'||v.length>4096))throw new TypeError('Invalid Cicada UI literal table');
  const textMode=textBuffers!==undefined,listMode=lists!==undefined;
  if(listMode){
    if(!Array.isArray(lists)||!lists.length||lists.length>8||lists.some(s=>!Array.isArray(s?.actions)||s.actions.length>4))
      throw new TypeError('Invalid Cicada list plan');
    lists=Array.from(lists,s=>({...s,actions:Array.from(s.actions)}));
  }
  if((textMode||listMode)&&Array.isArray(buffers))buffers=Array.from(buffers,b=>b&&{...b});
  const bindings=bind(root,textMode,listMode),plan=textPlan(bindings,textBuffers,types,buffers);
  const inputText=plan.filter(p=>p.direction==='input'),outputText=plan.filter(p=>p.direction==='output');
  const managed=new Set(plan.map(p=>p.slot)),composing=new Set(),committed=new Map();
  const isStage=canvas!==undefined;
  if(isStage&&(canvas?.localName!=='canvas'||canvas.namespaceURI!==HTML||canvas.hasAttribute('data-ci')||
      canvas.hasAttribute('is')||canvas===root||!root.contains(canvas)||!canvas.isConnected||buffers!==undefined||listMode||textMode))
    throw new TypeError('Cicada stage needs one unbound Canvas descendant and scalar state');
  const owned=[root,...Array.from(bindings.values(),b=>b.el),...(isStage?[canvas]:[])];
  if(owned.some(el=>claims.has(el)))throw new Error('Cicada UI binding is already mounted');
  for(const el of owned)claims.add(el);
  let alive=false,busy=false,cleaned=false,event,loans,listHost,stage;
  const listeners=[];
  function destroy(){
    if(cleaned)return;
    if(busy&&loans)throw new Error('Cicada UI buffers are borrowed during a handler');
    if(busy&&stage)throw new Error('Cicada stage is borrowed during a handler');
    cleaned=true;alive=false;event=null;composing.clear();committed.clear();
    if(stage){stage.destroy();stage=null;}
    if(listHost){listHost.destroy();listHost=null;}
    if(loans){loans.close();loans=null;}
    for(const [el,kind,fn] of listeners)el.removeEventListener(kind,fn);
    for(const el of owned)claims.delete(el);
  }
  function active(){
    if(!alive||!busy)throw new Error('Cicada UI host call outside an active handler');
  }
  function target(id,cap){
    active();
    const binding=bindings.get(id);
    if(!binding||!binding.caps.has(cap)||!root.isConnected||!root.contains(binding.el)||!allowed(binding.el,cap,textMode))
      throw new Error('Cicada UI denied '+cap+' on binding '+String(id));
    return binding.el;
  }
  function stateAt(id,type){
    active();const i=index(id,slots.length);
    if(types[i]!==type)throw new TypeError('Cicada UI state slot type mismatch');
    return i;
  }
  const imports={
    get_number(id){const v=target(id,'number').valueAsNumber;return Number.isFinite(v)?v:NaN;},
    set_number(id,v){
      const el=target(id,'write-number');finite(v);
      // Validate browser normalization on an inert clone before updating the
      // real control. In particular range inputs can silently clamp or snap.
      const check=el.cloneNode(false);check.valueAsNumber=v;
      if(check.valueAsNumber!==v)throw new RangeError('Cicada UI number cannot be represented by control');
      el.valueAsNumber=v;return 0n;
    },
    get_checked(id){return target(id,'checked').checked?1:0;},
    set_checked(id,v){target(id,'write-checked').checked=bool(v);return 0n;},
    set_text(id,key){target(id,'text').textContent=literals[index(key,literals.length)];return 0n;},
    format_number(id,v,digits){
      const el=target(id,'text'),d=index(digits,7);finite(v);
      if(Math.abs(v)>=1e21)throw new RangeError('Number is too large for fixed decimal formatting');
      el.textContent=v.toFixed(d);return 0n;
    },
    set_hidden(id,v){target(id,'hidden').hidden=bool(v);return 0n;},
    set_enabled(id,v){target(id,'enabled').disabled=!bool(v);return 0n;},
    set_invalid(id,v){const el=target(id,'invalid');if(bool(v))el.setAttribute('aria-invalid','true');else el.removeAttribute('aria-invalid');return 0n;},
    state_i(id){return slots[stateAt(id,'i')];}, state_d(id){return slots[stateAt(id,'d')];},
    state_b(id){return slots[stateAt(id,'b')]?1:0;},
    put_i(id,v){slots[stateAt(id,'i')]=signed(v);return 0n;},
    put_d(id,v){const i=stateAt(id,'d');if(typeof v!=='number')throw new TypeError('Expected f64 state');slots[i]=v;return 0n;},
    put_b(id,v){slots[stateAt(id,'b')]=bool(v);return 0n;},
  };
  function invoke(fn,args,initial=false,hit=null){
    if(!alive||busy)throw new Error('Cicada UI handler is unavailable or already running');
    busy=true;
    try{
      if(!textMode&&!listMode){
        const result=fn(...args);
        if(result!==0n)throw new Error('Cicada UI handler failed with status '+String(result));
        return true;
      }
      // Validate every field before mutating any slot or length. Empty the
      // tail on each successful refresh; shorter text cannot read stale bytes.
      let incoming;
      try{incoming=inputText.map(p=>encodeField(target(p.id,p.cap).value,p.id,p.capacity));}
      catch(error){if(initial||!(error instanceof TextInputError))throw error;onTextError(error);return false;}
      for(let i=0;i<inputText.length;i++){
        const p=inputText[i],value=incoming[i];loans.slot(p.slot).write(value.bytes);slots[p.lengthState]=value.length;
      }
      for(const p of outputText)slots[p.lengthState]=-1n;
      listHost?.start(slots,hit);
      const result=fn(...args);
      if(result!==0n)throw new Error('Cicada UI handler failed with status '+String(result));
      // The compact invocation has returned. Validate/decode the complete
      // output set before publishing any dynamic DOM text.
      const outgoing=outputText.map(p=>{
        const el=target(p.id,p.cap),n=slots[p.lengthState];
        if(typeof n!=='bigint'||n<0n||n>BigInt(p.capacity))throw new RangeError('Invalid Cicada UTF-8 output length');
        return [el,new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(loans.slot(p.slot).read().subarray(0,Number(n)))];
      });
      const updates=listHost?.staged(slots,loans);
      for(const [el,value] of outgoing)el.textContent=value;
      listHost?.publish(updates);
      return true;
    }finally{busy=false;}
  }
  try {
    const module=await prepareUIModule(source);
    const classic=WebAssembly.Module.customSections(module,'cicada.ui.v1');
    const compact=WebAssembly.Module.customSections(module,'cicada.ui-buffers.v1');
    const stages=WebAssembly.Module.customSections(module,'cicada.stage.v1');
    const packets=WebAssembly.Module.customSections(module,'cicada.stage-batch.v1');
    if(classic.length+compact.length+stages.length+packets.length!==1||isStage!==Boolean(stages.length||packets.length))throw new TypeError('Missing or ambiguous Cicada UI ABI');
    const sections=packets.length?packets:isStage?stages:compact.length?compact:classic;
    if(listMode&&!compact.length)throw new TypeError('Cicada lists require compact UI');
    if(listMode){
      const {openUILists}=await import('./cicada-ui-lists.mjs');
      listHost=openUILists(root,bindings,lists,types,buffers,plan,managed);
    }
    if(textMode&&!compact.length)throw new TypeError('Cicada UTF-8 requires compact UI');
    if(classic.length&&buffers!==undefined)throw new TypeError('Scalar Cicada UI does not accept buffers');
    const meta=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(sections[0]));
    if(!meta||Object.keys(meta).sort().join(',')!==(isStage?'event,frame,init':'event,init')||typeof meta.init!=='string'||typeof meta.event!=='string'||
       !meta.init||!meta.event||meta.init===meta.event)
      throw new TypeError('Invalid Cicada UI event metadata');
    const approved={'cicada.ui':imports};let packet;
    if(isStage){
      if(typeof meta.frame!=='string'||!meta.frame||[meta.init,meta.event].includes(meta.frame))throw new TypeError('Invalid Cicada stage metadata');
      const {openStage}=await import('./cicada-stage.mjs');
      stage=openStage(root,canvas,active,error=>{destroy();onError(error);});
      Object.assign(approved,stage.imports);
      if(packets.length){
        const {openDrawPacket}=await import('./cicada-stage-batch.mjs');
        const ink=approved['cicada.browser'];
        packet=openDrawPacket(ink,active);
        // No scalar draw escape hatch in a packet module. Math is pure.
        approved['cicada.browser']={sin:ink.sin,cos:ink.cos,atan2:ink.atan2};
        approved['cicada.packet']={flush:packet.flush};
        // Private scalar state cannot inspect the canvas, change its scope,
        // or be observed outside the active mount. DOM effects remain barriers.
        approved['cicada.ui']=Object.fromEntries(Object.entries(imports).map(([key,fn])=>
          [key,/^(state|put)_[idb]$/.test(key)?fn:packet.before(fn)]));
        approved['cicada.stage']={play:packet.before(approved['cicada.stage'].play)};
      }
    }
    for(const item of WebAssembly.Module.imports(module)){
      if(!Object.hasOwn(approved,item.module)||item.kind!=='function'||!Object.hasOwn(approved[item.module],item.name))
        throw new TypeError('Unsupported Cicada UI import: '+item.module+'.'+item.name);
    }
    // Capture exactly the approved names; no user-supplied import object.
    let init,frame;
    if(compact.length){
      const {openUIBuffers}=await import('./cicada-ui-buffers.mjs');
      loans=await openUIBuffers(module,imports,meta,buffers);
      init=loans.init;event=loans.event;
    }else{
      const instance=await WebAssembly.instantiate(module,approved);
      init=instance.exports[meta.init];event=instance.exports[meta.event];
      if(isStage){
        frame=instance.exports[meta.frame];
        if(typeof frame!=='function'||frame.length!==7)throw new TypeError('Invalid Cicada stage frame signature');
        if(packet){packet.bind(instance.exports['cicada.draw-memory']);frame=packet.around(frame);}
      }
      if(typeof init!=='function'||init.length!==0||typeof event!=='function'||event.length!==2)
        throw new TypeError('Invalid Cicada UI handler signatures');
    }
    if(!root.isConnected)throw new Error('Cicada UI root was detached during mount');
    alive=true;invoke(init,[],true);
    if(stage)stage.start((...args)=>invoke(frame,args));
    for(const [id,{el,caps}] of bindings){
      const attach=(kind,fn)=>{listeners.push([el,kind,fn]);el.addEventListener(kind,fn);};
      const editable=caps.has('utf8-input');
      const ensureBinding=kind=>{
        if(!root.isConnected||!root.contains(el)||!allowed(el,kind,textMode)||
           (editable&&!allowed(el,'utf8-input',textMode)))throw new Error('Cicada UI event binding no longer valid');
      };
      const failEvent=error=>{destroy();onError(error);};
      if(caps.has('list'))attach('click',e=>{
        if(!alive||busy||composing.size)return;
        try{const hit=listHost.action(id,e.target);if(hit)invoke(event,[id,4n],false,hit);}
        catch(error){failEvent(error);}
      });
      const dispatch=(kind,code)=>{
        if(!alive||busy||composing.size)return;
        try{ensureBinding(kind);invoke(event,[id,code]);stage?.invalidate();}
        catch(error){failEvent(error);}
      };
      if(editable){
        attach('compositionstart',()=>{if(alive&&!busy){composing.add(id);committed.delete(id);}});
        attach('compositionend',()=>{
          if(!alive||busy)return;
          // Recheck eligibility *before* reading the field, including if
          // a trusted page repurposed a text control during composition.
          try{ensureBinding('input');composing.delete(id);committed.set(id,el.value);}
          catch(error){failEvent(error);return;}
          dispatch('input',1n);
        });
      }
      for(const [kind,code] of events){
        if(!caps.has(kind))continue;
        const fn=e=>{
          if(!alive||busy)return;
          if(editable&&e?.isComposing)return;
          if(editable&&kind==='input'&&committed.has(id)){
            let duplicate;
            try{ensureBinding(kind);duplicate=committed.get(id)===el.value;committed.delete(id);}
            catch(error){failEvent(error);return;}
            if(duplicate)return;
          }
          dispatch(kind,code);
        };
        attach(kind,fn);
      }
    }
    const controller={destroy,get mounted(){return alive;}};
    if(loans){
      function slot(i){
        if(!alive||busy)throw new Error('Cicada UI buffer unavailable during a handler or after destroy');
        return loans.slot(i);
      }
      controller.readBuffer=i=>slot(i).read();
      controller.writeBuffer=(i,input)=>{const dest=slot(i);if(managed.has(i))throw new Error('Cicada UI slot is managed by its binding');dest.write(input);};
    }
    return Object.freeze(controller);
  }catch(error){destroy();throw error;}
}
