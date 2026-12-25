"""Linear-memory browser array v1: actual JS/Wasm engines and native parity."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'
NODE=shutil.which('node')
NATIVE=sys.platform=='linux' and platform.machine() in ('amd64','x86_64')

class WasmArrays(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name);self.src=self.d/'input.cicada';self.wasm=self.d/'test.wasm'
    def cli(self,*argv,rc=0):
        result=subprocess.run([sys.executable,CLI,*argv],capture_output=True,timeout=40)
        self.assertEqual(result.returncode,rc,(argv,result.stderr,result.stdout))
        return result
    def build(self,src,flags=(),rc=0):
        self.src.write_text(src)
        return self.cli('wasm',self.src,'--web-arrays',*flags,'-o',self.wasm,rc=rc)
    def node(self,body):
        pre="""
import fs from 'node:fs';import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const {openWebArrays}=await import(pathToFileURL(process.argv[3]).href);
const raw=fs.readFileSync(process.argv[2]), mod=new WebAssembly.Module(raw);
assert(WebAssembly.validate(raw));
const span=(offset,len)=>(BigInt(len)<<32n)|BigInt(offset);
"""
        result=subprocess.run([NODE,'--input-type=module','-',self.wasm,ROOT/'web/cicada-arrays.mjs'],
                              input=(pre+body).encode(),
                              capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,(result.stderr,result.stdout))
        return result.stdout
    def test_atomic_opt_in_ownership_limits(self):
        for src in (':names @1:owned(n)I=I(n)',':names @1:arr(n){using v:=I(n);^l(v);}',
                    ':names @1:bad(x:r(id))i=x[0]',':names @1:bad(v:I){f(v);^0;}',
                    ':names @1:bad(v:I){v=I(4);^l(v);}',
                    ':names @1:w(v:D){v[0]=1.0;^0;} @2:bad(a:I)=w(a)',
                    ':names @1:pair(x:I,y:I){x[0]=y[0];^0;} @2:alias(x:I)=pair(x,x)',
                    ':names @1:bad(v:I)i=x1(3)'):
            with self.subTest(src=src):
                self.wasm.write_bytes(b'previous')
                self.build(src,rc=2);self.assertEqual(self.wasm.read_bytes(),b'previous')
        self.src.write_text(':names @1:len(v:D)=l(v)')
        self.cli('wasm',self.src,'-o',self.wasm,rc=2)
        self.build(':names @1:len(v:D)=l(v)')
        b=self.wasm.read_bytes()
        self.cli('wasm',self.src,'--web-arrays','-o',self.wasm)
        self.assertEqual(b,self.wasm.read_bytes())
    @unittest.skipUnless(NODE,'Node engine needed')
    def test_real_abi_types_growth_release_and_reuse(self):
        self.build(''':names
@1:inc(v:I){for j in l(v){v[j]=v[j]+1;}^l(v);}
@2:flip(v:B){for j in l(v){v[j]=!v[j];}^l(v);}
@3:negate(v:D){for j in l(v){v[j]=-v[j];}^l(v);}
@4:first(v:B)b=v[0]
@5:check(i:i,d:d,b:b)b=b&&(i==i(d))
''')
        self.node("""
const a=await openWebArrays(mod), other=await openWebArrays(mod);
const iv=a.allocate('I',3), v=a.allocate('D',5), bits=a.allocate('B',3);
iv.write(BigInt64Array.from([9223372036854775807n,-4n,0n]));
v.write(Float64Array.from([0,-0,NaN,Infinity,Number.MIN_VALUE]));
bits.write(Uint8Array.from([0,1,0]));
assert.throws(()=>bits.write(Uint8Array.from([0,2,1])),RangeError);
assert.throws(()=>iv.write(new Int32Array(3)),TypeError);
assert.throws(()=>v.readInto(new Float64Array(2)),TypeError);
const huge=a.allocate('D',9000); // forces a new memory buffer after the earlier writes
assert.equal(a.run('inc',iv),3n);assert.equal(a.run('negate',v),5n);
assert.deepEqual([...iv.readInto(new BigInt64Array(3))],[-9223372036854775808n,-3n,1n]);
const d=v.readInto(new Float64Array(5));
assert(Object.is(d[0],-0));assert(Object.is(d[1],0));assert(Number.isNaN(d[2]));
assert.equal(d[3],-Infinity);assert.equal(d[4],-Number.MIN_VALUE);
assert.equal(a.run('first',bits),false);assert.equal(a.run('flip',bits),3n);
assert.deepEqual([...bits.readInto(new Uint8Array(3))],[1,0,1]);
for(const bad of [()=>other.run('inc',iv),()=>a.run('inc',v),()=>a.run('inc',0n),()=>a.run('inc',{}),
    ()=>a.run('check',1,1,true),()=>a.run('check',1n,1n,true),()=>a.run('check',1n,1,2),
    ()=>a.run('check',2n**70n,0,false),()=>a.run('nope'),()=>a.run('inc')]) assert.throws(bad,TypeError);
assert.equal(a.run('check',3n,3,true),true);
iv.close();iv.close();const newer=a.allocate('I',3);
assert.deepEqual([...newer.readInto(new BigInt64Array(3))],[0n,0n,0n]);
for(const stale of [()=>a.run('inc',iv),()=>iv.readInto(new BigInt64Array(3)),()=>iv.write(new BigInt64Array(3))])assert.throws(stale);
v.close();bits.close();huge.close();newer.close();
const empty=a.allocate('I',0);assert.equal(a.run('inc',empty),0n);empty.close();
for(const n of [-1,2.5,Number.MAX_SAFE_INTEGER,8*1024*1024+1])assert.throws(()=>a.allocate('D',n),RangeError);
assert.throws(()=>a.allocate('X',1),TypeError);
""")
    @unittest.skipUnless(NODE,'Node engine needed')
    def test_raw_descriptors_checked_before_user_effects_and_alias_contract(self):
        self.build(''':names
@1:rr(a:I,b:I)=l(a)+l(b)
@2:put(a:I,b:I){!42;a[0]=b[0];^0;}
@3:wrapper(a:I,b:I)=put(a,b)
@4:read(a:I,j)=a[j]
@5:observe(a:B,j)b=a[j]
''')
        self.node("""
const effects=[],e=new WebAssembly.Instance(mod,{'cicada.host':{print_i:x=>effects.push(x)}}).exports;
const mem=e['cicada.memory'],cv=new BigInt64Array(mem.buffer);cv.set([10n,20n,30n,40n]);
for(const bad of [span(1,2),span(65536,1),span(65544,0),span(0,8388609),span(0xfffffff8,0x20000000),-1n]){
 assert.throws(()=>e.wrapper(bad,span(0,1)),WebAssembly.RuntimeError);assert.equal(effects.length,0);
}
for(const [a,b] of [[span(0,3),span(0,3)],[span(0,3),span(16,3)],[span(8,1),span(0,4)]]){
 assert.equal(e.rr(a,b),(a>>32n)+(b>>32n)); // reads may alias
 assert.throws(()=>e.wrapper(a,b),WebAssembly.RuntimeError);assert.equal(effects.length,0);
}
assert.equal(e.rr(span(65536,0),span(0,0)),0n);
assert.equal(e.wrapper(span(0,2),span(16,1)),0n);assert.deepEqual(effects,[42n]);assert.equal(cv[0],30n);
for(const idx of [-1n,3n,1n<<32n,1n<<61n,(1n<<63n)-1n])assert.throws(()=>e.read(span(0,3),idx),WebAssembly.RuntimeError);
assert.equal(e.read(span(0,3),2n),30n);
cv[3]=-15n;assert.equal(e.observe(span(24,1),0n),1);
""")
    @unittest.skipUnless(NODE and NATIVE,'Node and native Linux x64 needed')
    def test_evaluation_order_and_same_native_trap(self):
        funcs=''':names
@1:mark(x){!x;^x;}
@2:store(v:I,j){v[mark(j)]=mark(123);^0;}
'''
        self.build(funcs)
        actual=self.node("""
const app=await openWebArrays(mod,{'cicada.host':{print_i:x=>console.log(String(x))}}),v=app.allocate('I',1);
assert.throws(()=>app.run('store',v,-4n),WebAssembly.RuntimeError);
assert.equal(v.readInto(new BigInt64Array(1))[0],0n);
assert.equal(app.run('store',v,0n),0n);assert.equal(v.readInto(new BigInt64Array(1))[0],123n);
""")
        self.assertEqual(actual,b'-4\n123\n0\n123\n')
        self.src.write_text(funcs+'@0()i{using v:=I(1);store(v,-4);^0;}')
        self.assertEqual(self.cli('run',self.src,'--ownership','checked','-O','3',rc=70).stdout,b'-4\n123\n')
    @unittest.skipUnless(NODE,'Node engine needed')
    def test_reentrant_host_cannot_release_or_access_live_loans(self):
        self.build(''':names @1:tick(x:I){!1;x[0]=x[0]+2;^x[0];}''')
        self.node("""
let app,buf;app=await openWebArrays(mod,{'cicada.host':{print_i:()=>{
 for(const fn of [()=>app.run('tick',buf),()=>buf.close(),()=>buf.write(new BigInt64Array(1)),()=>buf.readInto(new BigInt64Array(1)),()=>app.allocate('D',1)])assert.throws(fn,/borrowed/);
}}});buf=app.allocate('I',1);assert.equal(app.run('tick',buf),2n);assert.equal(app.run('tick',buf),4n);
""")
    @unittest.skipUnless(NODE and NATIVE,'Node and native Linux x64 needed')
    def test_grade_channels_histogram_native_js_packed_and_golden(self):
        src=(ROOT/'examples/web-photo/grade.cicada').read_text()
        self.build(src,('--export','grade'))
        self.assertEqual(self.wasm.read_bytes(),(ROOT/'examples/web-photo/grade.wasm').read_bytes())
        body="""
const app=await openWebArrays(mod), len=768, input=Float64Array.from({length:len},(_,j)=>(j*97+11)%256),
      a=app.allocate('D',len),b=app.allocate('D',len),h=app.allocate('I',32);
a.write(input);const all=[];
for(const [gain,contrast] of [[1,1],[0.375,1.4],[2,0.8],[1.5,1.2]]){
 assert.equal(app.run(NAME,a,b,h,gain,contrast),BigInt(len/3));
 const expected=Float64Array.from(input,x=>Math.floor(Math.max(0,Math.min(255,(x*gain-127.5)*contrast+127.5))+0.5)),
       hist=new BigInt64Array(32);
 for(let i=0;i<len;i+=3)hist[Math.floor((54*expected[i]+183*expected[i+1]+19*expected[i+2])/2048)]++;
 assert.deepEqual(b.readInto(new Float64Array(len)),expected);assert.deepEqual(h.readInto(new BigInt64Array(32)),hist);
 all.push(...expected,...hist);
}
const short=app.allocate('D',len-1);assert.equal(app.run(NAME,a,short,h,1,1),-1n);
console.log(all.join('\\n'));
"""
        result=self.node(body.replace('NAME',"'grade'"))
        wire=self.d/'grade.nb';self.cli('pack',self.src,'--ownership','checked','-o',wire)
        self.cli('wasm',wire,'--web-arrays','--export','@2','-o',self.wasm)
        self.assertEqual(self.node(body.replace('NAME',"'f2'")),result)
        self.src.write_text(src+'''
@0()i{
 using a:=D(768);using b:=D(768);using h:=I(32);
 for j in 768{a[j]=d((j*97+11)%256);}
 for k in 4{
  gain,ct:=1.0;
  ?k==1{gain=0.375;ct=1.4;}:?k==2{gain=2.0;ct=0.8;}:?k==3{gain=1.5;ct=1.2;}
  grade(a,b,h,gain,ct);
  for j in 768{!i(b[j]);}for j in 32{!h[j];}
 }^0;
}
''')
        self.assertEqual(self.cli('run',self.src,'--ownership','checked','-O','3').stdout,result)
    def test_scalar_binary_unchanged_with_opt_in(self):
        self.src.write_bytes((ROOT/'examples/browser-animation/orbits.cicada').read_bytes())
        self.cli('wasm',self.src,'--browser','--web-arrays','--export','frame','--export','ease','-o',self.wasm)
        self.assertEqual(self.wasm.read_bytes(),(ROOT/'examples/browser-animation/orbits.wasm').read_bytes())
