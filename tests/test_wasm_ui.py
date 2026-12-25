"""Scoped Web UI target: actual Wasm modules with a small Node DOM double."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];CLI=ROOT/'cicada.py'
NODE=shutil.which('node')

class UIWasmTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        self.src=self.d/'case.cicada';self.wasm=self.d/'case.wasm'
    def cli(self,*args,rc=0):
        p=subprocess.run([sys.executable,CLI,*args],capture_output=True,timeout=45)
        self.assertEqual(p.returncode,rc,(args,p.stdout,p.stderr));return p.stdout
    def build(self,src,*flags,rc=0):
        self.src.write_text(src)
        return self.cli('wasm',self.src,'--web-ui',*flags,'-o',self.wasm,rc=rc)
    def js(self,body):
        pre="""
import fs from 'node:fs';import assert from 'node:assert/strict';import {pathToFileURL} from 'node:url';
const {mountUI}=await import(pathToFileURL(process.argv[3]).href);
const {Elem}=await import(pathToFileURL(process.argv[4]).href);
const {makeReference}=await import(pathToFileURL(process.argv[5]).href);
const raw=fs.readFileSync(process.argv[2]),module=new WebAssembly.Module(raw);
"""
        p=subprocess.run([NODE,'--input-type=module','-',self.wasm,ROOT/'web/cicada-ui.mjs',ROOT/'tests/ui_mock.mjs',
                          ROOT/'benchmarks/web-ui/reference.mjs'],input=(pre+body).encode(),capture_output=True,timeout=40)
        self.assertEqual(p.returncode,0,(p.stderr,p.stdout));return p.stdout
    def test_compiler_explicit_scope_handlers_precedes_atomic_writes(self):
        good=':names @90:get(id:i)d=extern("cicada.ui","get_number") @1:init()i=i(get(1)) @2:event(id,kind)i=0'
        self.build(good,'--export','init','--export','event')
        self.wasm.write_bytes(b'previous')
        invalid=[good.replace(')d=extern',')i=extern'),good.replace('get_number','read_secret'),
          good.replace('cicada.ui','libc.so.6'),good.replace('event(id,kind)','event(id)'),
          good.replace('event(id,kind)i=0','event(id,kind)d=0.0'),good.replace('init()i','init(x)i'),
          ':names @1:init(){!1;^0;} @2:event(a,b)i=0']
        for src in invalid:
            with self.subTest(src=src):
                self.build(src,rc=2);self.assertEqual(self.wasm.read_bytes(),b'previous')
        self.src.write_text(good)
        for flags in [(),('--browser',),('--web-ui','--browser'),('--web-ui','--web-compact'),
                      ('--web-ui','--export','init'),('--web-ui','--ui-event','missing'),
                      ('--ui-init','init'),('--ui-prelude',)]:
            self.cli('wasm',self.src,*flags,'-o',self.wasm,rc=2)
            self.assertEqual(self.wasm.read_bytes(),b'previous')

    @unittest.skipUnless(NODE,'Node engine required')
    def test_packed_alias_metadata_prelude_dedup_and_direct_imports(self):
        source=''' :names
@90:read(id:i)d=extern("cicada.ui","get_number")
@91:other(id:i)d=extern("cicada.ui","get_number")
@92:put(id:i,v:d)i=extern("cicada.ui","set_number")
@1:init()i=put(1,read(1)+other(1))
@2:event(id,kind)i=0
'''
        self.build(source,'--export','init','--export','event')
        self.js("""
assert.deepEqual(WebAssembly.Module.imports(module).map(x=>x.name),['get_number','set_number']);
const root=new Elem('main'),n=new Elem('input','number','1 number write-number');n.value='3';root.append(n);
const app=await mountUI(root,module);assert.equal(n.value,'6');app.destroy();
""")
        nb=self.d/'case.nb';self.cli('pack',self.src,'--ownership','checked','-o',nb,rc=2) # native FFI intentionally does not allow this module
        # The packed scalar frontend supports foreign declarations, but its
        # ordinary native checker disallows this target. Serialize the AST
        # through the UI-checked shadow instead; packing need not enable FFI.
        script="""
import niral as nr,wasm_backend as wb
from pathlib import Path
import sys
fs,_=nr.parse_bytes(Path(sys.argv[1]).read_bytes())
wb.checked(fs,False,False,True)
Path(sys.argv[2]).write_bytes(nr.pack(fs))
"""
        # Pack function is the stable AST serializer, not native execution.
        p=subprocess.run([sys.executable,'-c',script,self.src,nb],cwd=ROOT,capture_output=True,timeout=40)
        self.assertEqual(p.returncode,0,(p.stdout,p.stderr))
        self.cli('wasm',nb,'--web-ui','--ui-init','f1','--ui-event','f2','--export','@1','--export','@2','-o',self.wasm)
        self.js("""
const meta=JSON.parse(new TextDecoder().decode(WebAssembly.Module.customSections(module,'cicada.ui.v1')[0]));
assert.deepEqual(meta,{init:'f1',event:'f2'});
const root=new Elem('main'),n=new Elem('input','number','1 number write-number');n.value='4';root.append(n);
const app=await mountUI(root,module);assert.equal(n.value,'8');app.destroy();
""")
        self.build(':names @1:init()i=setNum(1,num(1)*2.0) @2:event(id,k)i=0','--ui-prelude')
        self.js("""
assert.deepEqual(WebAssembly.Module.imports(module).map(x=>x.name),['get_number','set_number']);
const root=new Elem('main'),n=new Elem('input','number','1 number write-number');n.value='5';root.append(n);
const app=await mountUI(root,module);assert.equal(n.value,'10');app.destroy();
""")
        self.wasm.write_bytes(b'old')
        self.build(':names @900000000:user()i=0 @1:init()i=0 @2:event(a,b)i=0','--ui-prelude',rc=2)
        self.assertEqual(self.wasm.read_bytes(),b'old')

    @unittest.skipUnless(NODE,'Node engine required')
    def test_isolated_state_controls_event_kinds_and_destroy(self):
        self.build(''' :names
@1:init()i{
 setNum(1,12.5);setFlag(2,T);label(4,0);hide(5,F);enable(3,T);invalid(1,F);
 remember(0,10);rememberD(1,2.5);rememberB(2,T);^0;
}
@2:event(id,k)i{
 ?id==1&&k==1{rememberD(1,num(1));invalid(1,!(num(1)>=0.0));}
 ?id==2&&k==2:rememberB(2,flag(2));
 ?id==3&&k==3{remember(0,memory(0)+1);hide(5,!memoryB(2));display(4,d(memory(0))+memoryD(1),1);}
 ^0;
}
''','--ui-prelude')
        self.js("""
function make(){
 const root=new Elem('main'),n=new Elem('input','number','1 number write-number invalid input'),
 c=new Elem('input','checkbox','2 checked write-checked change'),btn=new Elem('button','button','3 click enabled'),
 t=new Elem('output','','4 text'),h=new Elem('section','','5 hidden');root.append(n,c,btn,t,h);return {root,n,c,btn,t,h};
}
const a=make(),b=make(),texts=['<img src=x>'],state=[0n,0,false],errors=[];
const aa=await mountUI(a.root,module,{texts,state,onError:e=>errors.push(e)}),bb=await mountUI(b.root,module,{texts,state});
assert.equal(a.t.textContent,'<img src=x>');assert.equal(a.t.childElementCount,0);assert.equal(a.n.value,'12.5');assert.equal(a.c.checked,true);
assert.deepEqual(state,[0n,0,false]);assert.equal(a.btn.disabled,false);assert.equal(a.h.hidden,false);
await assert.rejects(()=>mountUI(a.root,module,{texts,state}),/already mounted/);
a.n.value='-3';a.n.fire('input');assert.equal(a.n.getAttribute('aria-invalid'),'true');
a.n.value='7.5';a.n.fire('input');assert.equal(a.n.getAttribute('aria-invalid'),null);
a.c.checked=false;a.c.fire('change');a.btn.fire('click');assert.equal(a.t.textContent,'18.5');assert.equal(a.h.hidden,true);
b.btn.fire('click');assert.equal(b.t.textContent,'13.5');assert.equal(b.h.hidden,false);
a.n.value='99';a.n.fire('change');a.btn.fire('click');assert.equal(a.t.textContent,'19.5'); // change not bound
aa.destroy();aa.destroy();assert.equal(a.btn.listenerCount,0);assert.equal(a.n.listenerCount,0);a.btn.fire('click');assert.equal(a.t.textContent,'19.5');
const again=await mountUI(a.root,module,{texts,state});assert.equal(a.n.value,'12.5');again.destroy();bb.destroy();assert.equal(bb.mounted,false);
assert.deepEqual(errors,[]);
""")

    @unittest.skipUnless(NODE,'Node engine required')
    def test_capabilities_revalidated_no_sensitive_inputs_or_partial_write(self):
        self.build(''':names
@1:init()i=0
@2:event(id,k)i{?id==2:setNum(1,90.0);:?id==3:label(4,0);:^setNum(99,1.0);^0;}
''','--ui-prelude')
        self.js("""
const errors=[];
function make(decl='1 number write-number'){
 const root=new Elem('main'),v=new Elem('input','range',decl);v.setAttribute('max','30');v.value='15';
 const set=new Elem('button','button','2 click'),write=new Elem('button','button','3 click'),t=new Elem('span','','4 text');
 root.append(v,set,write,t);return {root,v,set,write,t};
}
const a=make(),app=await mountUI(a.root,module,{texts:['<script>alert(1)</script>'],onError:e=>errors.push(e)});
a.write.fire('click');assert.equal(a.t.textContent,'<script>alert(1)</script>');
a.set.fire('click');assert.equal(a.v.value,'15');assert.equal(app.mounted,false);assert.equal(errors.length,1);assert.equal(a.set.listenerCount,0);
// A detached binding, changed control type or unapproved operation cannot
// be accessed even when the existing event target remains inside the root.
for(const mode of ['detached','type','cap']){
 const x=make(mode==='cap'?'1 number':'1 number write-number');
 const c=await mountUI(x.root,module,{onError:e=>errors.push(e)});
 if(mode==='detached'){const outside=new Elem('div');outside.append(x.v);}
 if(mode==='type')x.v.type='password';
 if(mode==='cap')x.v.setAttribute('data-ci','1 number write-number'); // snapshot doesn't enlarge
 x.set.fire('click');assert.equal(x.v.value,'15');assert.equal(c.mounted,false);assert.equal(x.set.listenerCount,0);
}
assert.equal(errors.length,4);
for(const [tag,type,decl,child] of [['input','password','1 number',false],['input','file','1 number',false],['input','email','1 number',false],
 ['script','','1 text',false],['style','','1 text',false],['a','','1 click',false],['button','submit','1 click',false],
 ['div','','1 text',true],['div','','1 hidden hidden',false],['span','','0 text',false],['div','','1 arbitrary',false]]){
 const r=new Elem('main'),v=new Elem(tag,type,decl);if(child)v.append(new Elem('span'));r.append(v);
 await assert.rejects(()=>mountUI(r,module),/Invalid or duplicate/);
}
const dup=new Elem('main');dup.append(new Elem('span','','1 text'),new Elem('span','','1 text'));await assert.rejects(()=>mountUI(dup,module),/duplicate/);
const outer=new Elem('main'),nested=new Elem('section');nested.append(new Elem('button','button','2 click'));outer.append(nested);
const first=await mountUI(outer,module);await assert.rejects(()=>mountUI(nested,module),/already mounted/);
first.destroy();const second=await mountUI(nested,module);second.destroy();
""")

    @unittest.skipUnless(NODE,'Node engine required')
    def test_bad_mount_and_nonzero_handler_cleanup(self):
        self.build(':names @1:init()i=0 @2:event(id,k)i=7')
        self.js("""
const root=new Elem('main'),b=new Elem('button','button','2 click');root.append(b);
await assert.rejects(()=>mountUI(root,new Uint8Array([0,0,0])),WebAssembly.CompileError);
const errors=[],app=await mountUI(root,module,{onError:e=>errors.push(e)});b.fire('click');
assert.equal(app.mounted,false);assert.equal(errors.length,1);assert.match(errors[0].message,/status 7/);
assert.equal(b.listenerCount,0);b.fire('click');assert.equal(errors.length,1);
const next=await mountUI(root,module);next.destroy();
""")
        self.build(':names @1:init()i=setNum(1,99.0) @2:event(id,k)i=0','--ui-prelude')
        self.js("""
const root=new Elem('main'),v=new Elem('input','range','1 number write-number');v.setAttribute('max','20');v.value='4';root.append(v);
for(let j=0;j<2;j++){await assert.rejects(()=>mountUI(root,module),/cannot be represented/);assert.equal(v.value,'4');}
""")

    @unittest.skipUnless(NODE,'Node engine required')
    def test_bill_exact_randomized_reference_control_events_and_prebuilt(self):
        source=(ROOT/'examples/web-bill/split.cicada').read_text()
        self.build(source,'--ui-prelude','--export','init','--export','event')
        self.assertEqual(self.wasm.read_bytes(),(ROOT/'examples/web-bill/split.wasm').read_bytes())
        self.js("""
const texts=['OK','Bad bill','Bad people','Bad tip','—','Remove','Restore'];
const root=new Elem('main'),nodes=new Map();
for(const [id,tag,type,caps] of [[1,'input','number','number write-number invalid input'],[2,'input','number','number write-number invalid input'],
 [3,'input','range','number write-number invalid input'],[4,'input','checkbox','checked write-checked change'],[5,'button','button','click'],[6,'button','button','click'],
 [10,'span','','text'],[11,'span','','text'],[12,'span','','text'],[13,'span','','text'],[14,'span','','text'],[15,'p','','text'],
 [16,'span','','text'],[17,'span','','text'],[20,'div','','hidden'],[21,'span','','text'],[22,'span','','text']]){
 const el=new Elem(tag,type,id+' '+caps);if(id===3)el.setAttribute('max','30');root.append(el);nodes.set(id,el);
}
const errors=[],app=await mountUI(root,module,{texts,state:[10n],onError:e=>errors.push(e)});
const values=new Map(),checks=new Map(),out=new Map(),hidden=new Map(),bad=new Map(),state=[10];
const js=makeReference({
 num:id=>values.get(id),setNum:(id,v)=>values.set(id,v),flag:id=>checks.get(id),setFlag:(id,v)=>checks.set(id,v),
 label:(id,k)=>out.set(id,texts[k]),display:(id,v,d)=>out.set(id,v.toFixed(d)),hide:(id,v)=>hidden.set(id,v),
 invalid:(id,v)=>bad.set(id,v),memory:id=>state[id],remember:(id,v)=>state[id]=v});
js.init();
function check(){
 for(const [id,v] of values)assert(Object.is(nodes.get(id).valueAsNumber,v)||(Number.isNaN(v)&&Number.isNaN(nodes.get(id).valueAsNumber)));
 for(const [id,v] of checks)assert.equal(nodes.get(id).checked,v);
 for(const [id,v] of out)assert.equal(nodes.get(id).textContent,v);
 for(const [id,v] of hidden)assert.equal(nodes.get(id).hidden,v);
 for(const [id,v] of bad)assert.equal(nodes.get(id).getAttribute('aria-invalid'),v?'true':null);
 assert.deepEqual(errors,[]);
}
function set(id,v){nodes.get(id).value=Number.isNaN(v)?'':String(v);values.set(id,v);nodes.get(id).fire('input');js.event(id,1);check();}
function service(v){nodes.get(4).checked=v;checks.set(4,v);nodes.get(4).fire('change');js.event(4,2);check();}
function click(id){nodes.get(id).fire('click');js.event(id,3);check();}
check();set(1,100);set(2,3);set(3,0);assert.equal(nodes.get(14).textContent,'33.33');assert.equal(nodes.get(22).textContent,'33.34');assert.equal(nodes.get(21).textContent,'1');
set(1,.01);assert.equal(nodes.get(14).textContent,'0.00');assert.equal(nodes.get(22).textContent,'0.01');assert.equal(nodes.get(21).textContent,'1');
set(1,1.005);assert.equal(nodes.get(1).getAttribute('aria-invalid'),'true');assert.equal(nodes.get(14).textContent,'—');set(1,100);
set(3,17);click(5);click(5);assert.equal(nodes.get(3).value,'17');
set(2,2.5);set(1,NaN);set(1,1000000);set(2,0);click(6);
let seed=12345;const rng=()=>seed=(Math.imul(seed,1664525)+1013904223)>>>0;
for(let j=0;j<120;j++){set(1,(rng()%100000001)/100);set(2,rng()%100+1);set(3,rng()%31);service(!!(rng()&1));}
click(6);app.destroy();assert.equal(app.mounted,false);
""")
    @unittest.skipUnless(NODE,'Node engine required')
    def test_untrusted_start_or_other_host_import_cannot_touch_dom(self):
        # Construct a valid Wasm module with a start routine. The compiler
        # never emits this start section. Known import capability calls are
        # unavailable during instantiation, before the actual init handler.
        from wasm_backend import section,vec,u,name,intconst
        import json
        types=vec([b'\x60\x02\x7e\x7e\x01\x7e',b'\x60\x00\x01\x7e',b'\x60\x00\x00'])
        imports=vec([name('cicada.ui')+name('set_text')+b'\x00'+u(0)])
        exports=vec([name('init')+b'\x00'+u(1),name('event')+b'\x00'+u(2)])
        def body(code):
            part=b'\x00'+code+b'\x0b';return u(len(part))+part
        functions=vec([u(1),u(0),u(2)])
        bodies=vec([body(intconst(0)),body(intconst(0)),body(intconst(1)+intconst(0)+b'\x10\x00\x1a')])
        abi=section(0,name('cicada.ui.v1')+json.dumps({'init':'init','event':'event'}).encode())
        head=b'\0asm\1\0\0\0'+section(1,types)+section(2,imports)+section(3,functions)+section(7,exports)
        self.wasm.write_bytes(head+section(8,u(3))+section(10,bodies)+abi)
        self.js("""
const root=new Elem('main'),t=new Elem('span','','1 text');t.textContent='unchanged';root.append(t);
for(let i=0;i<2;i++){
 await assert.rejects(()=>mountUI(root,module,{texts:['changed']}),/outside an active handler/);
 assert.equal(t.textContent,'unchanged');
}
""")
        # A foreign import outside the UI namespace is denied before any
        # handler/start code can run, even with plausible metadata.
        other=vec([name('cicada.browser')+name('clear')+b'\x00'+u(0)])
        self.wasm.write_bytes(b'\0asm\1\0\0\0'+section(1,types)+section(2,other)+section(3,functions)+section(7,exports)+section(10,bodies)+abi)
        self.js("""
const root=new Elem('main'),t=new Elem('span','','1 text');root.append(t);
await assert.rejects(()=>mountUI(root,module,{texts:['changed']}),/Unsupported Cicada UI import/);
assert.equal(t.textContent,'');
""")
    def test_old_demo_binary_identity(self):
        for name,flags in [('browser-animation/orbits',('--browser','--export','frame','--export','ease')),
                  ('web-photo/grade',('--web-arrays','--export','grade')),
                  ('web-photo-compact/grade',('--web-compact','--web-layout','grade=u8,u8,u32','--export','grade'))]:
            p=ROOT/'examples'/name
            self.cli('wasm',p.with_suffix('.cicada'),*flags,'-o',self.wasm)
            self.assertEqual(self.wasm.read_bytes(),p.with_suffix('.wasm').read_bytes())
