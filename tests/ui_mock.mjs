// Minimal DOM doubles so the actual Wasm/host ABI can be tested with Node
// alone. Real DOM/touch/focus/security checks live in the Chromium verifier.
export class Elem {
  constructor(tag,type='',decl=''){
    this.namespaceURI='http://www.w3.org/1999/xhtml';this.localName=tag;this.type=type;
    this.nodeType=1;this.isConnected=true;this.attrs=new Map();this.children=[];this.parent=null;this.listeners=new Map();
    this.value='';this.checked=false;this.hidden=false;this.disabled=false;this.textContent='';
    if(decl)this.attrs.set('data-ci',decl);
  }
  get childElementCount(){return this.children.length;}
  hasAttribute(k){return this.attrs.has(k);}
  getAttribute(k){return this.attrs.get(k)??null;}
  setAttribute(k,v){this.attrs.set(k,String(v));}
  removeAttribute(k){this.attrs.delete(k);}
  append(...children){for(const x of children){if(x.parent)x.parent.children=x.parent.children.filter(c=>c!==x);x.parent=this;this.children.push(x);}}
  contains(node){return node===this||this.children.some(c=>c.contains(node));}
  querySelectorAll(){return this.children.flatMap(c=>[...(c.hasAttribute('data-ci')?[c]:[]),...c.querySelectorAll()]);}
  cloneNode(){const c=new Elem(this.localName,this.type);c.attrs=new Map(this.attrs);return c;}
  get valueAsNumber(){return this.value===''?NaN:Number(this.value);}
  set valueAsNumber(v){
    if(this.type==='range')v=Math.max(Number(this.attrs.get('min')??0),Math.min(Number(this.attrs.get('max')??100),v));
    this.value=String(v);
  }
  addEventListener(k,f){if(!this.listeners.has(k))this.listeners.set(k,new Set());this.listeners.get(k).add(f);}
  removeEventListener(k,f){this.listeners.get(k)?.delete(f);}
  fire(k){for(const f of [...(this.listeners.get(k)||[])])f();}
  get listenerCount(){return [...this.listeners.values()].reduce((t,s)=>t+s.size,0);}
}
