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
    plans.set(id,{...s,id,el:b.el,stride,capacity:r.length/stride,byteCapacity:p.length,rows:new Map(),buttons:new WeakMap(),nodes:new WeakMap(),
      dirty:true,records:[],observer:null,observing:false,cache:new Map(),cacheBytes:0,previousBytes:null,template:null});
  }
  for(const [id,b] of bindings)if(b.caps.has('list')&&!plans.has(id))throw new Error('Unmapped Cicada list');
  const decoder=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true});
  // Actual synchronous mutation records are authoritative, including changes
  // made within a focus/blur callback before its next microtask. Record all
  // mutations (including our own), and conservatively recheck an entire row
  // if a target is unknown. Without MutationObserver use the original scan.
  for(const p of plans.values())if(typeof MutationObserver==='function'){
    p.observer=new MutationObserver(records=>{
      // Only retain a bounded amount of work; large mutation batches fall
      // back to the complete check, never silently drop validation.
      if(p.records.length+records.length>4096){p.records=[];p.dirty=true;}
      else p.records.push(...records);
    });
    observe(p);
  }
  function observe(p){
    if(!p.observer||p.observing)return;
    p.observer.observe(p.el,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['type']});
    p.observing=true;p.dirty=true;
  }
  function suspend(p){
    if(!p.observing)return;
    p.observer.disconnect();p.records=[];p.observing=false;p.dirty=true;
  }
  function checkRow(p,row){
    const child=row.el.childNodes,fields=row.fields,actions=row.actions;
    if(row.el.parentNode!==p.el||child.length!==fields.length+actions.length)throw new Error('Cicada list row is no longer owned');
    for(let j=0;j<fields.length;j++)if(child[j]!==fields[j]||fields[j].childElementCount!==0)
      throw new Error('Cicada list row is no longer owned');
    for(let j=0;j<actions.length;j++){
      const n=actions[j];
      if(child[fields.length+j]!==n||n.childElementCount!==0||n.type!=='button'||n.textContent!==p.actions[j])
        throw new Error('Cicada list row is no longer owned');
    }
  }
  function owned(p){
    if(!root.isConnected||!root.contains(p.el)||p.el.hasAttribute('is')||p.el.children.length!==p.rows.size)
      throw new Error('Invalid Cicada list scope');
    const records=p.observer?.takeRecords()||[],dirtyRows=new Set();
    let full=p.dirty||!p.observing||p.records.length+records.length>4096,order=full;
    if(!full)for(const rs of [p.records,records])for(const r of rs){
      if(r.target===p.el){
        if(r.type!=='childList')continue;
        order=true;
        // A row may have been changed while detached: revalidate it on add.
        for(const e of r.addedNodes){const row=p.nodes.get(e);if(row)dirtyRows.add(row);}
      }else{
        const row=p.nodes.get(r.target)||p.nodes.get(r.target.parentNode);
        if(row)dirtyRows.add(row);else {full=order=true;break;}
      }
    }
    if(order){
      if(p.el.childNodes.length!==p.el.children.length)for(const node of p.el.childNodes)if(node.nodeType!==1&&(node.nodeType!==3||node.textContent.trim()))
        throw new Error('Invalid Cicada list scope');
      let i=0;
      for(const row of p.rows.values())if(p.el.children[i++]!==row.el||row.el.parentNode!==p.el)
        throw new Error('Cicada list row is no longer owned');
    }
    if(full)for(const row of p.rows.values())checkRow(p,row);
    else for(const row of dirtyRows)if(row.el.parentNode===p.el)checkRow(p,row);
    p.records=[];p.dirty=!p.observing;
  }
  function sameBytes(a,b){
    if(!a||a.length!==b.length)return false;
    let i=0;
    if(b.length>=64){
      const words=b.length>>2,x=new Uint32Array(a.buffer,a.byteOffset,words),y=new Uint32Array(b.buffer,b.byteOffset,words);
      for(let j=0;j<words;j++)if(x[j]!==y[j])return false;
      i=words*4;
    }
    for(;i<b.length;i++)if(a[i]!==b[i])return false;
    return true;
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
      const rows=loans.slot(p.rowsSlot).readPrefix(Number(n)*p.stride),bytes=loans.slot(p.bytesSlot).readPrefix(Number(used)),seen=new Set(),items=[];
      // Always copy and compare the current logical bytes. No version hints
      // supplied by Wasm and no hashing: an altered byte cannot reuse text.
      if(!sameBytes(p.previousBytes,bytes)){p.cache.clear();p.cacheBytes=0;}
      p.previousBytes=bytes;
      let work=0,sameOrder=Number(n)===p.rows.size;const previous=p.rows.keys();
      for(let i=0;i<Number(n);i++){
        let at=i*p.stride;const key=rows[at++],fields=[];
        if(!key||seen.has(key))throw new RangeError('Invalid or duplicate Cicada row key');seen.add(key);
        if(sameOrder&&previous.next().value!==key)sameOrder=false;
        for(let c=0;c<p.columns;c++){
          const off=rows[at++],len=rows[at++];work+=len;
          if(off+len>Number(used)||work>(1<<20))throw new RangeError('Invalid Cicada row text span');
          const code=off*1048577+len;
          let value=p.cache.get(code);
          if(value===undefined){
            value=decoder.decode(bytes.subarray(off,off+len));
            if(p.cache.size<2048&&p.cacheBytes+len<=(1<<20)){p.cache.set(code,value);p.cacheBytes+=len;}
          }
          fields.push(value);
        }
        items.push({key,fields});
      }
      changes.push([p,items,sameOrder]);
    }
    return changes;
  }
  function writeFields(row,fields){
    for(let i=0;i<fields.length;i++)if(row.fields[i].textContent!==fields[i])row.fields[i].textContent=fields[i];
  }
  function newRow(p,doc,key){
    let el,cells,actions;
    if(doc.createDocumentFragment){
      // Native deep clones of a private, static template are cheaper than
      // constructing identical controls for every row brought back by search.
      if(!p.template){
        p.template=doc.createElement('li');
        for(let i=0;i<p.columns;i++)p.template.append(doc.createElement('span'));
        for(const label of p.actions){const b=doc.createElement('button');b.type='button';b.textContent=label;p.template.append(b);}
      }
      el=p.template.cloneNode(true);
      cells=[];actions=[];for(let i=0;i<p.columns;i++)cells.push(el.children[i]);
      for(let i=0;i<p.actions.length;i++)actions.push(el.children[i+p.columns]);
    }else{
      el=doc.createElement('li');cells=Array.from({length:p.columns},()=>doc.createElement('span'));actions=p.actions.map(label=>{
        const b=doc.createElement('button');b.type='button';b.textContent=label;return b;});
      el.append(...cells,...actions);
    }
    const row={el,fields:cells,actions};
    p.nodes.set(el,row);
    for(const node of cells)p.nodes.set(node,row);
    for(let i=0;i<actions.length;i++){const b=actions[i];p.nodes.set(b,row);p.buttons.set(b,{p,key,action:i+1});}
    return row;
  }
  // Keep a longest increasing subsequence of surviving old positions.
  // Inserting around these anchors uses the minimum number of row moves.
  function anchors(p,next){
    const positions=new Map();let pos=0;for(const k of p.rows.keys())positions.set(k,pos++);
    const keys=Array.from(next.keys()),tails=[],from=[];
    // Filtering in existing order is common. It needs no binary search.
    let last=-1,sorted=true;const all=new Set();
    for(const k of keys){const v=positions.get(k);if(v===undefined)continue;
      if(v<last){sorted=false;break;}last=v;all.add(k);}
    if(sorted)return all;
    for(let i=0;i<keys.length;i++){
      const v=positions.get(keys[i]);if(v===undefined)continue;
      let lo=0,hi=tails.length;
      while(lo<hi){const mid=(lo+hi)>>1;if(positions.get(keys[tails[mid]])<v)lo=mid+1;else hi=mid;}
      from[i]=lo?tails[lo-1]:-1;tails[lo]=i;
    }
    const keep=new Set();
    for(let i=tails.length?tails[tails.length-1]:-1;i>=0;i=from[i])keep.add(keys[i]);
    return keep;
  }
  function publish(changes){
    for(const [p,items,sameOrder] of changes){
      if(sameOrder){observe(p);for(const {key,fields} of items)writeFields(p.rows.get(key),fields);continue;}
      let shared=0;for(const {key} of items)if(p.rows.has(key))shared++;
      // Mutation records are a poor trade for bulk replacement. Suspend the
      // observer during heavy churn and use the full scope scan next time;
      // it is never safe to assume a disconnected observer saw our writes.
      if(p.rows.size+items.length-2*shared>=Math.max(8,p.rows.size/4))suspend(p);
      else observe(p);
      const doc=p.el.ownerDocument,focus=doc.activeElement,was=p.buttons.get(focus),next=new Map();
      for(const {key,fields} of items){
        const row=p.rows.get(key)||newRow(p,doc,key);writeFields(row,fields);next.set(key,row);
      }
      for(const [k,r] of p.rows)if(!next.has(k))r.el.remove();
      const keep=anchors(p,next),entries=Array.from(next.entries());
      let before=null;
      for(let i=entries.length-1;i>=0;i--){
        const [key,row]=entries[i];
        if(!p.rows.has(key)&&i>0&&!p.rows.has(entries[i-1][0])&&doc.createDocumentFragment){
          const end=i,fragment=doc.createDocumentFragment();
          while(i>0&&!p.rows.has(entries[i-1][0]))i--;
          for(let j=i;j<=end;j++)fragment.append(entries[j][1].el);
          p.el.insertBefore(fragment,before);
        }else if(!keep.has(key)&&(row.el.parentNode!==p.el||row.el.nextElementSibling!==before))p.el.insertBefore(row.el,before);
        before=entries[i][1].el;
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
      p.observer?.disconnect();p.records=[];p.cache.clear();p.previousBytes=null;
      if(root.contains(p.el))for(const row of p.rows.values())if(row.el.parentNode===p.el)row.el.remove();
      p.rows.clear();
    }}
  };
}
