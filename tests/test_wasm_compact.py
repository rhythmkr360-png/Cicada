"""Compact v2 storage, fixed layout contracts, and real native/Wasm parity."""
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

class CompactArrays(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name);self.src=self.d/'input.cicada';self.wasm=self.d/'test.wasm'
    def cli(self,*argv,rc=0):
        result=subprocess.run([sys.executable,CLI,*argv],capture_output=True,timeout=45)
        self.assertEqual(result.returncode,rc,(argv,result.stderr,result.stdout))
        return result
    def build(self,src,*flags,rc=0):
        self.src.write_text(src)
        return self.cli('wasm',self.src,'--web-compact',*flags,'-o',self.wasm,rc=rc)
    def node(self,body):
        pre="""
import fs from 'node:fs';import a from 'node:assert/strict';import {pathToFileURL} from 'node:url';
const {openCompactArrays}=await import(pathToFileURL(process.argv[3]).href);
const {openWebArrays}=await import(pathToFileURL(process.argv[4]).href);
const raw=fs.readFileSync(process.argv[2]),m=new WebAssembly.Module(raw);
a(WebAssembly.validate(raw));
const span=(tag,offset,len)=>(BigInt(tag)<<62n)|(BigInt(len)<<32n)|BigInt(offset);
"""
        result=subprocess.run([NODE,'--input-type=module','-',self.wasm,ROOT/'web/cicada-compact.mjs',ROOT/'web/cicada-arrays.mjs'],
                              input=(pre+body).encode(),capture_output=True,timeout=45)
        self.assertEqual(result.returncode,0,(result.stderr,result.stdout))
        return result.stdout

    @unittest.skipUnless(NODE,'Node required')
    def test_logical_snapshot_prefix_checks_and_copies(self):
        self.build(':names @1:length(a:I)i=l(a)')
        self.node("""
const x=await openCompactArrays(m),v=x.allocate('I',4,'u32');v.write(new Uint32Array([1,2,3,4]));
const a1=v.readPrefix(2);a.deepEqual([...a1],[1,2]);a1[0]=9;a.deepEqual([...v.readPrefix(4)],[1,2,3,4]);
a.equal(v.readPrefix(0).length,0);
for(const n of [-1,5,1.5,NaN,Infinity,2n])a.throws(()=>v.readPrefix(n));
const big=x.allocate('I',200000,'u32');a.deepEqual([...v.readPrefix(2)],[1,2]);big.close();
v.close();a.throws(()=>v.readPrefix(0));
""")

    @unittest.skipUnless(NODE,'Node required')
    def test_raw_mixed_width_spans_alignment_ranges_and_effect_order(self):
        self.build(''':names
@1:rr(v:I,w:I)=v[0]+w[0]
@2:write(v:I,w:I){!8;v[0]=w[0];^0;}
@3:store(a:I,j,x){a[j]=x;^a[j];}
@4:observe(a:B)b=a[0]
@5:f64(v:D)d=v[0]
@6:length(v:I)=l(v)
''')
        self.node("""
const effects=[],e=new WebAssembly.Instance(m,{'cicada.host':{print_i:x=>effects.push(x)}}).exports,
  buffer=e['cicada.memory'].buffer,v=new DataView(buffer);
v.setUint8(3,10);v.setUint32(4,300,true);v.setBigInt64(8,-3n,true);
a.equal(e.rr(span(0,3,1),span(2,4,1)),310n);
a.equal(e.rr(span(2,4,1),span(3,8,1)),297n);
for(const [x,y] of [[span(0,4,1),span(2,4,1)],[span(0,3,3),span(2,4,1)],[span(2,4,2),span(3,8,1)],[span(3,0,1),span(0,7,1)]]){
 a.throws(()=>e.write(x,y),WebAssembly.RuntimeError);a.equal(effects.length,0);
}
a.equal(e.rr(span(2,4,1),span(0,4,1)),344n);
for(const invalid of [span(1,0,0),span(2,1,2),span(3,4,1),span(0,65536,1),span(0,65537,0),
                       span(0,0,67108865),span(2,0,16777217),span(3,0,8388609),span(3,0xfffffff8,0x3fffffff),-1n]){
 a.throws(()=>e.length(invalid),WebAssembly.RuntimeError);
 a.throws(()=>e.write(invalid,span(0,3,1)),WebAssembly.RuntimeError);a.equal(effects.length,0);
}
a.equal(e.length(span(0,65536,0)),0n);
a.throws(()=>e.observe(span(3,8,1)),WebAssembly.RuntimeError);
a.throws(()=>e.f64(span(0,3,1)),WebAssembly.RuntimeError);
v.setUint8(1,240);a.equal(e.observe(span(0,1,1)),1);
a.equal(e.write(span(2,4,1),span(0,3,1)),0n);a.deepEqual(effects,[8n]);a.equal(v.getUint32(4,true),10);
for(const tag of [0,2,3])for(const j of [-1n,1n,1n<<32n,1n<<61n,(1n<<63n)-1n]){
 a.throws(()=>e.store(span(tag,16,1),j,1n),WebAssembly.RuntimeError);
}
for(const [tag,upper] of [[0,255n],[2,4294967295n]]){
 const handle=span(tag,16,1);a.equal(e.store(handle,0n,upper),upper);
 for(const x of [-1n,upper+1n,9223372036854775807n])a.throws(()=>e.store(handle,0n,x),WebAssembly.RuntimeError);
 a.equal(tag===0?BigInt(v.getUint8(16)):BigInt(v.getUint32(16,true)),upper);
}
a.equal(e.store(span(3,16,1),0n,-9223372036854775808n),-9223372036854775808n);
""")

    @unittest.skipUnless(NODE,'Node required')
    def test_bridge_storage_copy_growth_reuse_and_type_contract(self):
        self.build(''':names
@1:inc(v:I){for j in l(v){v[j]=v[j]+1;}^l(v);}
@2:flip(v:B){for j in l(v){v[j]=!v[j];}^l(v);}
@3:neg(v:D){for j in l(v){v[j]=-v[j];}^l(v);}
@4:copy(src:I,dst:I){?l(src)!=l(dst):^-1;for j in l(src){dst[j]=src[j];}^l(src);}
''')
        self.node("""
const app=await openCompactArrays(m),other=await openCompactArrays(m);
await a.rejects(()=>openWebArrays(m),/v1 ABI/);
const bytes=app.allocate('I',5,'u8'),ints=app.allocate('I',5,'u32'),wide=app.allocate('I',5),
 bools=app.allocate('B',5),ds=app.allocate('D',2);
a.equal(bytes.byteLength,5);a.equal(ints.byteLength,20);a.equal(wide.byteLength,40);a.equal(bools.byteLength,5);
bytes.write(Uint8Array.of(2,3,4,5,6));bools.write(Uint8Array.of(1,0,1,0,0));ds.write(Float64Array.of(0,-0));
const force=app.allocate('I',70000,'u8');a(app.reservedBytes>65536);
a.equal(app.run('copy',bytes,ints),5n);a.equal(app.run('copy',ints,wide),5n);
a.deepEqual(wide.readInto(new BigInt64Array(5)),BigInt64Array.of(2n,3n,4n,5n,6n));
a.equal(app.run('inc',bytes),5n);a.deepEqual(bytes.readInto(new Uint8Array(5)),Uint8Array.of(3,4,5,6,7));
a.equal(app.run('flip',bools),5n);a.deepEqual(bools.readInto(new Uint8Array(5)),Uint8Array.of(0,1,0,1,1));
a.equal(app.run('neg',ds),2n);a(Object.is(ds.readInto(new Float64Array(2))[0],-0));
for(const invalid of [()=>other.run('inc',bytes),()=>app.run('inc',bools),()=>app.run('copy',bytes,bytes),
   ()=>bytes.write(new Uint32Array(5)),()=>ints.write(new BigInt64Array(5)),()=>bools.write(Uint8Array.of(0,1,2,0,0)),
   ()=>app.allocate('B',5,'u8'),()=>app.allocate('I',-1,'u8'),()=>app.allocate('I',67108865,'u8'),
   ()=>app.allocate('I',16777217,'u32'),()=>app.allocate('I',8388609,'i64')])a.throws(invalid);
bytes.write(Uint8Array.of(254,255,12,13,14));
a.throws(()=>app.run('inc',bytes),WebAssembly.RuntimeError);
a.deepEqual(bytes.readInto(new Uint8Array(5)),Uint8Array.of(255,255,12,13,14));
bytes.close();a.throws(()=>app.run('inc',bytes));const reused=app.allocate('B',7);
a.deepEqual(reused.readInto(new Uint8Array(7)),new Uint8Array(7));
for(const b of [ints,wide,bools,ds,force,reused])b.close();
const last=app.allocate('I',70000,'u8');a.deepEqual(last.readInto(new Uint8Array(70000)),new Uint8Array(70000));
""")

    @unittest.skipUnless(NODE,'Node required')
    def test_fixed_layout_call_graph_and_raw_entry_guard(self):
        code=''':names
@1:inner(v:I,j,x)i{?j<0:^inner(v,0,x);v[j]=x+v[j];^v[j];}
@2:small(v:I,j,x)=inner(v,j,x)
@3:large(v:I,j,x)=inner(v,j,x)
'''
        self.build(code,'--export','small','--web-layout','small=u8','--export','large','--web-layout','large=u32')
        self.node("""
const app=await openCompactArrays(m),x=app.allocate('I',1,'u8'),y=app.allocate('I',1,'u32');
a.throws(()=>app.run('small',y,0n,1n),/storage contract/);
a.throws(()=>app.run('large',x,0n,1n),/storage contract/);
a.equal(app.run('small',x,-1n,200n),200n);a.equal(app.run('large',y,-1n,123456n),123456n);
a.throws(()=>app.run('small',x,0n,56n),WebAssembly.RuntimeError);
const e=new WebAssembly.Instance(m).exports;
a.throws(()=>e.small(span(2,0,1),0n,7n),WebAssembly.RuntimeError);
a.throws(()=>e.large(span(0,0,1),0n,7n),WebAssembly.RuntimeError);
a.equal(e.small(span(0,0,1),-1n,99n),99n);
""")
        # Singleton proof propagates to a non-exported recursive callee.
        self.build(code,'--export','small','--web-layout','small=u8')
        self.node("""
const app=await openCompactArrays(m),x=app.allocate('I',1,'u8');
a.equal(app.run('small',x,-1n,200n),200n);
a.throws(()=>app.run('small',x,0n,56n),WebAssembly.RuntimeError);
a.throws(()=>app.run('small',x,1n,1n),WebAssembly.RuntimeError);
a.equal(x.readInto(new Uint8Array(1))[0],200);
""")
        self.wasm.write_bytes(b'keep')
        self.build(code,'--export','inner','--web-layout','inner=u8','--export','large','--web-layout','large=u32',rc=2)
        self.assertEqual(self.wasm.read_bytes(),b'keep')
        for rule in ['missing=u8','small=f64','small=u8,u32','small=','small:u8']:
            self.build(code,'--export','small','--web-layout',rule,rc=2)
            self.assertEqual(self.wasm.read_bytes(),b'keep')

    @unittest.skipUnless(NODE and NATIVE,'Node and native x64 required')
    def test_nested_index_effect_order_fixed_dynamic_and_native(self):
        code=''':names
@1:trace(x){!x;^x;}
@2:update(v:I,w:I,j){v[trace(j)]=trace(v[w[0]])+trace(w[1]);^v[j];}
'''
        expectations=b'1\n9\n2\n-1\n9\n2\n'
        program="""
const app=await openCompactArrays(m,{'cicada.host':{print_i:x=>console.log(String(x))}});
const v=app.allocate('I',3,'u8'),w=app.allocate('I',2,'u32');
v.write(Uint8Array.of(9,8,7));w.write(Uint32Array.of(0,2));
a.equal(app.run('update',v,w,1n),11n);a.equal(v.readInto(new Uint8Array(3))[1],11);
a.throws(()=>app.run('update',v,w,-1n),WebAssembly.RuntimeError);
"""
        for rules in [(),('--web-layout','update=u8,u32')]:
            self.build(code,'--export','update',*rules)
            self.assertEqual(self.node(program),expectations)
        self.src.write_text(code+'''
@0()i{using v:=I(3);using w:=I(2);v[0]=9;v[1]=8;v[2]=7;w[0]=0;w[1]=2;update(v,w,1);update(v,w,-1);^0;}
''')
        self.assertEqual(self.cli('run',self.src,'--ownership','checked','-O','3',rc=70).stdout,expectations)

    @unittest.skipUnless(NODE and NATIVE,'Node and native x64 required')
    def test_photo_compact_packed_native_and_exact_byte_reference(self):
        code=(ROOT/'examples/web-photo-compact/grade.cicada').read_text()
        self.build(code,'--export','grade','--web-layout','grade=u8,u8,u32')
        self.assertEqual(self.wasm.read_bytes(),(ROOT/'examples/web-photo-compact/grade.wasm').read_bytes())
        body="""
const app=await openCompactArrays(m),len=768,src=Uint8Array.from({length:len},(_,j)=>(j*97+11)%256),
      x=app.allocate('I',len,'u8'),y=app.allocate('I',len,'u8'),h=app.allocate('I',32,'u32');
x.write(src);const all=[];
for(const [gain,ct] of [[1,1],[.375,1.4],[2,.8],[1.5,1.2]]){
 a.equal(app.run(NAME,x,y,h,gain,ct),256n);
 const expected=Uint8Array.from(src,v=>Math.floor(Math.max(0,Math.min(255,(v*gain-127.5)*ct+127.5))+.5)),bins=new Uint32Array(32);
 for(let k=0;k<len;k+=3)bins[Math.floor((54*expected[k]+183*expected[k+1]+19*expected[k+2])/2048)]++;
 a.deepEqual(y.readInto(new Uint8Array(len)),expected);a.deepEqual(h.readInto(new Uint32Array(32)),bins);
 all.push(...expected,...bins);
}
console.log(all.join('\\n'));
"""
        exact=self.node(body.replace('NAME',"'grade'"))
        self.build(code,'--export','grade');self.assertEqual(self.node(body.replace('NAME',"'grade'")),exact)
        nb=self.d/'image.nb';self.cli('pack',self.src,'--ownership','checked','-o',nb)
        self.cli('wasm',nb,'--web-compact','--export','@2','--web-layout','f2=u8,u8,u32','-o',self.wasm)
        self.assertEqual(self.node(body.replace('NAME',"'f2'")),exact)
        self.src.write_text(code+'''
@0()i{
 using a:=I(768);using b:=I(768);using h:=I(32);
 for j in 768{a[j]=(j*97+11)%256;}
 for k in 4{
  gain,ct:=1.0;
  ?k==1{gain=0.375;ct=1.4;}:?k==2{gain=2.0;ct=0.8;}:?k==3{gain=1.5;ct=1.2;}
  grade(a,b,h,gain,ct);
  for j in 768{!b[j];}for j in 32{!h[j];}
 }^0;
}
''')
        self.assertEqual(self.cli('run',self.src,'--ownership','checked','-O','3').stdout,exact)

    @unittest.skipUnless(NODE,'Node required')
    def test_exact_unsigned_conversion_fixed_and_dynamic_reentrant_guards(self):
        code=''' :names
@1:toDouble(v:I,j)d=d(v[j])
@2:step(v:I){!1;v[0]=v[0]+1;^v[0];}
'''
        for storage,arr,maxval in [('u8','Uint8Array',255),('u32','Uint32Array',4294967295),('i64','BigInt64Array',9223372036854775807)]:
            for fixed in (False,True):
                flags=('--web-layout','toDouble='+storage,'--web-layout','step='+storage) if fixed else ()
                self.build(code,*flags)
                top=str(maxval)+('n' if storage=='i64' else '')
                self.node("""
let app,v;app=await openCompactArrays(m,{'cicada.host':{print_i:()=>{
 for(const bad of [()=>app.run('step',v),()=>v.close(),()=>v.write(DATA),()=>app.allocate('B',0),()=>v.readInto(DATA)])
   a.throws(bad,/borrowed/);
}}});
v=app.allocate('I',1,STORAGE);v.write(DATA);
a.equal(app.run('toDouble',v,0n),Number(TOP));
a.throws(()=>app.run('toDouble',v,-1n),WebAssembly.RuntimeError);
if(STORAGE==='i64')a.equal(app.run('step',v),-9223372036854775808n);
else a.throws(()=>app.run('step',v),WebAssembly.RuntimeError);
""".replace('STORAGE',repr(storage)).replace('TOP',top).replace('DATA',arr+'.of('+top+')'))
    def test_legacy_outputs_byte_identical_and_opt_in_rejections(self):
        for file,flags in [('browser-animation/orbits',('--browser','--export','frame','--export','ease')),
                           ('web-photo/grade',('--web-arrays','--export','grade'))]:
            path=ROOT/'examples'/file
            self.cli('wasm',path.with_suffix('.cicada'),*flags,'-o',self.wasm)
            self.assertEqual(self.wasm.read_bytes(),path.with_suffix('.wasm').read_bytes())
        self.src.write_text(':names @1:scalar(a)=a')
        self.cli('wasm',self.src,'--web-compact','-o',self.wasm)
        old=self.wasm.read_bytes();self.cli('wasm',self.src,'-o',self.wasm);self.assertEqual(old,self.wasm.read_bytes())
        self.cli('wasm',self.src,'--web-layout','scalar=u8','-o',self.wasm,rc=2)
        self.cli('wasm',self.src,'--web-compact','--web-layout','scalar=u8','-o',self.wasm,rc=2)
