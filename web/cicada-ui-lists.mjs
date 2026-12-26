// Trusted list declarations; row data may choose only keys and bounded plain text.
// Kept out of scalar/text-only mounts. No module-chosen tag, attribute, URL or HTML.
export function openUILists(root,bindings,specs,types,buffers,textPlan,managed){
  if(!Array.isArray(specs)||!specs.length||specs.length>8||!Array.isArray(buffers))
    throw new TypeError('Invalid Cicada list plan');
  const taken=new Set(textPlan.map(p=>p.lengthState)),plans=new Map();
  const validInt=(x,max)=>Number.isSafeInteger(x)&&x>=0&&x<=max;
  const keys='actionState,actions,bytesSlot,bytesState,columns,countState,id,keyState,rowsSlot';
  for(const s of specs){
    if(!s||Object.keys(s).sort().join(',')!==keys||!validInt(s.id,2147483647)||s.id<1||
        !validInt(s.columns,4)||s.columns<1||!Array.isArray(s.actions)||s.actions.length>4||
        Array.from(s.actions).some(v=>typeof v!=='string'||!v.trim()||v.length>64)||
        new Set(s.actions).size!==s.actions.length)throw new TypeError('Invalid Cicada list declaration');
    const id=BigInt(s.id),b=bindings.get(id),stride=1+2*s.columns;
    if(!b?.caps.has('list')||plans.has(id)||b.el.children.length||b.el.textContent.trim())
      throw new Error('Cicada list needs one empty bound container');
    for(const i of [s.countState,s.bytesState,s.keyState,s.actionState]){
      if(!validInt(i,types.length-1)||types[i]!=='i'||taken.has(i))throw new TypeError('Invalid or aliased Cicada list state');
      taken.add(i);
    }
    for(const i of [s.rowsSlot,s.bytesSlot]){
      if(!validInt(i,buffers.length-1)||managed.has(i))throw new TypeError('Invalid or aliased Cicada list slot');
      managed.add(i);
    }
    const r=buffers[s.rowsSlot],p=buffers[s.bytesSlot];
    if(r?.storage!=='u32'||!validInt(r.length,512*stride)||r.length%stride||Object.hasOwn(r,'data')||
        p?.storage!=='u8'||!validInt(p.length,1<<20)||Object.hasOwn(p,'data'))
      throw new TypeError('Cicada list needs bounded u32 rows and u8 text');
    plans.set(id,{...s,id,el:b.el,stride,capacity:r.length/stride,byteCapacity:p.length,rows:new Map(),buttons:new WeakMap()});
  }
  for(const [id,b] of bindings)if(b.caps.has('list')&&!plans.has(id))throw new Error('Unmapped Cicada list');
  const decoder=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true});
  function owned(p){
    if(!root.isConnected||!root.contains(p.el)||p.el.hasAttribute('is')||p.el.children.length!==p.rows.size||
        Array.from(p.el.childNodes).some(n=>n.nodeType!==1&&(n.nodeType!==3||n.textContent.trim())))throw new Error('Invalid Cicada list scope');
    let i=0;
    for(const row of p.rows.values()){
      if(p.el.children[i++]!==row.el||row.el.parentNode!==p.el||row.el.childNodes.length!==row.fields.length+row.actions.length||
         [...row.fields,...row.actions].some((n,j)=>row.el.childNodes[j]!==n||n.childElementCount!==0)||
         row.actions.some((n,j)=>n.type!=='button'||n.textContent!==p.actions[j]))throw new Error('Cicada list row is no longer owned');
    }
  }
  function start(slots,hit){
    for(const p of plans.values()){
      slots[p.countState]=slots[p.bytesState]=-1n;
      slots[p.keyState]=hit?.p===p?BigInt(hit.key):0n;
      slots[p.actionState]=hit?.p===p?BigInt(hit.action):0n;
    }
  }
  function staged(slots,loans){
    const changes=[];
    for(const p of plans.values()){
      owned(p);
      const n=slots[p.countState],used=slots[p.bytesState];
      if(n<0n||n>BigInt(p.capacity)||used<0n||used>BigInt(p.byteCapacity))throw new RangeError('Invalid Cicada list output length');
      const rows=loans.slot(p.rowsSlot).read(),bytes=loans.slot(p.bytesSlot).read(),seen=new Set(),items=[];
      let work=0;
      for(let i=0;i<Number(n);i++){
        let at=i*p.stride;const key=rows[at++],fields=[];
        if(!key||seen.has(key))throw new RangeError('Invalid or duplicate Cicada row key');seen.add(key);
        for(let c=0;c<p.columns;c++){
          const off=rows[at++],len=rows[at++];work+=len;
          if(off+len>Number(used)||work>(1<<20))throw new RangeError('Invalid Cicada row text span');
          fields.push(decoder.decode(bytes.subarray(off,off+len)));
        }
        items.push({key,fields});
      }
      changes.push([p,items]);
    }
    return changes;
  }
  function publish(changes){
    for(const [p,items] of changes){
      const doc=p.el.ownerDocument,focus=doc.activeElement,was=p.buttons.get(focus),next=new Map();
      for(const {key,fields} of items){
        let row=p.rows.get(key);
        if(!row){
          const el=doc.createElement('li'),cells=fields.map(()=>doc.createElement('span')),actions=p.actions.map((label,i)=>{
            const b=doc.createElement('button');b.type='button';b.textContent=label;p.buttons.set(b,{p,key,action:i+1});return b;});
          el.append(...cells,...actions);row={el,fields:cells,actions};
        }
        for(let i=0;i<fields.length;i++)if(row.fields[i].textContent!==fields[i])row.fields[i].textContent=fields[i];
        next.set(key,row);
      }
      for(const [k,r] of p.rows)if(!next.has(k))r.el.remove();
      let before=p.el.firstElementChild;
      for(const row of next.values()){
        if(before!==row.el)p.el.insertBefore(row.el,before);
        before=row.el.nextElementSibling;
      }
      if(was&&doc.activeElement!==focus){
        const index=Array.from(p.rows.keys()).indexOf(was.key),replacement=next.get(was.key)||
          Array.from(next.values())[Math.min(index,next.size-1)];
        const dest=replacement?.actions[was.action-1]||(p.el.hasAttribute('tabindex')?p.el:null);
        if(dest&&root.contains(dest))dest.focus({preventScroll:true});
      }
      p.rows=next;
    }
  }
  return {start,staged,publish,
    action(id,button){
      const p=plans.get(id);owned(p);const hit=p.buttons.get(button);
      return hit&&p.rows.get(hit.key)?.actions[hit.action-1]===button?hit:null;
    },
    destroy(){for(const p of plans.values()){
      if(root.contains(p.el))for(const row of p.rows.values())if(row.el.parentNode===p.el)row.el.remove();
      p.rows.clear();
    }}
  };
}
