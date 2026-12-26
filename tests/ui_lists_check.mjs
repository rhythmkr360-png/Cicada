import assert from 'node:assert/strict';
import fs from 'node:fs';
import {mountUI} from '../web/cicada-ui.mjs';
import {Elem} from './ui_mock.mjs';
const [mode,file]=process.argv.slice(2),wasm=fs.readFileSync(file);
class Node extends Elem{
 get childNodes(){return this.children;}
 get parentNode(){return this.parent;}
 get firstElementChild(){return this.children[0]??null;}
 get nextElementSibling(){return this.parent?.children[this.parent.children.indexOf(this)+1]??null;}
 insertBefore(el,before){
  el.remove();const i=before?this.children.indexOf(before):this.children.length;assert(i>=0);el.parent=this;this.children.splice(i,0,el);
  this.onInsert?.();
 }
 remove(){if(this.parent){this.parent.children.splice(this.parent.children.indexOf(this),1);this.parent=null;
    if(this.contains(this.ownerDocument.activeElement))this.ownerDocument.activeElement=null;}}
 focus(){this.ownerDocument.activeElement=this;}
 emit(k,target=this){for(const fn of [...(this.listeners.get(k)||[])])fn({target});}
}
const dom=()=>{
 const doc={activeElement:null,createElement(tag){const e=new Node(tag);e.ownerDocument=this;return e;}};
 const root=doc.createElement('main'),add=(tag,id,type='')=>{const e=doc.createElement(tag);e.type=type;e.setAttribute('data-ci',id);root.append(e);return e;};
 return {doc,root,add};
};
const setup=()=>{
 const {doc,root,add}=dom(),ul=add('ul','1 list'),btn=[];
 for(let n=2;n<=11;n++)btn[n]=add('button',n+' click','button');
 const errors=[],s={id:1,columns:1,actions:['Pin'],rowsSlot:0,bytesSlot:1,countState:0,bytesState:1,keyState:2,actionState:3};
 const opt={buffers:[{storage:'u32',length:6},{storage:'u8',length:2}],state:[0n,0n,0n,0n],lists:[s],onError:e=>errors.push(e.message)};
 return {doc,root,ul,btn,opt,s,errors};
};
const values=ul=>ul.children.map(row=>row.children[0].textContent);
if(mode==='interact'){
 const a=setup(),b=setup(),app=await mountUI(a.root,wasm,a.opt),other=await mountUI(b.root,wasm,b.opt);
 await assert.rejects(mountUI(a.root,wasm,a.opt),/mounted/);
 assert.deepEqual(values(a.ul),['A','B']);const [one,two]=a.ul.children,pin=two.children[1];pin.focus();
 let nested=0;a.ul.onInsert=()=>{nested++;a.btn[2].emit('click');assert.throws(()=>app.readBuffer(1));assert.throws(()=>app.destroy());};
 a.ul.emit('click',pin);assert(nested>0);a.ul.onInsert=null;
 assert.deepEqual(values(a.ul),['B','A']);assert.equal(a.ul.children[0],two);assert.equal(a.ul.children[1],one);assert.equal(a.doc.activeElement,pin);
 a.ul.emit('click',b.ul.children[0].children[1]);assert.equal(a.errors.length,0);assert.deepEqual(values(b.ul),['A','B']);
 a.btn[9].emit('click');assert.deepEqual(values(a.ul),[]);a.ul.emit('click',pin);assert.equal(a.errors.length,0);
 a.btn[11].emit('click');assert.deepEqual(values(a.ul),['A','B']);assert.notEqual(a.ul.children[1],two);
 assert.throws(()=>app.writeBuffer(0,new Uint32Array(6)),/managed/);assert.throws(()=>app.writeBuffer(1,new Uint8Array(2)),/managed/);
 let copy=app.readBuffer(0);copy[0]=99;assert.equal(app.readBuffer(0)[0],11);
 app.destroy();app.destroy();assert.equal(a.ul.children.length,0);assert.equal(a.ul.listenerCount,0);
 assert.throws(()=>app.readBuffer(0));(await mountUI(a.root,wasm,a.opt)).destroy();other.destroy();
}else if(mode==='errors'){
 for(let i=2;i<=10;i++){if(i===9)continue;
  const a=setup(),app=await mountUI(a.root,wasm,a.opt);a.btn[i].emit('click');
  assert.equal(a.errors.length,1,String(i));assert(!app.mounted);assert.equal(a.ul.children.length,0);assert.equal(a.ul.listenerCount,0);
  (await mountUI(a.root,wasm,a.opt)).destroy();
 }
}else if(mode==='policy'){
 for(const fn of [
  a=>delete a.opt.lists,a=>a.opt.lists=[],a=>a.opt.lists=[a.s,a.s],a=>a.s.id=2,a=>a.s.columns=5,a=>a.s.columns=0,
  a=>a.s.actions=[''],a=>a.s.actions=['p','p'],a=>a.s.actions=Array(5).fill('p'),a=>a.s.actions=['a'.repeat(65)],
  a=>a.s.url='https://invalid/',a=>a.s.bytesSlot=0,a=>a.s.bytesSlot=3,a=>a.s.keyState=1,a=>a.opt.state[0]=1,
  a=>a.opt.buffers[0].length=7,a=>a.opt.buffers[0].length=1539,a=>a.opt.buffers[1].length=1048577,
  a=>a.opt.buffers[1]={storage:'u8',data:new Uint8Array(2)},a=>a.ul.localName='div',
  a=>a.ul.setAttribute('data-ci','1 list click'),a=>a.ul.append(a.doc.createElement('span')),
 ]){const a=setup();fn(a);await assert.rejects(mountUI(a.root,wasm,a.opt));}
 {const a=setup(),pending=mountUI(a.root,wasm,a.opt);a.s.actions[0]='changed';a.s.bytesSlot=0;a.opt.buffers[0].length=0;
  const app=await pending;assert.equal(a.ul.children[0].children[1].textContent,'Pin');app.destroy();}
 for(const how of ['foreign','moved','button']){
  const a=setup(),app=await mountUI(a.root,wasm,a.opt),row=a.ul.children[0],outside=a.doc.createElement('section');
  if(how==='foreign')a.ul.append(outside);else if(how==='moved')outside.append(a.ul);else row.children[1].type='submit';
  a.btn[11].emit('click');assert.equal(a.errors.length,1);assert(!app.mounted);
  if(how==='moved')assert.equal(a.ul.children[0],row); // never mutate outside root.
  if(how==='foreign')assert.equal(a.ul.children[0],outside);
 }
}else if(mode==='permutations'){
 const {root,add}=dom(),ul=add('ul','1 list'),btn=add('button','2 click','button');
 const app=await mountUI(root,wasm,{layout:[new Uint8Array([1,2,3,4,5]),['list',1,5,5,1,['Mark']]],onError:e=>{throw e;}});
 const nodes=[...ul.children],labels=['A','B','C','D','E'];
 let old=[1,2,3,4,5],moves=0;ul.onInsert=()=>moves++;
 function perms(a){return a.length?a.flatMap((v,i)=>perms(a.filter((_,j)=>j!==i)).map(xs=>[v,...xs])):[[]];}
 // Independent brute-force retained subsequences, not the host algorithm.
 function minMoves(a,b){
  let max=0;for(let mask=0;mask<(1<<a.length);mask++){
   const subset=a.filter((_,i)=>mask&(1<<i)),positions=subset.map(k=>b.indexOf(k));
   if(positions.every((v,i)=>i===0||positions[i-1]<v))max=Math.max(max,subset.length);
  }return a.length-max;
 }
 for(const order of perms(old)){
  moves=0;app.writeBuffer(0,new Uint8Array(order));btn.emit('click');
  assert.deepEqual(values(ul),order.map(k=>labels[k-1]));assert.deepEqual(ul.children,order.map(k=>nodes[k-1]));
  assert.equal(moves,minMoves(old,order),old+' -> '+order);old=order;
 }
 app.writeBuffer(0,new Uint8Array([0,3,0,2,0]));btn.emit('click');assert.deepEqual(ul.children,[nodes[2],nodes[1]]);
 app.writeBuffer(0,new Uint8Array([5,3,1,2,4]));btn.emit('click');assert.deepEqual(values(ul),['E','C','A','B','D']);
 assert.equal(ul.children[1],nodes[2]);assert.equal(ul.children[3],nodes[1]);assert.notEqual(ul.children[0],nodes[4]);app.destroy();
}else if(mode==='layout'){
 const a=setup();delete a.opt.buffers;delete a.opt.lists;delete a.opt.state;
 const options={...a.opt,layout:[['list',1,2,32,1,['Pin']]]};
 for(const patch of [
  {buffers:[]},{textBuffers:[]},{lists:[]},{layout:['u8']},{layout:[['list',1,513,32,1,[]]]},
  {layout:[['list',1,2,32,0,[]]]},{layout:[['list',1,2,1048577,1,[]]]},{layout:[['list',1,2,32,1]]},
  {layout:[['input',1,2],['list',1,2,32,1,[]]]},{layout:Array.from({length:17},()=>['u8',1])},
 ])await assert.rejects(mountUI(a.root,wasm,{...options,...patch}));
 const pending=mountUI(a.root,wasm,options);options.layout[0][5][0]='bad';options.layout[0][2]=0;
 const app=await pending;assert.deepEqual(values(a.ul),['A','B']);assert.equal(a.ul.children[0].children[1].textContent,'Pin');
 const row=a.ul.children[0];a.btn[2].emit('click');assert.deepEqual(values(a.ul),['C','B']);assert.equal(a.ul.children[0],row);
 a.btn[6].emit('click');assert.deepEqual(values(a.ul),['AB']);a.btn[11].emit('click');assert.deepEqual(values(a.ul),['A','B']);
 a.btn[3].emit('click');assert(!app.mounted);assert.equal(a.errors.length,1);
}else if(mode==='both'){
 const {root,add}=dom(),a=add('ul','1 list'),b=add('ol','2 list'),btn=add('button','3 click','button'),errors=[];
 const specs=[0,1].map(i=>({id:i+1,columns:1,actions:['Mark'],rowsSlot:2*i,bytesSlot:2*i+1,
   countState:4*i,bytesState:4*i+1,keyState:4*i+2,actionState:4*i+3}));
 const opt={state:Array(8).fill(0n),buffers:[{storage:'u32',length:3},{storage:'u8',length:1},{storage:'u32',length:3},{storage:'u8',length:1}],lists:specs,onError:e=>errors.push(e.message)};
 for(const patch of [{rowsSlot:0},{bytesSlot:1},{countState:3},{actionState:0}]){
  await assert.rejects(mountUI(root,wasm,{...opt,lists:[specs[0],{...specs[1],...patch}]}),/aliased/);}
 const app=await mountUI(root,wasm,opt);assert.deepEqual(values(a),['A']);assert.deepEqual(values(b),['B']);
 b.emit('click',b.children[0].children[1]);assert.deepEqual(values(a),['A']);assert.deepEqual(values(b),['Q']);
 let writes=0;a.onInsert=()=>writes++;btn.emit('click');assert(!app.mounted);assert.equal(writes,0);assert.equal(errors.length,1);
 // Live UTF-8 and list outputs cannot claim one another's data or length slot.
 const q=add('input','4 input utf8-input','text');
 for(const [slot,lengthState] of [[1,8],[4,2]]){
  await assert.rejects(mountUI(root,wasm,{...opt,state:Array(9).fill(0n),buffers:[...opt.buffers,{storage:'u8',length:5}],
   textBuffers:[{id:4,direction:'input',slot,lengthState}]}),/aliased/);}
}else if(mode==='demo'){
 const {root,add}=dom(),q=add('input','1 input utf8-input','text'),rst=add('button','2 click','button'),ul=add('ul','3 list'),count=add('span','4 text');
 const titles=['A <b>','Café','cAt','京都','\uFEFFx'],src=new TextEncoder().encode(titles.join('\n')),errors=[];
 const app=await mountUI(root,wasm,{state:Array(5).fill(0n),buffers:[{storage:'u8',data:src},{storage:'u8',length:8},{storage:'u8',length:5},{storage:'u32',length:25},{storage:'u8',length:src.length+6}],
  textBuffers:[{id:1,slot:1,lengthState:0,direction:'input'}],lists:[{id:3,columns:2,actions:['Pin','Remove'],rowsSlot:3,bytesSlot:4,countState:1,bytesState:2,keyState:3,actionState:4}],
  onTextError:e=>errors.push(e.message),onError:e=>{throw e;}});
 assert.deepEqual(values(ul),titles);assert.equal(ul.children[0].children[0].children.length,0);assert.equal(count.textContent,'5');
 q.value='CA';q.emit('input');assert.deepEqual(values(ul),titles.slice(1,3));
 ul.emit('click',ul.children[1].children[2]);assert.deepEqual(values(ul),[titles[2],titles[1]]);assert.equal(ul.children[0].children[1].textContent,'Pinned');
 ul.emit('click',ul.children[0].children[3]);assert.deepEqual(values(ul),[titles[1]]);
 q.value='字'.repeat(3);q.emit('input');assert.equal(errors.length,1);assert.deepEqual(values(ul),[titles[1]]);
 q.value='京都';q.emit('input');assert.deepEqual(values(ul),['京都']);q.value='';q.emit('input');rst.emit('click');
 assert.deepEqual(values(ul),titles);app.destroy();
}else throw Error('unknown test');
