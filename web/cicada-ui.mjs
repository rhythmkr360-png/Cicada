/** Scoped, explicit Cicada UI v1 host. Wasm receives only scalar bindings,
 * never selectors, arbitrary JavaScript, HTML markup, Events or DOM nodes.
 */
const HTML = 'http://www.w3.org/1999/xhtml';
const MAX_ID = 2147483647n, LIMIT = 512;
const claims = new WeakSet();
const events = new Map([['input',1n],['change',2n],['click',3n]]);
const textTags = new Set(['span','p','output','strong','small','div','dd','dt','h1','h2','h3']);
const hiddenTags = new Set([...textTags,'section','fieldset','label','input','button']);
const capabilities = new Set(['number','write-number','checked','write-checked','text','hidden','enabled','invalid',...events.keys()]);

const numeric = el => el.localName==='input' && (el.type==='number'||el.type==='range');
const checkbox = el => el.localName==='input' && el.type==='checkbox';
const button = el => el.localName==='button' && el.type==='button';
function allowed(el,cap) {
  if(el.namespaceURI!==HTML||el.hasAttribute('is'))return false;
  switch(cap){
    case 'number':case 'write-number':return numeric(el);
    case 'checked':case 'write-checked':return checkbox(el);
    case 'text':return textTags.has(el.localName)&&el.childElementCount===0;
    case 'hidden':return hiddenTags.has(el.localName);
    case 'enabled':return numeric(el)||checkbox(el)||button(el);
    case 'invalid':case 'input':case 'change':return numeric(el)||checkbox(el);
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
function bind(root) {
  if(!root||root.nodeType!==1||root.namespaceURI!==HTML||!root.isConnected||root.hasAttribute('data-ci'))
    throw new TypeError('Cicada UI root must be a connected, unbound HTML element');
  const result=new Map();
  for(const el of root.querySelectorAll('[data-ci]')){
    const [key,...caps]=el.getAttribute('data-ci').trim().split(/\s+/);
    if(!/^[1-9][0-9]{0,9}$/.test(key)||BigInt(key)>MAX_ID||result.has(BigInt(key))||
        !caps.length||new Set(caps).size!==caps.length||caps.some(c=>!capabilities.has(c)||!allowed(el,c)))
      throw new TypeError('Invalid or duplicate Cicada UI binding: '+key);
    if(result.size>=LIMIT)throw new RangeError('Too many Cicada UI bindings');
    result.set(BigInt(key),{el,caps:new Set(caps)});
  }
  return result;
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

/** The caller supplies trusted markup, literal strings and scalar initial
 * state. Bindings are snapshotted at mount and cannot be enlarged by Wasm.
 * No state, listeners or node references are shared between mounts.
 */
export async function mountUI(root,source,{texts=[],state=[],buffers,onError=error=>console.error(error)}={}) {
  if(!Array.isArray(texts)||texts.length>LIMIT||!Array.isArray(state)||state.length>LIMIT||typeof onError!=='function')
    throw new TypeError('Invalid Cicada UI options');
  const literals=Array.from(texts),slots=Array.from(state),types=slots.map(scalarType);
  if(literals.some(v=>typeof v!=='string'||v.length>4096))throw new TypeError('Invalid Cicada UI literal table');
  const bindings=bind(root),owned=[root,...Array.from(bindings.values(),b=>b.el)];
  if(owned.some(el=>claims.has(el)))throw new Error('Cicada UI binding is already mounted');
  for(const el of owned)claims.add(el);
  let alive=false,busy=false,cleaned=false,event,loans;
  const listeners=[];
  function destroy(){
    if(cleaned)return;
    if(busy&&loans)throw new Error('Cicada UI buffers are borrowed during a handler');
    cleaned=true;alive=false;event=null;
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
    if(!binding||!binding.caps.has(cap)||!root.isConnected||!root.contains(binding.el)||!allowed(binding.el,cap))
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
  function invoke(fn,args){
    if(!alive||busy)throw new Error('Cicada UI handler is unavailable or already running');
    busy=true;
    try{
      const result=fn(...args);
      if(result!==0n)throw new Error('Cicada UI handler failed with status '+String(result));
    }finally{busy=false;}
  }
  try {
    const module=await prepareUIModule(source);
    const classic=WebAssembly.Module.customSections(module,'cicada.ui.v1');
    const compact=WebAssembly.Module.customSections(module,'cicada.ui-buffers.v1');
    if(classic.length+compact.length!==1)throw new TypeError('Missing or ambiguous Cicada UI ABI');
    const sections=compact.length?compact:classic;
    if(classic.length&&buffers!==undefined)throw new TypeError('Scalar Cicada UI does not accept buffers');
    const meta=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(sections[0]));
    if(!meta||Object.keys(meta).sort().join(',')!=='event,init'||typeof meta.init!=='string'||typeof meta.event!=='string'||
       !meta.init||!meta.event||meta.init===meta.event)
      throw new TypeError('Invalid Cicada UI event metadata');
    for(const item of WebAssembly.Module.imports(module)){
      if(item.module!=='cicada.ui'||item.kind!=='function'||!Object.hasOwn(imports,item.name))
        throw new TypeError('Unsupported Cicada UI import: '+item.module+'.'+item.name);
    }
    // Capture exactly the approved names; no user-supplied import object.
    let init;
    if(compact.length){
      const {openUIBuffers}=await import('./cicada-ui-buffers.mjs');
      loans=await openUIBuffers(module,imports,meta,buffers);
      init=loans.init;event=loans.event;
    }else{
      const instance=await WebAssembly.instantiate(module,{'cicada.ui':imports});
      init=instance.exports[meta.init];event=instance.exports[meta.event];
      if(typeof init!=='function'||init.length!==0||typeof event!=='function'||event.length!==2)
        throw new TypeError('Invalid Cicada UI handler signatures');
    }
    if(!root.isConnected)throw new Error('Cicada UI root was detached during mount');
    alive=true;invoke(init,[]);
    for(const [id,{el,caps}] of bindings){
      for(const [kind,code] of events){
        if(!caps.has(kind))continue;
        const fn=()=>{
          if(!alive||busy)return;
          try{
            if(!root.isConnected||!root.contains(el)||!allowed(el,kind))throw new Error('Cicada UI event binding no longer valid');
            invoke(event,[id,code]);
          }catch(error){destroy();onError(error);}
        };
        listeners.push([el,kind,fn]);el.addEventListener(kind,fn);
      }
    }
    const controller={destroy,get mounted(){return alive;}};
    if(loans){
      function slot(i){
        if(!alive||busy)throw new Error('Cicada UI buffer unavailable during a handler or after destroy');
        return loans.slot(i);
      }
      controller.readBuffer=i=>slot(i).read();
      controller.writeBuffer=(i,input)=>slot(i).write(input);
    }
    return Object.freeze(controller);
  }catch(error){destroy();throw error;}
}
