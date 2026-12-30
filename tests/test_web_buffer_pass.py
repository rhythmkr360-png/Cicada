"""Checked pass lifetimes, native ABI parity, and deterministic second application."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
NODE=shutil.which('node')

@unittest.skipUnless(NODE,'Node required for WebAssembly')
class BufferPassTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
    def probe(self,code,opts,body):
        src=self.d/'case.cicada';src.write_text(':names\n'+code)
        wasm=self.d/'case.wasm';res=subprocess.run([sys.executable,ROOT/'cicada.py','wasm',src,'--web-compact',*opts,'-o',wasm],cwd=self.d,capture_output=True)
        self.assertEqual(res.returncode,0,(res.stdout,res.stderr))
        script=self.d/'check.mjs';script.write_text(f"""
import assert from 'node:assert/strict';import fs from 'node:fs';
import {{openBufferPass}} from '{(ROOT/'web/cicada-pass.mjs').as_uri()}';
const module=new WebAssembly.Module(fs.readFileSync(process.argv[2]));
"""+body)
        res=subprocess.run([NODE,script,wasm],cwd=self.d,capture_output=True,timeout=50)
        self.assertEqual(res.returncode,0,(res.stdout,res.stderr))
    def test_independent_slots_snapshots_and_input_offsets(self):
        self.probe('''@1:mix(a:I,b:I,out:I,delta){
 ?l(a)!=l(b)||l(out)!=l(a):^-1;
 for j in l(out){out[j]=a[j]+b[j]+delta;}^l(out);
}''',['--web-layout','mix=u8,u32,u32'],'''
const make=()=>openBufferPass(module,'mix',['u8','u32'],['u32']),a=await make(),b=await make();
for(const p of [a,b]){
 assert.throws(()=>p.run([2],[0n]),/Missing inputs/);
 assert.throws(()=>p.input(2,0,()=>new Uint32Array(1)),TypeError);
 assert.throws(()=>p.input(0,0,()=>new Uint16Array(2)),TypeError);
 assert.throws(()=>p.input(1,0,()=>new Int32Array(2)),TypeError);
}
const src=Uint8ClampedArray.of(22,7,251,17).subarray(1,3),wide=Uint32Array.of(9,4000,30000,7).subarray(1,3);
for(const [p,x] of [[a,src],[b,Uint8Array.of(1,2)]]){p.input(0,1,()=>x);p.input(1,1,()=>wide);}
let [v,old]=a.run([2],[3n],2n);assert.equal(v,2n);assert.deepEqual(old,Uint32Array.of(4010,30254));
assert.deepEqual(b.run([2],[0n])[1],Uint32Array.of(4001,30002));
src[0]=99;wide[0]=81;
a.input(0,1,()=>{throw Error('unexpected reload');});old[1]=11;
assert.deepEqual(a.run([2],[0n])[1],Uint32Array.of(4007,30251));
assert.deepEqual(old,Uint32Array.of(4010,11));
a.input(0,2,()=>src);assert.deepEqual(a.run([2],[0n])[1],Uint32Array.of(4099,30251));
assert.throws(()=>a.run([2],[2]),TypeError);assert.throws(()=>a.run([],[]),TypeError);
assert.throws(()=>a.run([2.5],[2n]),RangeError);assert.throws(()=>a.run([2**24+1],[2n]),RangeError);
assert.throws(()=>a.run([1],[0n],2n),RangeError);
assert.deepEqual(a.run([1],[0n])[0],-1n); // Ordinary Cicada return, not a trap.
a.input(0,3,()=>new Uint8Array(0));a.input(1,3,()=>new Uint32Array(0));
assert.deepEqual(a.run([0],[0n],0n),[0n,new Uint32Array(0)]);
a.close();a.close();assert.throws(()=>a.run([0],[]),/closed/);assert.throws(()=>a.input(0,0,()=>src),/closed/);
assert.deepEqual(b.run([2],[0n])[1],Uint32Array.of(4001,30002));b.close();
''')
    def test_failed_input_retry_and_borrow_guards(self):
        self.probe('''@1:booleans(bits:B,values:I){
 for j in l(bits){?bits[j]:values[j]=1;:values[j]=0;}^l(bits);
}''',['--web-layout','booleans=bool,u8'],'''
const p=await openBufferPass(module,'booleans',['bool'],['u8']);
const src=Uint8Array.of(1,0),reads=[];
const read=(key,fn)=>p.input(0,key,()=>{reads.push(key);return fn();});
read('a',()=>src);const old=p.run([2],[],2n)[1];
assert.throws(()=>read('b',()=>{throw Error('temporary read failure');}),/temporary/);
assert.throws(()=>read('b',()=>Uint8Array.of(0,2)),RangeError);
assert.throws(()=>read('b',()=>Uint8Array.of(0,1,2)),RangeError);
assert.throws(()=>read('b',()=>new Uint8Array(new SharedArrayBuffer(2))),TypeError);
const detached=Uint8Array.of(0,1);structuredClone(detached.buffer,{transfer:[detached.buffer]});
assert.throws(()=>read('b',()=>detached),TypeError);
read('a',()=>{throw Error('old key should still be resident');});
assert.deepEqual(p.run([2],[],2n)[1],Uint8Array.of(1,0));
read('b',()=>{
 assert.throws(()=>p.close(),/busy/);assert.throws(()=>p.run([2],[]),/busy/);assert.throws(()=>p.input(0,1,()=>src),/busy/);
 return Uint8Array.of(0,1);
});
assert.equal(reads.join(''),'abbbbbb');assert.deepEqual(p.run([2],[],2n)[1],Uint8Array.of(0,1));
assert.deepEqual(old,Uint8Array.of(1,0));
p.close();
''')
    def test_kernel_errors_and_result_mismatch_preserve_prefix(self):
        self.probe('''@1:advance(a:I,out:I,k){!k;out[0]=out[0]+a[0];out[k]=out[k]+1;^out[0];}''',['--web-layout','advance=u8,u32'],'''
let p;const seen=[];
p=await openBufferPass(module,'advance',['u8'],['u32'],{'cicada.host':{print_i:k=>{
 seen.push(k);assert.throws(()=>p.close(),/busy/);assert.throws(()=>p.run([2],[0n]),/busy/);
}}});
p.input(0,1,()=>Uint8Array.of(2));
const s=p.run([2],[1n],2n)[1];assert.deepEqual(s,Uint32Array.of(2,1));
assert.throws(()=>p.run([2],[2n]),WebAssembly.RuntimeError);
assert.throws(()=>p.run([2],[1n],999n),/Unexpected/);
assert.deepEqual(p.run([2],[1n],8n)[1],Uint32Array.of(8,3));
assert.deepEqual(s,Uint32Array.of(2,1));assert.deepEqual(seen,[1n,2n,1n,1n]);p.close();
''')
    def test_failed_two_output_resize_releases_staged_loans(self):
        self.probe('''@1:step(a:I,b:I,c:I){b[0]=b[0]+a[0];c[0]=c[0]+2;^b[0]+c[0];}''',['--web-layout','step=u8,u32,u32'],'''
const p=await openBufferPass(module,'step',['u8'],['u32','u32']);
p.input(0,0,()=>Uint8Array.of(1));assert.equal(p.run([1,1])[0],3n);
const orig=WebAssembly.Memory.prototype.grow;let calls=0;
try{
 WebAssembly.Memory.prototype.grow=function(n){if(++calls>=2)throw RangeError('simulated growth limit');return orig.call(this,n);};
 assert.throws(()=>p.run([300000,300000]),/simulated growth limit/);
 assert.equal(calls,2);assert.equal(p.run([1,1])[0],6n); // Neither old output was replaced.
 assert.equal(p.run([300000,1])[0],7n); // Uses released allocation, no second large growth.
 assert.equal(calls,2);
}finally{WebAssembly.Memory.prototype.grow=orig;p.close();}
''')
    def test_layout_rejection_and_raw_scalar_types(self):
        self.probe('''@1:scale(x:D,y:I,step:d)i{y[0]=i(x[0]*step);^y[0];}''',['--web-layout','scale=f64,u32'],'''
for(const bad of [[],Array(16).fill('u8'),['missing'],Array(1)])await assert.rejects(openBufferPass(module,'scale',bad,['u32']),TypeError);
const p=await openBufferPass(module,'scale',['f64'],['u32']);
p.input(0,1,()=>Float64Array.of(3.5));assert.equal(p.run([1],[2.5])[0],8n);
assert.throws(()=>p.run([1],[2n]),TypeError);assert.throws(()=>p.run([1],[]),TypeError);p.close();
const q=await openBufferPass(module,'scale',['f64'],['u8']);q.input(0,0,()=>Float64Array.of(2));
assert.throws(()=>q.run([1],[1.0]),/storage contract/);q.close();
''')
    def test_reused_outputs_resize_transfer_and_snapshot_isolation(self):
        self.probe('''@1:trace(a:I,out:I,gain){
 for j in l(out){out[j]=a[0]+gain;}^l(out);
}''',['--web-layout','trace=u8,u32'],'''
const p=await openBufferPass(module,'trace',['u8'],['u32']);
p.input(0,1,()=>Uint8Array.of(3));
const first=p.update([2],[1n],2n)[1],independent=p.run([2],[2n])[1];
assert.deepEqual(first,Uint32Array.of(4,4));
first[0]=81;assert.throws(()=>p.update([2],[7n],1n),/Unexpected/);assert.equal(first[0],81);
const next=p.update([2],[3n],2n)[1];assert.equal(first.buffer,next.buffer);
assert.deepEqual(first,Uint32Array.of(6,6));assert.deepEqual(independent,Uint32Array.of(5,5));
const transfer=structuredClone(next,{transfer:[next.buffer]});assert.equal(next.length,0);
assert.deepEqual(p.update([2],[4n])[1],Uint32Array.of(7,7));
const large=p.update([4],[5n])[1];assert.deepEqual(large,Uint32Array.of(8,8,8,8));
assert.deepEqual(transfer,Uint32Array.of(6,6));
const zero=p.update([0],[0n])[1];structuredClone(zero,{transfer:[zero.buffer]});
assert.equal(p.update([0],[0n])[1].length,0);p.close();
''')
    def test_sensor_wasm_and_standalone_rebuild(self):
        demo=ROOT/'examples/web-sensor-pass';dst=self.d/'examples/web-sensor-pass';dst.mkdir(parents=True)
        for f in ('index.html','build.py'):shutil.copy2(demo/f,dst/f)
        (self.d/'web').mkdir()
        for f in ('cicada-pass.mjs','cicada-compact.mjs','bundle_pass.py'):shutil.copy2(ROOT/'web'/f,self.d/'web'/f)
        (self.d/'benchmarks/web-ranges').mkdir(parents=True);shutil.copy2(ROOT/'benchmarks/web-ranges/signal.cicada',self.d/'benchmarks/web-ranges/signal.cicada')
        (self.d/'cicada.py').write_text('import os,sys\nos.execv(sys.executable,[sys.executable,'+repr(str(ROOT/'cicada.py'))+',*sys.argv[1:]])\n')
        r=subprocess.run([sys.executable,dst/'build.py'],cwd=self.d,capture_output=True)
        self.assertEqual(r.returncode,0,(r.stderr,r.stdout))
        for f in ('sensor.wasm','standalone.html'):self.assertEqual((dst/f).read_bytes(),(demo/f).read_bytes())
