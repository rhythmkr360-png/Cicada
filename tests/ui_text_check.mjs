import assert from 'node:assert/strict';
import fs from 'node:fs';
import {Elem} from './ui_mock.mjs';
import {mountUI} from '../web/cicada-ui.mjs';
const [, , mode,file,extra]=process.argv,module=new WebAssembly.Module(fs.readFileSync(file));
const el=(tag,type,id,cap)=>new Elem(tag,type,id+' '+cap);
const root=()=>new Elem('main'),capacity=8;
function make(){
 const r=root(),a=el('textarea','textarea',1,'utf8-input input'),b=el('input','text',2,'utf8-input input'),
 x=el('pre','',3,'utf8-output'),y=el('div','',4,'utf8-output'),count=el('output','',5,'text'),click=el('button','button',6,'click');
 a.value='1';b.value='2';r.append(a,b,x,y,count,click);
 const errors=[],invalid=[],options={state:[0n,0n,0n,0n,0n],buffers:Array.from({length:4},()=>({storage:'u8',length:capacity})),
  textBuffers:Array.from({length:4},(_,i)=>({id:i+1,slot:i,lengthState:i,direction:i<2?'input':'output'})),
  onError:e=>errors.push(e),onTextError:e=>invalid.push(e)};
 return {r,a,b,x,y,count,click,options,errors,invalid};
}
const mount=z=>mountUI(z.r,module,z.options);
const bytes=s=>[...new TextEncoder().encode(s)];
if(mode==='interact'){
 const t=make(),other=make(),c=await mount(t),d=await mount(other);
 assert.equal(t.x.textContent,'1');assert.equal(t.y.textContent,'2');
 t.a.value='\ufeff🐍';t.b.value='e\u0301';t.a.fire('input');
 assert.equal(t.x.textContent,'\ufeff🐍');assert.equal(t.y.textContent,'e\u0301');
 assert.deepEqual([...c.readBuffer(0)],[...bytes(t.a.value),0]);assert.equal(other.x.textContent,'1');
 // Every input must stage successfully before any prior slot/length or
 // output changes. Length 3 but byte length 9 is still too large.
 for(const bad of ['字字字','abcdefghi','\ud800','\ud800x','\udc00','a\udc00']){
  const before=[...c.readBuffer(0)],previous=t.x.textContent,oldCount=t.count.textContent;
  t.a.value='changed';t.b.value=bad;t.b.fire('input');
  assert.deepEqual([...c.readBuffer(0)],before);assert.equal(t.x.textContent,previous);assert.equal(t.count.textContent,oldCount);assert(c.mounted);
 }
 assert.equal(t.invalid.length,6);assert(t.invalid.every(e=>e.binding===2));
 t.b.value='🐍🐍';t.b.fire('input');assert.equal(t.y.textContent,'🐍🐍');
 t.a.value='';t.b.value='';t.a.fire('input');assert.equal(t.x.textContent,'');assert(c.readBuffer(0).every(v=>v===0));
 const prior=Number(t.count.textContent);
 t.a.fire('compositionstart');t.a.value='あ';t.a.fire('input');assert.equal(t.x.textContent,'');
 t.b.value='新';t.b.fire('input');assert.equal(t.y.textContent,'');t.a.value='日本';t.a.fire('compositionend');
 assert.equal(t.x.textContent,'日本');assert.equal(t.y.textContent,'新');t.a.fire('input');
 assert.equal(Number(t.count.textContent),prior+1);
 // Reentrant listeners/host APIs during output publication cannot borrow
 // or dispatch again. Input-tail snapshots are copies, not mutable views.
 let writes=0;Object.defineProperty(t.x,'textContent',{set(v){
  writes++;assert.throws(()=>c.readBuffer(0),/during a handler/);assert.throws(()=>c.destroy(),/borrowed/);
  t.a.fire('input');
 }});
 t.a.value='z';t.a.fire('input');assert.equal(writes,1);
 assert.throws(()=>c.writeBuffer(0,new Uint8Array(8)),/managed/);
 assert.throws(()=>c.writeBuffer(3,new Uint8Array(8)),/managed/);
 const copy=c.readBuffer(0);copy[0]=99;assert.equal(c.readBuffer(0)[0],122);
 c.destroy();c.destroy();assert.equal(t.a.listenerCount,0);assert.equal(t.click.listenerCount,0);
 assert(d.mounted);d.destroy();
}else if(mode==='failure'){
 for(const x of ['1','2','3','4']){
  const t=make(),c=await mount(t);t.a.value=x+'changed';t.b.value='also';
  t.click.fire('click');
  assert.equal(t.x.textContent,'1');assert.equal(t.y.textContent,'2');assert.equal(t.errors.length,1);assert(!c.mounted);
  assert.equal(t.a.listenerCount,0);assert.equal(t.click.listenerCount,0);assert.throws(()=>c.readBuffer(0));
  const next=await mount(t);assert.equal(t.x.textContent,x+'changed');next.destroy();
 }
}else if(mode==='policy'){
 for(const change of [
  t=>delete t.options.textBuffers,t=>t.options.textBuffers=[],t=>t.options.textBuffers.pop(),t=>t.options.textBuffers[1].slot=0,
  t=>t.options.textBuffers[2].lengthState=0,t=>t.options.state[0]=0,t=>t.options.textBuffers[1].id=1,
  t=>t.options.buffers[0]={storage:'u32',length:8},t=>t.options.buffers[0]={storage:'u8',data:Uint8Array.of(1)},
  t=>t.options.buffers[0].length=2**20+1,t=>t.options.textBuffers[0].id=999,t=>t.options.textBuffers[0].direction='output',
  t=>t.b.type='password',t=>t.b.type='file',t=>t.b.type='email',t=>t.b.type='tel',t=>t.b.setAttribute('name','secret'),
  t=>t.b.form=new Elem('form'),t=>t.b.setAttribute('autocomplete','current-password'),t=>t.x.localName='script',t=>t.x.append(new Elem('em')),
  t=>t.x.setAttribute('data-ci','3 utf8-output text'),t=>t.a.setAttribute('data-ci','1 utf8-input'),
  t=>t.b.setAttribute('data-ci','2 input'),t=>t.a.value='\ud800',t=>t.a.value='0123456789'
 ]){
  const t=make();change(t);await assert.rejects(()=>mount(t));assert.equal(t.a.listenerCount,0);assert.equal(t.x.textContent,'');
 }
 const scalar=new WebAssembly.Module(fs.readFileSync(extra)),t=make();
 await assert.rejects(()=>mountUI(t.r,scalar,t.options));
 let c=await mount(t);t.b.type='password';t.a.fire('input');assert(!c.mounted);assert.equal(t.errors.length,1);
 t.b.type='text';c=await mount(t);root().append(t.x);t.a.fire('input');assert(!c.mounted);assert.equal(t.errors.length,2);
 for(const kind of ['compositionend','input']){
  const v=make(),app=await mount(v);let reads=0;
  v.b.fire('compositionstart');if(kind==='input')v.b.fire('compositionend');
  v.b.type='password';Object.defineProperty(v.b,'value',{get(){reads++;throw Error('sensitive read');}});
  v.b.fire(kind);assert.equal(reads,0);assert(!app.mounted);assert.equal(v.errors.length,1);
 }
 const u=make(),pending=mount(u);u.options.textBuffers[0].slot=2;u.options.buffers[0].length=2;
 c=await pending;assert.equal(u.x.textContent,'1');c.destroy();
}else if(mode==='outline'){
 const r=root(),a=el('textarea','textarea',1,'utf8-input input'),out=el('pre','',2,'utf8-output'),
 counters=[3,4,5,6].map(id=>el('output','',id,'text'));r.append(a,out,...counters);
 const valid='\ufeff# Title\r\n\r\n> 字 — ₹50 🐍 e\u0301\r\nRoom #7, 2 * 3.\nLast line';
 a.value=valid;const errors=[],c=await mountUI(r,module,{state:[0n,0n],texts:['ready'],buffers:[{storage:'u8',length:65536},{storage:'u8',length:65536}],
 textBuffers:[{id:1,slot:0,lengthState:0,direction:'input'},{id:2,slot:1,lengthState:1,direction:'output'}],onError:e=>errors.push(e)});
 const oracle=s=>s.replace(/^\ufeff/,'').replace(/\r\n|\r/g,'\n').split('\n').map(v=>v.replace(/^(?:#{1,6} |> )/,'')).join('\n');
 function same(){
  const o=oracle(a.value);assert.equal(out.textContent,o);assert.equal(counters[0].textContent,String(bytes(a.value).length));
  assert.equal(counters[1].textContent,String(Math.max(...a.value.replace(/^\ufeff/,'').split(/\r\n|[\r\n]/).map(s=>[...s].length))));
  assert.equal(counters[2].textContent,String(bytes(o).length));assert.equal(counters[3].textContent,'ready');
 }
 same();for(const s of ['# short','# 🐍\r> 字','<img src=x>\0','\ufeff','\ufeff\ufeff','x','# Title\n> राह 🐍 e\u0301\n'.repeat(1800),'']){
  a.value=s;a.fire('input');same();
 }
 assert.deepEqual(errors,[]);c.destroy();
}
