// Ordinary JS controller for the same visible shelf, keys, text and actions.
// Uses JS strings directly rather than copying them through a Wasm boundary.
export function mountQueue(root,titles){
 const q=root.querySelector('[data-ci^="1 "]'),reset=root.querySelector('[data-ci^="2 "]'),
  list=root.querySelector('[data-ci^="3 "]'),count=root.querySelector('[data-ci^="4 "]'),message=root.querySelector('#message');
 const entries=titles.split('\n').map(title=>({title,pin:false,removed:false}));
 const fold=s=>s.replace(/[A-Z]/g,v=>v.toLowerCase());
 const rows=new Map(),actions=new WeakMap(),encoder=new TextEncoder();
 let composing=false,last;
 function refresh(){
  if(!q.value.isWellFormed()||encoder.encode(q.value).length>128){message.textContent='Search is limited to 128 UTF-8 bytes. Shorten your query.';return false;}
  const word=fold(q.value),items=entries.filter(v=>!v.removed&&fold(v.title).includes(word)).sort((a,b)=>Number(b.pin)-Number(a.pin));
  const keep=new Set(items),focus=list.ownerDocument.activeElement,was=actions.get(focus),previous=was?Array.from(list.children).indexOf(focus.parentElement):-1;
  for(const [entry,li] of rows)if(!keep.has(entry)){li.remove();rows.delete(entry);}
  let before=list.firstElementChild;
  for(const entry of items){
   let li=rows.get(entry);if(!li){
    li=document.createElement('li');const title=document.createElement('span'),pin=document.createElement('span');
    title.textContent=entry.title;li.append(title,pin);
    for(const [i,name] of ['Pin / unpin','Remove'].entries()){
     const b=document.createElement('button');b.type='button';b.textContent=name;actions.set(b,{entry,i});li.append(b);}
    rows.set(entry,li);
   }
   const status=entry.pin?'Pinned':'';
   if(li.children[1].textContent!==status)li.children[1].textContent=status;
   if(before!==li)list.insertBefore(li,before);before=li.nextElementSibling;
  }
  if(was&&document.activeElement!==focus){
   const row=rows.get(was.entry)||list.children[Math.min(previous,items.length-1)];
   (row?.children[was.i+2]||list).focus({preventScroll:true});
  }
  count.textContent=String(items.length);message.textContent='';return true;
 }
 const input=e=>{if(!composing&&!e.isComposing){if(last!==q.value)refresh();last=undefined;}};
 const begin=()=>{composing=true;last=undefined;},end=()=>{composing=false;last=q.value;refresh();};
 const click=e=>{if(composing)return;const a=actions.get(e.target);
  if(!q.value.isWellFormed()||encoder.encode(q.value).length>128){refresh();return;}
  if(a&&rows.get(a.entry)?.contains(e.target)){if(a.i===0)a.entry.pin=!a.entry.pin;else a.entry.removed=true;refresh();}};
 const restore=()=>{if(!composing&&q.value.isWellFormed()&&encoder.encode(q.value).length<=128){for(const v of entries)v.pin=v.removed=false;refresh();}};
 const listeners=[[q,'input',input],[q,'compositionstart',begin],[q,'compositionend',end],[list,'click',click],[reset,'click',restore]];
 for(const [el,k,f] of listeners)el.addEventListener(k,f);refresh();
 return {destroy(){for(const [el,k,f] of listeners)el.removeEventListener(k,f);for(const el of rows.values())el.remove();rows.clear();}};
}
