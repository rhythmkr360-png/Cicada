"""Exercise the opt-in, proof-backed math cache through the public compiler."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
NODE=shutil.which('node')
DECLS=''' :names
@80:sin(x:d)d=extern("cicada.browser","sin")
@81:cos(x:d)d=extern("cicada.browser","cos")
@82:angle(y:d,x:d)d=extern("cicada.browser","atan2")
'''
FRAME='@1:init()i=0\n@2:event(id,k)i=0\n@3:frame(t:d,dt:d,w:d,h:d,x:d,y:d,down:b)i'
class StageMath(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.p=Path(self.temp.name)
    def build(self,source,flags=('--web-stage-batch','--web-cache-math'),label='v',ok=True):
        src=self.p/(label+'.cicada');out=self.p/(label+'.wasm');src.write_bytes(source if isinstance(source,bytes) else source.encode())
        r=subprocess.run([sys.executable,ROOT/'cicada.py','wasm',src,*flags,'-o',out],capture_output=True,timeout=25)
        self.assertEqual(r.returncode,0 if ok else 2,r.stderr)
        return out if ok else r.stderr.decode()
    def node(self,body):
        head="""
import assert from 'node:assert/strict';import fs from 'node:fs';import {pathToFileURL} from 'node:url';
const p=process.argv[2],root=pathToFileURL(process.argv[3]+'/').href;
const mod=label=>new WebAssembly.Module(fs.readFileSync(p+'/'+label+'.wasm'));
const fresh=(label)=>{
 const calls={sin:0,cos:0,atan2:0},browser=Object.fromEntries(Object.keys(calls).map(k=>[k,(...v)=>{++calls[k];return Math[k](...v);}]));
 return {calls,fn:new WebAssembly.Instance(mod(label),{'cicada.browser':browser,'cicada.packet':{flush(){throw Error('unexpected flush');}}}).exports};
};
"""
        r=subprocess.run([NODE,'--input-type=module','-',self.p,ROOT],input=(head+body).encode(),capture_output=True,timeout=25);self.assertEqual(r.returncode,0,r.stderr.decode())
    def test_opt_in_target_and_legacy_demo(self):
        opts=('--ui-prelude','--export','init','--export','event','--export','frame')
        src=(ROOT/'examples/web-light-loom/loom.cicada').read_bytes()
        for target,fixture in [('--web-stage','loom.wasm'),('--web-stage-batch','loom-batch.wasm')]:
            p=self.build(src,(target,*opts));self.assertEqual(p.read_bytes(),(ROOT/'examples/web-light-loom'/fixture).read_bytes())
            new=self.build(src,(target,'--web-cache-math',*opts),label='new');self.assertNotEqual(new.read_bytes(),p.read_bytes())
        msg=self.build(DECLS+FRAME+'=0',('--browser','--web-cache-math'),ok=False);self.assertIn('requires --web-stage',msg)
    @unittest.skipUnless(NODE,'Node required')
    def test_same_result_bits_zero_sign_atan2_subnormals_and_nonfinite(self):
        s=DECLS+FRAME+'''=0
@4:negzero(k)d{for j in 4{?j==k:^sin(-d(j));}^9.0;}
@5:quad(k)d{for j in 4{?j==k:^angle(-d(j),-0.0);}^9.0;}
@6:tiny(k)d{for j in 4{?j==k:^sin(d(j)*5e-324);}^9.0;}
@7:inf(k)d{for j in 4{?j==k:^cos(1.0/(d(j)-1.0));}^9.0;}
@8:nan(k)d{for j in 4{?j==k:^sin(0.0/(d(j)-1.0));}^9.0;}
@9:pole(k)d{for j in 4{?j==k:^angle(1.0/(d(j)-1.0),-0.0);}^9.0;}
'''
        self.build(s,label='on');self.build(s,('--web-stage-batch',),label='off')
        self.node("""
const a=fresh('on'),b=fresh('off');const bits=x=>new BigUint64Array(new Float64Array([x]).buffer)[0];
for(let r=0;r<4;r++)for(let j=0n;j<4n;j++)for(const name of ['negzero','quad','tiny','inf','nan','pole']){
 const x=a.fn[name](j),y=b.fn[name](j);assert.equal(bits(x),bits(y),name);
}
assert(Object.is(a.fn.negzero(0n),-0));assert.equal(a.fn.quad(0n),-Math.PI);assert.equal(a.fn.tiny(1n),Number.MIN_VALUE);
assert(Number.isNaN(a.fn.inf(1n)));assert(Number.isNaN(a.fn.nan(1n)));
assert.deepEqual(b.calls,{sin:48,cos:16,atan2:32});assert.deepEqual(a.calls,{sin:16,cos:8,atan2:8});
""")
    @unittest.skipUnless(NODE,'Node required')
    def test_lazy_branches_short_circuit_and_zero_trips(self):
        s=DECLS+FRAME+'''=0
@4:branch(k,on:b)i{for j in 7{?on&&j==k&&cos(d(j))>0.0:^1;}^0;}
@5:empty()i{for j in 0{sin(d(j));}^0;}
@6:prefix(stop:i)i{for j in 4{?j==stop:^1/0;sin(d(j));}^0;}
'''
        self.build(s,('--web-stage','--web-cache-math'))
        self.node("""
const a=fresh('v'),b=fresh('v');assert.equal(a.fn.branch(0n,0),0n);assert.equal(a.fn.empty(),0n);assert.equal(a.fn.branch(20n,1),0n);
assert.deepEqual(a.calls,{sin:0,cos:0,atan2:0});
assert.equal(a.fn.branch(0n,1),1n);assert.equal(a.fn.branch(0n,1),1n);assert.equal(a.calls.cos,1);
assert.equal(b.fn.branch(0n,1),1n);assert.equal(b.calls.cos,1);
assert.throws(()=>a.fn.prefix(0n),WebAssembly.RuntimeError);assert.equal(a.calls.sin,0);
assert.throws(()=>a.fn.prefix(2n),WebAssembly.RuntimeError);assert.equal(a.calls.sin,2);
assert.equal(a.fn.prefix(-1n),0n);assert.equal(a.calls.sin,4);
assert.equal(Object.keys(a.fn).some(k=>k.includes('memory')),false);
""")
    def test_reject_unknown_effects_mutated_inputs_bounds_and_multiple_indices(self):
        # An accepted range excludes zero/one trips and very large tables.
        # Out-of-scope data, effectful calls and trapping operations are never
        # hidden by memoization (nor are mutable local/index values).
        for expr in [
            'for j in 4{q:=d(j);?down:q=x;sin(q);}',
            'for j in 4{sin(d(j)+x);}', 'for j in 4{sin(tap(d(j)));}',
            'for j in 4{sin(d(i(2.0/d(j))));}', 'for j in 4{sin(d(1/(j-1)));}',
            'for j in 1{sin(d(j));}',
            'for j in 257{sin(d(j));}', 'for j in i(x){sin(d(j));}',
            'for r in 4{for j in 8{sin(d(r)+d(j));}}',
            'for j in 4{q:=x;?down{q=d(j);}sin(q);}',
        ]:
            with self.subTest(expr=expr):
                s=DECLS+FRAME+'{'+expr+'^0;}\n@4:tap(x:d)d=x'
                on=self.build(s).read_bytes();off=self.build(s,('--web-stage-batch',)).read_bytes();self.assertEqual(on,off)
    def test_packed_reassigned_loop_variable_never_trusted(self):
        import niral as nr
        # Surface 'for' bindings are read-only. Packed blocks need not have
        # come from that lowering; reject the lookalike rather than indexing
        # a table using an unproven or even arbitrarily large i64.
        fs,_=nr.parse_bytes((DECLS+FRAME+'{for j in 5{sin(d(j));}^0;}').encode())
        frame=next(f for f in fs if f.id==3)
        loop=next(z for z in nr.walk(frame.body) if z.op=='while')
        copy,_,user=loop.a[1].a[0]
        user.a=((nr.n('set',copy.a[0],nr.n('int',9223372036854775807)),*user.a[0]),)
        target=('--web-stage-batch','--ui-init','f1','--ui-event','f2','--stage-frame','f3')
        src=nr.pack(fs)
        self.assertEqual(self.build(src,(*target,'--web-cache-math')).read_bytes(),self.build(src,target).read_bytes())

    @unittest.skipUnless(NODE,'Node required')
    def test_recursion_nested_scopes_and_packed_source(self):
        import niral as nr
        s=DECLS+FRAME+'''=0
@4:rec(k)i{for q in 3{?q==1&&k>0:rec(k-1);sin(-d(q));}^0;}
@5:scoped(k:i,v:d)d{sum:=0.0;for j in 3{?k==0{a:=d(j);sum=sum+sin(a);}:{b:=v;sum=sum+sin(b);}}^sum;}
'''
        fs,_=nr.parse_bytes(s.encode());packed=nr.pack(fs)
        for label,flags in [('on',('--web-stage-batch','--web-cache-math')),('off',('--web-stage-batch',))]:
            self.build(packed,(*flags,'--ui-init','f1','--ui-event','f2','--stage-frame','f3'),label=label)
        self.node("""
const a=fresh('on'),b=fresh('off');assert.equal(a.fn.f4(5n),0n);assert.equal(b.fn.f4(5n),0n);assert.equal(a.calls.sin,3);assert.equal(b.calls.sin,18);
for(const [k,v] of [[1n,1.25],[0n,0],[0n,2],[1n,.3],[1n,.8]])assert.equal(a.fn.f5(k,v),b.fn.f5(k,v));
assert(a.calls.sin<=b.calls.sin-15);
""")
    @unittest.skipUnless(NODE,'Node required')
    def test_admission_bounds_and_private_memory_isolation(self):
        cases=[(256,'sin(d(j));cos(d(j));angle(d(j),1.0);',1,2),
               (2,'sin(d(j));'*24,16,8)]
        for n,body,cached,uncached in cases:
            with self.subTest(n=n):
                s=DECLS+FRAME+'=0\n@4:run()i{for j in '+str(n)+'{'+body+'}^0;}'
                self.build(s)
                self.node("""
const x=fresh('v'),y=fresh('v');const total=a=>Object.values(a.calls).reduce((s,n)=>s+n,0);
const m=x.fn['cicada.draw-memory'];assert.equal(m.buffer.byteLength,65536);const packet=new Uint8Array(m.buffer,0,61456);packet.fill(0xa5);
const n="""+str(n)+",cold=n*"+str(cached+uncached)+",raw=n*"+str(uncached)+""";
x.fn.run();assert.equal(total(x),cold);assert(packet.every(v=>v===0xa5));
x.fn.run();assert.equal(total(x),cold+raw);assert.equal(total(y),0);
y.fn.run();assert.equal(total(y),cold);assert.equal(m.buffer.byteLength,65536);
""")
    @unittest.skipUnless(NODE,'Node required')
    def test_scoped_host_drawing_limits_prefix_and_cleanup(self):
        s=DECLS+'@77:rect(x:d,y:d,w:d,h:d,r:d,g:d,b:d,a:d)i=extern("cicada.browser","rect")\n'+FRAME+'''{
for outer in 8193{for j in 3{rect(sin(d(j)),0.0,1.0,1.0,50.0,100.0,80.0,0.6);}}
^0;}'''
        self.build(s)
        self.node("""
const {mountUI}=await import(root+'web/cicada-ui.mjs'),{fixture}=await import(root+'tests/stage_mock.mjs');
const f=fixture();await assert.rejects(()=>mountUI(f.root,mod('v'),{canvas:f.canvas}),/draw limit/);assert.equal(f.calls.filter(x=>x[0]==='fillRect').length,8192);assert.equal(f.pending.size,0);
const g=fixture();let k=0;f.ctx.fillRect=()=>{if(++k===777)g.root.append(f.canvas);};
await assert.rejects(()=>mountUI(f.root,mod('v'),{canvas:f.canvas}),/no longer in its mount/);assert.equal(k,777);assert.equal(f.pending.size,0);
""")
