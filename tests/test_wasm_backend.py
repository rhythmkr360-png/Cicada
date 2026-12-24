"""Direct Wasm validation, scalar semantics, exact checked imports and Canvas host."""
from pathlib import Path
import base64
import re
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];CLI=ROOT/'cicada.py'
NODE=shutil.which('node')
LINUX=sys.platform=='linux' and platform.machine() in ('x86_64','amd64')

class WasmTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'case.cicada';self.wasm=self.d/'case.wasm'
    def cli(self,*args,code=0):
        p=subprocess.run([sys.executable,CLI,*args],capture_output=True,timeout=45)
        self.assertEqual(p.returncode,code,(args,p.stderr.decode(),p.stdout.decode()))
        return p.stdout,p.stderr
    def compile(self,source,*options):
        self.src.write_text(source)
        self.cli('wasm',self.src,'-o',self.wasm,*options)
        self.assertTrue(self.wasm.read_bytes().startswith(b'\0asm\1\0\0\0'))
        return self.wasm.read_bytes()
    def js(self,program,*paths):
        q=subprocess.run([NODE,'-e',program,self.wasm,*map(str,paths)],capture_output=True,timeout=25)
        self.assertEqual(q.returncode,0,(q.stdout.decode(),q.stderr.decode()))
        return q.stdout
    @unittest.skipUnless(NODE,'Node WebAssembly engine needed')
    def test_scalar_operators_exports_calls_and_short_circuit(self):
        src=''' :names
@1:add(x,y)=x+y
@2:divs(x,y)=x/y
@3:rems(x,y)=x%y
@4:asInt(x:d)i=i(x)
@5:asBool(x:d)b=b(x)
@6:lazy(x:b)b=x&&(divs(1,0)==0)
@7:other(x:b)b=x||(divs(1,0)==0)
@8:negate(x:d)d=-x
@9:root(x:d)d=s(x)
@10:flag(x:b)b=!x
@11:recurse(n){?n<=0:^0;^recurse(n-1)+n;}
@12:equal(x:d,y:d)b=x==y
@13:less(x:d,y:d)b=x<y
@14:asDouble(x:i)d=d(x)
@15:asI(x:b)i=i(x)
@16:asD(x:b)d=d(x)
'''
        raw=self.compile(src);self.assertEqual(raw,self.compile(src))
        self.js(r'''
const fs=require('fs'),a=require('assert/strict'),data=fs.readFileSync(process.argv[1]);a(WebAssembly.validate(data));
const {exports:w}=new WebAssembly.Instance(new WebAssembly.Module(data));
const lo=-(1n<<63n),hi=(1n<<63n)-1n;
a.equal(w.add(hi,1n),lo);a.equal(w.add(lo,-1n),hi);
a.equal(w.divs(-7n,3n),-2n);a.equal(w.rems(-7n,3n),-1n);a.equal(w.rems(lo,-1n),0n);
for (const thunk of [()=>w.divs(lo,-1n),()=>w.divs(1n,0n),()=>w.rems(1n,0n),
  ()=>w.asInt(NaN),()=>w.asInt(Infinity),()=>w.asInt(2**63),()=>w.asInt(-Infinity),()=>w.lazy(1),()=>w.other(0)]) {
  a.throws(thunk,WebAssembly.RuntimeError);
}
a.equal(w.asInt(-(2**63)),lo);a.equal(w.asInt(-3.9),-3n);a.equal(w.asBool(-0),0);a.equal(w.asBool(NaN),1);
a.equal(w.asBool(Infinity),1);a.equal(w.lazy(0),0);a.equal(w.other(77),1);a.equal(w.flag(-13),0);a.equal(w.flag(0),1);
a(Object.is(w.negate(0),-0));a(Object.is(w.negate(-0),0));a(Number.isNaN(w.root(-1)));a.equal(w.root(9),3);
a.equal(w.equal(NaN,NaN),0);a.equal(w.less(NaN,2),0);a.equal(w.asDouble(7n),7);a.equal(w.asI(19),1n);a.equal(w.asD(-1),1);
a.equal(w.recurse(25n),325n);
''')
    @unittest.skipUnless(NODE,'Node WebAssembly engine needed')
    def test_scopes_and_legacy_packed_source(self):
        self.compile('@1(i)i{?$0>0{$1:i=5;^$1;}:{$1:d=2.5;^i($1);}}')
        self.js(r'''
const a=require('assert/strict'),w=new WebAssembly.Instance(new WebAssembly.Module(require('fs').readFileSync(process.argv[1]))).exports;
a.equal(w.f1(1n),5n);a.equal(w.f1(0n),2n);
''')
        wire=self.d/'case.nb';self.cli('pack',self.src,'--ownership','checked','-o',wire)
        raw=self.wasm.read_bytes();self.cli('wasm',wire,'-o',self.wasm)
        self.assertEqual(self.wasm.read_bytes(),raw)
    @unittest.skipUnless(NODE and LINUX,'Node and Linux x64 native parity needed')
    def test_native_output_parity_and_literal_loop(self):
        src=''' :names
@1:audit(n){
 total,streak,longest,index,peak,diff,prev:=0;peak=-1;
 for j in n{
  value:=(j*17+j*j%97)%101;
  total+=value;top peak,index:value,j;
  ?value>=70{streak+=1;top longest:streak;}:{streak=0;}
  ?j>0{?value>=prev:diff+=value-prev;:diff+=prev-value;}
  prev=value;
 }
 !total,index,longest,diff;^0;
}
@2:half(x:d)d=x/2.0
@3:ok(x:i)b=x>0
audit(1024);!half(3.0),ok(7),ok(-1);
'''
        self.compile(src)
        native=self.cli('run',self.src,'--ownership','checked','-O','3')[0]
        wasm=self.js(r'''
const w=new WebAssembly.Instance(new WebAssembly.Module(require('fs').readFileSync(process.argv[1])),
   {'cicada.host':{print_i:x=>console.log(x.toString()),print_d:x=>console.log(x),print_b:x=>console.log(Boolean(x))}}).exports;
require('assert/strict').equal(w.main(),0n);
''')
        self.assertEqual(wasm,native)
        self.assertEqual(wasm,b'51850\n64\n8\n34513\n1.5\ntrue\nfalse\n')
    @unittest.skipUnless(NODE and LINUX,'Node and Linux x64 native parity needed')
    def test_native_wasm_edge_value_and_trap_parity(self):
        src=''' :names
@1:divs(n,m)=n/m
@2:rems(n,m)=n%m
@3:bad(){!999;^divs(1,0);}
@4:asInt(x:d)i=i(x)
@5:asBool(x:d)b=b(x)
@6:negate(x:d)d=-x
!divs(-7,3),rems(-7,3),rems(-9223372036854775808,-1);
!9223372036854775807+1;
!asInt(-3.9),asInt(-9223372036854775808.0);
!asBool(0.0/0.0),asBool(negate(0.0)),1.0/negate(0.0)<0.0;
!F&&(bad()==0),T||(bad()==0);
'''
        self.compile(src)
        capture=r'''
const w=new WebAssembly.Instance(new WebAssembly.Module(require('fs').readFileSync(process.argv[1])),
   {'cicada.host':{print_i:x=>console.log(x.toString()),print_d:x=>console.log(x),print_b:x=>console.log(Boolean(x))}}).exports;
require('assert/strict').equal(w.main(),0n);
'''
        wasm=self.js(capture)
        expect=b'-2\n-1\n0\n-9223372036854775808\n-3\n-9223372036854775808\ntrue\nfalse\ntrue\nfalse\ntrue\n'
        self.assertEqual(wasm,expect)
        for opt in ('0','2','3','s'):
            self.assertEqual(self.cli('run',self.src,'--ownership','checked','-O',opt)[0],expect)
        traps=('divs(-9223372036854775808,-1)','divs(1,0)','rems(1,0)',
               'asInt(0.0/0.0)','asInt(1.0/0.0)','asInt(9223372036854775808.0)')
        for expression in traps:
            with self.subTest(expression=expression):
                self.compile(':names @1:divs(n,m)=n/m @2:rems(n,m)=n%m @3:asInt(x:d)i=i(x) !'+expression+';')
                self.cli('run',self.src,'--ownership','checked','-O','3',code=70)
                self.js(r'''
const w=new WebAssembly.Instance(new WebAssembly.Module(require('fs').readFileSync(process.argv[1])),
   {'cicada.host':{print_i:()=>{},print_d:()=>{},print_b:()=>{}}}).exports;
require('assert/strict').throws(()=>w.main(),WebAssembly.RuntimeError);
''')
    def test_reject_unsupported_and_never_overwrite_output_on_error(self):
        for src in (':names @1:arr(n:i)I=I(n)',':names @1:arr(n:i)i{using v:=I(n);^l(v);}',
                    ':names @1:raw(x:i)i=extern("libc.so.6","abs")',
                    ':names @1:wrong(x:i)i=extern("cicada.browser","sin")',
                    ':names @1:unknown(x:d)d=extern("cicada.browser","unknown")',
                    ':names @1:bad(x:i)i=x+1.0'):
            with self.subTest(src=src):
                self.src.write_text(src);self.wasm.write_bytes(b'keep this')
                self.cli('wasm',self.src,'--browser','-o',self.wasm,code=2)
                self.assertEqual(self.wasm.read_bytes(),b'keep this')
        self.src.write_text(':names @1:sine(x:d)d=extern("cicada.browser","sin") @2:wave(x:d)d=sine(x)')
        self.cli('wasm',self.src,'-o',self.wasm,code=2)
        self.cli('wasm',self.src,'--browser','-o',self.src,code=2)
        self.cli('wasm',self.src,'--browser','--export','sine','-o',self.wasm,code=2)
        self.cli('wasm',self.src,'--browser','--export','wave','-o',self.wasm)
        self.assertEqual(self.wasm.read_bytes()[:8],b'\0asm\1\0\0\0')
        project=self.d/'test.nproj';project.write_text('{}')
        self.cli('wasm',project,'-o',self.wasm,code=2)
    @unittest.skipUnless(NODE,'Node WebAssembly engine needed')
    def test_browser_demo_host_calls_and_compiled_binary(self):
        source=ROOT/'examples/browser-animation/orbits.cicada'
        self.cli('wasm',source,'--browser','--export','frame','--export','ease','-o',self.wasm)
        bundled=source.with_suffix('.wasm')
        self.assertEqual(self.wasm.read_bytes(),bundled.read_bytes())
        self.js(r'''
const fs=require('fs'),a=require('assert/strict'),module=new WebAssembly.Module(fs.readFileSync(process.argv[1]));
const bridge=require('url').pathToFileURL(process.argv[2]).href;
(async()=>{
 const {canvasImports}=await import(bridge);
 let calls=[],ctx={clearRect:(...v)=>calls.push(['clear',...v]),fillRect:(...v)=>calls.push(['fill',...v]),
   beginPath(){},arc:(...v)=>calls.push(['arc',...v]),fill(){},moveTo:(...v)=>calls.push(['move',...v]),
   lineTo:(...v)=>calls.push(['line',...v]),stroke(){}};
 const imports=canvasImports(ctx,()=>({width:800,height:500}));
 const w=new WebAssembly.Instance(module,imports).exports;
 a.deepEqual(WebAssembly.Module.exports(module).map(v=>v.name),['frame','ease']);
 a.equal(w.ease(0),0);a.equal(w.ease(0.5),0.5);a.equal(w.ease(1),1);
 const render=(t,x,y,down)=>{calls=[];a.equal(w.frame(t,0.016,800,500,x,y,down),0n);return calls.slice();};
 const normal=render(0,400,250,0),moved=render(1.5,400,250,0),pressed=render(0,170,180,1);
 a.equal(normal.filter(v=>v[0]==='arc').length,72);a.equal(normal.filter(v=>v[0]==='line').length,72);
 a.equal(pressed.filter(v=>v[0]==='arc').length,74);
 a.notDeepEqual(normal,moved);a.notDeepEqual(normal,pressed);
 for(const v of [...normal,...moved,...pressed])a(v.slice(1).every(Number.isFinite));
 a.equal(imports['cicada.browser'].circle(0,0,-1,1,2,3,1),-1n);
 a.equal(imports['cicada.browser'].line(0,0,1,1,0,1,2,3,1),-1n);
 a.equal(imports['cicada.browser'].rect(0,0,3,4,1,2,3,1),0n);
})().catch(e=>{console.error(e);process.exitCode=1});
''',ROOT/'web/cicada-canvas.mjs')
    @unittest.skipUnless(NODE,'Node WebAssembly engine needed')
    def test_mount_lifecycle_actual_wasm_resize_pointer_and_raf(self):
        source=ROOT/'examples/browser-animation/orbits.cicada'
        self.cli('wasm',source,'--browser','--export','frame','-o',self.wasm)
        self.js(r'''
const a=require('assert/strict'),fs=require('fs'),bridge=require('url').pathToFileURL(process.argv[2]).href;
(async()=>{
 const {mountCanvas}=await import(bridge);
 let size={left:10,top:20,width:320,height:200},calls=[],events=new Map(),globalEvents=new Map(),raf=new Map(),next=0,observer=null;
 globalThis.devicePixelRatio=2;
 globalThis.requestAnimationFrame=f=>{raf.set(++next,f);return next};
 globalThis.cancelAnimationFrame=id=>raf.delete(id);
 globalThis.addEventListener=(name,f)=>globalEvents.set(name,f);
 globalThis.removeEventListener=name=>globalEvents.delete(name);
 globalThis.ResizeObserver=class{constructor(f){observer=f}observe(){}disconnect(){observer=null}};
 const ctx={setTransform:(...v)=>calls.push(['transform',...v]),clearRect:(...v)=>calls.push(['clear',...v]),fillRect(){},
  beginPath(){},arc:(...v)=>calls.push(['arc',...v]),fill(){},moveTo(){},lineTo(){},stroke(){}};
 const canvas={width:1,height:1,getContext:()=>ctx,getBoundingClientRect:()=>size,
   addEventListener:(name,f)=>events.set(name,f),removeEventListener:name=>events.delete(name),
   setPointerCapture(){},releasePointerCapture(){}};
 const engine=await mountCanvas(canvas,fs.readFileSync(process.argv[1]),{autoStart:false,onError:e=>{throw e}});
 a.equal(engine.running,false);a.equal(canvas.width,640);a.equal(canvas.height,400);
 a.deepEqual(engine.pointer,{x:160,y:100,down:false});
 a.equal(calls.filter(v=>v[0]==='arc').length,72);
 events.get('pointerdown')({clientX:80,clientY:90,pointerId:7});
 a.deepEqual(engine.pointer,{x:70,y:70,down:true});
 calls=[];engine.render(0.5,0);
 a.equal(calls.filter(v=>v[0]==='arc').length,74);
 events.get('pointerup')({clientX:80,clientY:90,pointerId:7});
 a.equal(engine.pointer.down,false);
 size={left:10,top:20,width:400,height:250};observer();
 a.equal(canvas.width,800);a.equal(canvas.height,500);a.deepEqual(engine.size,{width:400,height:250});
 engine.start();a.equal(raf.size,1);
 function tick(t){let [id,fn]=raf.entries().next().value;raf.delete(id);fn(t)}
 tick(100);tick(116);tick(1000);a(Math.abs(engine.time-0.066)<1e-10);
 engine.stop();a.equal(raf.size,0);a.equal(engine.running,false);
 engine.destroy();engine.destroy();a.equal(events.size,0);a.equal(globalEvents.size,0);a.equal(observer,null);
 a.throws(()=>engine.render(),/destroyed/);a.throws(()=>engine.start(),/destroyed/);
})().catch(e=>{console.error(e);process.exitCode=1});
''',ROOT/'web/cicada-canvas.mjs')
    def test_standalone_contains_exact_binary_and_shared_adapter(self):
        home=ROOT/'examples/browser-animation'
        text=(home/'standalone.html').read_text()
        encoded=re.search(r'const wasmBytes = Uint8Array.from\(atob\("([A-Za-z0-9+/=]+)"\)',text)
        self.assertIsNotNone(encoded)
        self.assertEqual(base64.b64decode(encoded.group(1)),(home/'orbits.wasm').read_bytes())
        self.assertIn((ROOT/'web/cicada-canvas.mjs').read_text(),text)
        self.assertNotIn('import {mountCanvas}',text)
    @unittest.skipUnless(NODE,'Node WebAssembly engine needed')
    def test_generic_exports_boolean_tests_and_bounds(self):
        self.compile(':names @<i:1,d:2>:double(v:t)t=v+v &3=double.i(4)==8',
                     '--export','double.i','--export','double.d','--export','&3')
        self.js(r'''
const a=require('assert/strict'),w=new WebAssembly.Instance(new WebAssembly.Module(require('fs').readFileSync(process.argv[1]))).exports;
a.equal(w['double.i'](4n),8n);a.equal(w['double.d'](1.25),2.5);a.equal(w.test3(),1);
''')
if __name__=='__main__':unittest.main()
