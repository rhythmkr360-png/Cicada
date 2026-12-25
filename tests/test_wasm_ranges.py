"""Opt-in wide guards, exact scalar proofs, and checked fallback semantics."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];CLI=ROOT/'cicada.py'
NODE=shutil.which('node')
NATIVE=sys.platform=='linux' and platform.machine() in ('x86_64','amd64')

class WebRangeTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.d=Path(temp.name);self.src=self.d/'case.cicada';self.normal=self.d/'normal.wasm';self.fast=self.d/'fast.wasm'
    def cli(self,*args,rc=0):
        p=subprocess.run([sys.executable,CLI,*args],capture_output=True,timeout=45)
        self.assertEqual(p.returncode,rc,(args,p.stdout,p.stderr));return p.stdout
    def pair(self,source,*options):
        self.src.write_text(source)
        for dest,flags in [(self.normal,()),(self.fast,('--web-opt-ranges',))]:
            self.cli('wasm',self.src,'--web-compact',*options,*flags,'-o',dest)
    def js(self,body):
        pre="""
import fs from 'node:fs';import assert from 'node:assert/strict';import {pathToFileURL} from 'node:url';
const {openCompactArrays}=await import(pathToFileURL(process.argv[4]).href);
const modules=[2,3].map(i=>new WebAssembly.Module(fs.readFileSync(process.argv[i])));
const counts=JSON.parse(new TextDecoder().decode(WebAssembly.Module.customSections(modules[1],'cicada.web-ranges.v1')[0]));
assert.equal(WebAssembly.Module.customSections(modules[0],'cicada.web-ranges.v1').length,0);
const span=(tag,off,len)=>(BigInt(tag)<<62n)|(BigInt(len)<<32n)|BigInt(off);
"""
        p=subprocess.run([NODE,'--input-type=module','-',self.normal,self.fast,ROOT/'web/cicada-compact.mjs'],input=(pre+body).encode(),
                         capture_output=True,timeout=45)
        self.assertEqual(p.returncode,0,(p.stdout,p.stderr));return p.stdout
    @unittest.skipUnless(NODE,'Node engine required')
    def test_guarded_affine_endpoints_and_exact_fallback_order(self):
        self.pair(''':names
@1:limit(n){!n;^n;}
@2:mark(x){!x;^x;}
@3:copy(src:I,out:I,n){
 for j in limit(n){k:=j*2;out[j]=src[k]+src[k+1];mark(j);}
 ^n;
}
''','--export','copy','--web-layout','copy=u8,u32')
        self.js("""
assert(counts.loops===1 && counts.bounds===3);
const scenarios=[[6,3,3n],[6,2,3n],[5,3,3n],[0,0,0n],[0,0,-3n],[2,1,(1n<<63n)-1n],[4,1,1n<<40n]];
const result=[];
for(const m of modules){
 const outcomes=[];
 for(const [len,n,count] of scenarios){
  const printed=[],app=await openCompactArrays(m,{'cicada.host':{print_i:v=>printed.push(v.toString())}}),
   a=app.allocate('I',len,'u8'),b=app.allocate('I',n,'u32');
  a.write(Uint8Array.from({length:len},(_,i)=>i+3));
  let val;try{val=String(app.run('copy',a,b,count));}catch(e){assert(e instanceof WebAssembly.RuntimeError);val='trap';}
  outcomes.push([val,printed,[...b.readInto(new Uint32Array(n))]]);
 }
 result.push(outcomes);
}
assert.deepEqual(result[0],result[1]);
assert.deepEqual(result[1][0],['3',['3','0','1','2'],[7,11,15]]);
assert.deepEqual(result[1][1],['trap',['3','0','1'],[7,11]]);
assert.deepEqual(result[1][2],['trap',['3','0','1'],[7,11,0]]);
assert.deepEqual(result[1][3],['0',['0'],[]]);
assert.deepEqual(result[1][4],['-3',['-3'],[]]);
""")
    @unittest.skipUnless(NODE,'Node engine required')
    def test_reverse_negative_slope_and_wrapping_affine(self):
        self.pair(''':names
@1:back(v:I,out:I,n){for j in n{out[j]=v[7-j*2];}^n;}
@2:wrap(v:I,out:I,n){for j in n{k:=j+9223372036854775807;k2:=k+1-9223372036854775807-1;out[j]=v[k2];}^n;}
@3:point(v:I,out:I,n){for j in n{out[j]=v[(j*2147483647)*2147483647];}^n;}
''','--web-layout','back=u8,u8','--web-layout','wrap=u8,u8','--web-layout','point=u8,u8')
        self.js("""
assert(counts.loops>=1);
const all=[];
for(const m of modules){
 const app=await openCompactArrays(m),a=app.allocate('I',8,'u8'),b=app.allocate('I',5,'u8');
 a.write(Uint8Array.of(10,20,30,40,50,60,70,80));
 assert.equal(app.run('back',a,b,4n),4n);assert.deepEqual([...b.readInto(new Uint8Array(5))],[80,60,40,20,0]);
 assert.throws(()=>app.run('back',a,b,5n),WebAssembly.RuntimeError);
 assert.equal(app.run('wrap',a,b,5n),5n);
 let values=[...b.readInto(new Uint8Array(5))];assert.deepEqual(values,[10,20,30,40,50]);
 assert.throws(()=>app.run('point',a,b,2n),WebAssembly.RuntimeError);
 all.push(values);
}
assert.deepEqual(all[0],all[1]);
""")
    @unittest.skipUnless(NODE,'Node engine required')
    def test_noncanonical_mutated_index_and_nested_side_effects(self):
        self.pair(''':names
@1:trace(x){!x;^x;}
@2:unsafe(src:I,out:I,n){for j in n{k:=j;k=trace(k+1);out[j]=src[k];}^n;}
@3:manual(a:I,n){ctr:=0;lim:=n;~ctr<lim{j:=ctr;ctr=ctr+1;{j=j+2;a[j]=4;}}^n;}
@4:nested(a:I,n){for j in n{for k in n{a[j+k]=7;}}^n;}
''','--web-layout','unsafe=u8,u8','--web-layout','manual=u8','--web-layout','nested=u8')
        self.js("""
const rr=[];
for(const m of modules){
 const prints=[],app=await openCompactArrays(m,{'cicada.host':{print_i:x=>prints.push(String(x))}}),
  a=app.allocate('I',2,'u8'),b=app.allocate('I',2,'u8');
 a.write(Uint8Array.of(1,2));assert.throws(()=>app.run('unsafe',a,b,2n),WebAssembly.RuntimeError);
 assert.deepEqual(prints,['1','2']);assert.deepEqual([...b.readInto(new Uint8Array(2))],[2,0]);
 assert.throws(()=>app.run('manual',a,2n),WebAssembly.RuntimeError);
 assert.throws(()=>app.run('nested',a,2n),WebAssembly.RuntimeError);
 rr.push([...a.readInto(new Uint8Array(2))]);
}
assert.deepEqual(rr[0],rr[1]);
""")
        # The packed AST can manually reuse a numeric slot in disjoint
        # lexical branches, unlike unique named lowering. Never treat those
        # two aliases as one affine index.
        self.src.write_text('@1(IIii)i{{ $4:i=0;$5:i=$2;~$4<$5{$6:i=$4;$4=$4+1;{?$3>0{$7:i=$6;$1[$6]=$0[$7];}:{$7:i=$6+1;$1[$6]=$0[$7];}}}}^$2;}')
        nb=self.d/'siblings.nb';self.cli('pack',self.src,'--ownership','checked','-o',nb)
        for dest,flags in [(self.normal,()),(self.fast,('--web-opt-ranges',))]:
            self.cli('wasm',nb,'--web-compact','--export','@1','--web-layout','f1=u8,u8',*flags,'-o',dest)
        self.js("""
const all=[];
for(const m of modules){
 const app=await openCompactArrays(m),a=app.allocate('I',3,'u8'),b=app.allocate('I',3,'u8');
 a.write(Uint8Array.of(11,22,33));assert.equal(app.run('f1',a,b,3n,1n),3n);
 assert.deepEqual([...b.readInto(new Uint8Array(3))],[11,22,33]);
 assert.throws(()=>app.run('f1',a,b,3n,0n),WebAssembly.RuntimeError);
 all.push([...b.readInto(new Uint8Array(3))]);
}
assert.deepEqual(all[0],all[1]);assert.deepEqual(all[1],[22,33,33]);
""")
    @unittest.skipUnless(NODE,'Node engine required')
    def test_float_select_signed_zero_nan_cast_traps_and_range_fail_closed(self):
        self.pair(''':names
@1:clip(x:d)d{v:=clamp of x,0.0,255.0;^v;}
@2:cvt(x:d)i{v:=clamp of x,0.0,255.0;^i(v+0.5);}
@3:unknown(x:d,y:d)i{v:=x;?v<y:v=y;?v>255.0:v=255.0;^i(v);}
@4:choose(x:d,y:d,flag:b)d{?flag:x=y;^x;}
@5:store(a:I,j,x:d){a[j]=cvt(x);^a[j];}
@6:wrapping(a:I,x){a[0]=x+9223372036854775807;^0;}
@7:wide(a:I,x){a[0]=x;^0;}
''','--web-layout','store=u8','--web-layout','wrapping=u8','--web-layout','wide=u8')
        self.js("""
assert(counts.casts32>=1 && counts.selects>=5 && counts.narrow>=1);
const results=[];
for(const m of modules){
 const app=await openCompactArrays(m),a=app.allocate('I',1,'u8'),out=[];
 for(const x of [NaN,Infinity,-Infinity,0,-0,.5,254.499,255,256,2**63,-(2**63),Number.MIN_VALUE]){
  const r=app.run('clip',x);out.push(Number.isNaN(r)?'nan':Object.is(r,-0)?'-0':String(r));
  if(Number.isNaN(x)){assert.throws(()=>app.run('cvt',x),WebAssembly.RuntimeError);assert.throws(()=>app.run('store',a,0n,x),WebAssembly.RuntimeError);}
  else {const val=BigInt(Math.floor(Math.max(0,Math.min(255,x))+.5));assert.equal(app.run('cvt',x),val);assert.equal(app.run('store',a,0n,x),val);}
 }
 assert(Object.is(app.run('choose',-0,0,false),-0));
 assert(Object.is(app.run('choose',0,-0,true),-0));
 assert(Number.isNaN(app.run('choose',5,NaN,true)));
 assert.equal(app.run('unknown',-2147483649,NaN),-2147483649n);
 assert.throws(()=>app.run('unknown',NaN,3),WebAssembly.RuntimeError);
 assert.throws(()=>app.run('wrapping',a,1n),WebAssembly.RuntimeError);
 assert.throws(()=>app.run('wide',a,256n),WebAssembly.RuntimeError);
 assert.throws(()=>app.run('wide',a,-1n),WebAssembly.RuntimeError);
 results.push(out);
}
assert.deepEqual(results[0],results[1]);
""")
    @unittest.skipUnless(NODE and NATIVE,'Node and native x64 required')
    def test_photo_native_packed_and_exact_all_channels(self):
        source=(ROOT/'examples/web-photo-compact/grade.cicada').read_text()
        self.pair(source,'--export','grade','--web-layout','grade=u8,u8,u32')
        self.assertEqual(self.normal.read_bytes(),(ROOT/'examples/web-photo-compact/grade.wasm').read_bytes())
        body="""
assert(counts.loops>=2 && counts.bounds>=8 && counts.narrow>=3 && counts.shifts>=1);
const all=[];
for(const m of modules){
 const app=await openCompactArrays(m),n=768,src=Uint8Array.from({length:n},(_,j)=>(j*97+11)%256),
    a=app.allocate('I',n,'u8'),b=app.allocate('I',n,'u8'),h=app.allocate('I',32,'u32');
 a.write(src);const results=[];
 for(const [gain,ct] of [[1,1],[.375,1.4],[2,.8],[1.5,1.2],[-1,2],[1,0]]){
  assert.equal(app.run(NAME,a,b,h,gain,ct),256n);
  const expected=Uint8Array.from(src,x=>Math.floor(Math.max(0,Math.min(255,(x*gain-127.5)*ct+127.5))+.5)),bins=new Uint32Array(32);
  for(let j=0;j<n;j+=3)bins[Math.floor((54*expected[j]+183*expected[j+1]+19*expected[j+2])/2048)]++;
  assert.deepEqual(b.readInto(new Uint8Array(n)),expected);assert.deepEqual(h.readInto(new Uint32Array(32)),bins);
  results.push(...expected,...bins);
 }
 assert.throws(()=>app.run(NAME,a,b,h,NaN,1),WebAssembly.RuntimeError);
 all.push(results);
}
assert.deepEqual(all[0],all[1]);console.log(all[0].join('\\n'));
"""
        exact=self.js(body.replace('NAME',"'grade'"))
        nb=self.d/'photo.nb';self.cli('pack',self.src,'--ownership','checked','-o',nb)
        for dest,flags in [(self.normal,()),(self.fast,('--web-opt-ranges',))]:
            self.cli('wasm',nb,'--web-compact','--export','@2','--web-layout','f2=u8,u8,u32',*flags,'-o',dest)
        self.assertEqual(exact,self.js(body.replace('NAME',"'f2'")))
        self.src.write_text(source+'''
@0()i{
 using a:=I(768);using b:=I(768);using h:=I(32);
 for j in 768{a[j]=(j*97+11)%256;}
 for k in 6{
  gain,ct:=1.0;
  ?k==1{gain=0.375;ct=1.4;}:?k==2{gain=2.0;ct=0.8;}:?k==3{gain=1.5;ct=1.2;}:?k==4{gain=-1.0;ct=2.0;}:?k==5{ct=0.0;}
  grade(a,b,h,gain,ct);for j in 768{!b[j];}for j in 32{!h[j];}
 }^0;
}
''')
        self.assertEqual(exact,self.cli('run',self.src,'--ownership','checked','-O','3'))
    @unittest.skipUnless(NODE and NATIVE,'Node and native x64 needed')
    def test_independent_sensor_and_neighbor_native_parity(self):
        code=(ROOT/'benchmarks/web-ranges/signal.cicada').read_text()
        self.pair(code,'--export','condition','--export','average','--web-layout','condition=f64,u32','--web-layout','average=u8,u8')
        exact=self.js("""
assert(counts.loops===2 && counts.bounds>=5);
const all=[];
for(const m of modules){
 const n=300,app=await openCompactArrays(m),samples=Float64Array.from({length:n},(_,j)=>(j*7919%70000)-30000+.25),
   input=app.allocate('D',n),out=app.allocate('I',n,'u32'),raw=app.allocate('I',n+1,'u8'),avg=app.allocate('I',n,'u8');
 input.write(samples);const bytes=Uint8Array.from({length:n+1},(_,j)=>(j*97+11)%256);raw.write(bytes);
 const result=[];
 for(const [g,c] of [[1,0],[1.5,1000],[-.5,6000]]){
  const expected=Uint32Array.from(samples,x=>Math.floor(Math.max(0,Math.min(65535,x*g+c))+.5)),
      sum=expected.reduce((a,b)=>a+b,0);
  assert.equal(app.run('condition',input,out,g,c),BigInt(sum));assert.deepEqual(out.readInto(new Uint32Array(n)),expected);
  result.push(sum,...expected);
 }
 const average=Uint8Array.from({length:n},(_,j)=>Math.floor((bytes[j]+bytes[j+1])/2));
 assert.equal(app.run('average',raw,avg,BigInt(n)),BigInt(n));
 assert.deepEqual(avg.readInto(new Uint8Array(n)),average);result.push(...average);
 assert.throws(()=>app.run('average',raw,avg,BigInt(n+1)),WebAssembly.RuntimeError);
 all.push(result);
}
assert.deepEqual(all[0],all[1]);console.log(all[0].join('\\n'));
""")
        self.src.write_text(code+'''
@0()i{
 using src:=D(300);using out:=I(300);using raw:=I(301);using avg:=I(300);
 for j in 300{src[j]=d(j*7919%70000-30000)+0.25;}
 for j in 301{raw[j]=(j*97+11)%256;}
 for k in 3{g:=1.0;c:=0.0;?k==1{g=1.5;c=1000.0;}:?k==2{g=-0.5;c=6000.0;}
  !condition(src,out,g,c);for j in 300{!out[j];}
 }
 average(raw,avg,300);for j in 300{!avg[j];}^0;
}
''')
        self.assertEqual(exact,self.cli('run',self.src,'--ownership','checked','-O','3'))
    @unittest.skipUnless(NODE,'Node engine required')
    def test_randomized_differential_affine_failures_and_float_edges(self):
        self.pair(''':names
@1:choose(x:d,y:d)d{v:=x;?v<y:v=y;?v>1000.0:v=1000.0;^v;}
@2:clip(x:d)i{v:=clamp of x,-1000.0,1000.0;^i(v);}
@3:walk(v:I,w:I,n){for j in n{k:=2*j+1;w[j]=v[k];!j;}^n;}
@4:reverse(v:I,w:I,n){for j in n{k:=15-2*j;w[j]=v[k];!j;}^n;}
@5:narrow(v:I,w:I,n){for j in n{w[j]=v[j]+1;!j;}^n;}
''','--web-layout','walk=u8,u8','--web-layout','reverse=u8,u8','--web-layout','narrow=u8,u8')
        self.js("""
let seed=0x94ab3f17;
const rng=()=>seed=(Math.imul(seed,1664525)+1013904223)>>>0,all=[];
const cases=Array.from({length:192},()=>[rng()%18,rng()%18,rng()%22-2, rng()%3, rng()%256]);
const extremes=[NaN,Infinity,-Infinity,0,-0,2**31,-(2**31)-1,Number.MIN_VALUE,Number.MAX_VALUE,1000,-1000];
for(const m of modules){
 const traces=[],app=await openCompactArrays(m,{'cicada.host':{print_i:x=>traces.push(String(x))}}),out=[];
 for(const [n,len,k,kind,offset] of cases){
  const a=app.allocate('I',n,'u8'),b=app.allocate('I',len,'u8');
  a.write(Uint8Array.from({length:n},(_,j)=>(offset+19*j)%256));traces.length=0;
  let status;try{status=String(app.run(['walk','reverse','narrow'][kind],a,b,BigInt(k)));}catch(e){assert(e instanceof WebAssembly.RuntimeError);status='trap';}
  out.push([status,[...traces],[...b.readInto(new Uint8Array(len))]]);a.close();b.close();
 }
 for(const a of extremes)for(const b of extremes){
  const r=app.run('choose',a,b);out.push(Number.isNaN(r)?'NaN':Object.is(r,-0)?'-0':String(r));
  try{out.push(String(app.run('clip',a)));}catch(e){assert(e instanceof WebAssembly.RuntimeError);out.push('trap');}
 }
 all.push(out);
}
assert.deepEqual(all[0],all[1]);
""")

    def test_opt_in_and_old_demo_identity(self):
        self.src.write_text(':names @1:square(x)=x*x')
        self.fast.write_bytes(b'keep')
        self.cli('wasm',self.src,'--web-opt-ranges','-o',self.fast,rc=2)
        self.assertEqual(self.fast.read_bytes(),b'keep')
        for path,flags in [('browser-animation/orbits',('--browser','--export','frame','--export','ease')),
                           ('web-photo/grade',('--web-arrays','--export','grade')),
                           ('web-photo-compact/grade',('--web-compact','--web-layout','grade=u8,u8,u32','--export','grade'))]:
            source=ROOT/'examples'/path
            self.cli('wasm',source.with_suffix('.cicada'),*flags,'-o',self.fast)
            self.assertEqual(self.fast.read_bytes(),source.with_suffix('.wasm').read_bytes())
