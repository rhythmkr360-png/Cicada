"""Checked compact counters and real histogram/waveform output, including fallback paths."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/'examples/web-photo-scopes/scopes.cicada'
HOST=(ROOT/'web/cicada-compact.mjs').as_uri()
NODE=shutil.which('node')

@unittest.skipUnless(NODE,'Node is required for WebAssembly entry tests')
class ScopeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
    def cli(self,*args,rc=0):
        p=subprocess.run([sys.executable,ROOT/'cicada.py',*args],cwd=self.d,capture_output=True,timeout=70)
        self.assertEqual(p.returncode,rc,(args,p.stderr,p.stdout));return p.stdout
    def code(self,s):
        f=self.d/'case.cicada';f.write_text(s);return f
    def pair(self,f,*opts):
        dest=[]
        for i,flags in enumerate([[],['--web-opt-updates']]):
            out=self.d/(str(i)+'.wasm')
            self.cli('wasm',f,'--web-compact',*opts,*flags,'-o',out);dest.append(out)
        return dest
    def js(self,paths,body):
        script=self.d/'probe.mjs';script.write_text(f"""
import assert from 'node:assert/strict';import fs from 'node:fs';import {{openCompactArrays}} from '{HOST}';
const mods=process.argv.slice(2).map(p=>new WebAssembly.Module(fs.readFileSync(p)));
const nUpdates=m=>Number(new TextDecoder().decode(WebAssembly.Module.customSections(m,'cicada.web-updates.v1')[0])||0);
const span=(tag,off,len)=>(BigInt(tag)<<62n)|(BigInt(len)<<32n)|BigInt(off);
"""+body)
        p=subprocess.run([NODE,script,*paths],capture_output=True,timeout=60)
        self.assertEqual(p.returncode,0,(p.stdout,p.stderr));return p.stdout

    def test_scalar_boundaries_and_prior_writes(self):
        src=self.code(''':names
@1:plus(a:I,k){a[0]=9;a[k]=a[k]+4294967295;^a[k];}
@2:minus(a:I,k){a[0]=7;a[k]=a[k]-2147483648;^a[k];}
@3:byte(a:I,k){a[k]=a[k]+255;^a[k];}
@4:prefix(a:I,k){a[0]=6;a[k]=a[k]-1;^a[k];}
''')
        m=self.pair(src,'--web-layout','plus=u32','--web-layout','minus=u32','--web-layout','byte=u8','--web-layout','prefix=u8')
        self.js(m,"""
assert.equal(nUpdates(mods[0]),0);assert.equal(nUpdates(mods[1]),4);
for(const mod of mods){
 const app=await openCompactArrays(mod),u=app.allocate('I',2,'u32'),b=app.allocate('I',2,'u8');
 const readU=()=>[...u.readInto(new Uint32Array(2))],readB=()=>[...b.readInto(new Uint8Array(2))];
 assert.equal(app.run('plus',u,1n),4294967295n);assert.deepEqual(readU(),[9,4294967295]);
 u.write(Uint32Array.of(0,1));assert.throws(()=>app.run('plus',u,1n),WebAssembly.RuntimeError);assert.deepEqual(readU(),[9,1]);
 for (const val of [2147483648,4294967295]){u.write(Uint32Array.of(0,val));assert.equal(app.run('minus',u,1n),BigInt(val-2147483648));}
 u.write(Uint32Array.of(0,2147483647));assert.throws(()=>app.run('minus',u,1n),WebAssembly.RuntimeError);assert.deepEqual(readU(),[7,2147483647]);
 assert.equal(app.run('byte',b,1n),255n);assert.throws(()=>app.run('byte',b,1n),WebAssembly.RuntimeError);assert.deepEqual(readB(),[0,255]);
 for(const bad of [-1n,2n,1n<<32n,(1n<<63n)-1n]){b.write(Uint8Array.of(1,1));assert.throws(()=>app.run('prefix',b,bad),WebAssembly.RuntimeError);assert.deepEqual(readB(),[6,1]);}
}
""")
    def test_fallback_effects_and_no_eligible_binary_identity(self):
        src=self.code(''':names
@1:trace(k){!k;^k;}
@2:effects(a:I,k){a[trace(k)]=a[trace(k)]+1;^a[k];}
@3:varstep(a:I,k,s){a[k]=a[k]+s;^a[k];}
@4:others(a:I,b:I,k){a[k]=b[k]+1;^a[k];}
@5:signed(a:I,k){a[k]=a[k]+2;^a[k];}
@6:big(a:I,k){a[k]=a[k]+4294967296;^a[k];}
@7:offsets(a:I,k){a[k]=a[k+1]+1;^a[k];}
''')
        m=self.pair(src,'--web-layout','effects=u32','--web-layout','varstep=u32','--web-layout','others=u8,u8','--web-layout','signed=i64','--web-layout','big=u32','--web-layout','offsets=u32')
        self.assertEqual(m[0].read_bytes(),m[1].read_bytes())
        self.js(m,"""
for(const mod of mods){const p=[],app=await openCompactArrays(mod,{'cicada.host':{print_i:x=>p.push(x)}}),u=app.allocate('I',2,'u32');
 assert.equal(app.run('effects',u,0n),1n);assert.deepEqual(p,[0n,0n]);
 assert.throws(()=>app.run('effects',u,-1n),WebAssembly.RuntimeError);assert.deepEqual(p,[0n,0n,-1n,-1n]);
 assert.throws(()=>app.run('big',u,0n),WebAssembly.RuntimeError);assert.deepEqual([...u.readInto(new Uint32Array(2))],[1,0]);}
""")
        dynamic=self.pair(self.code(':names @1:inc(a:I,k){a[k]=a[k]+1;^a[k];}'))
        self.assertEqual(dynamic[0].read_bytes(),dynamic[1].read_bytes())
    def test_scopes_all_bins_and_shape_contract(self):
        m=self.pair(SRC,'--export','scope','--web-layout','scope=u8,u32','--web-opt-ranges')
        self.assertEqual(m[1].read_bytes(),(SRC.parent/'scopes.wasm').read_bytes())
        self.js(m,"""
assert(nUpdates(mods[1])>=2);
const fixture=Uint8Array.of(0,0,0,0,255,255,255,1,255,0,0,2,0,255,0,3,0,0,255,4,128,128,128,5,255,255,0,6,0,255,255,7);
let seed=27271828;const rand=()=>seed=(Math.imul(1664525,seed)+1013904223)>>>0;
function expected(src,w,h,c,mode){const bins=new Uint32Array(256*(c+1));for(let p=0;p<w*h;p++){let j=4*p;
 const luma=Math.floor((54*src[j]+183*src[j+1]+19*src[j+2]+128)/256);
 if(mode&1)bins[luma]++;if(mode&2)bins[256+Math.floor((p%w)*c/w)*256+luma]++;}return bins;}
for(const mod of mods){
 const app=await openCompactArrays(mod);
 function buffers(n,c){return [app.allocate('I',n,'u8'),app.allocate('I',(1+c)*256,'u32')];}
 function verify(src,w,h,c,modes){const [a,b]=buffers(src.length,c),out=new Uint32Array(b.length);a.write(src);
  for(const mode of modes){assert.equal(app.run('scope',a,b,BigInt(w),BigInt(h),BigInt(c),BigInt(mode)),mode?BigInt(w*h):0n);assert.deepEqual(b.readInto(out),expected(src,w,h,c,mode));
   if(src===fixture&&mode===3){for(const y of [0,19,54,128,182,201,236,255])assert.equal(out[y],1);
    for(const [x,ys] of [[0,[0,19]],[1,[255,128]],[2,[54,236]],[3,[182,201]]])for(const y of ys)assert.equal(out[(1+x)*256+y],1);}}
  a.close();b.close();}
 verify(fixture,4,2,4,[3,1,2,0,3]);
 for(let i=0;i<48;i++){let w=1+rand()%70,h=1+rand()%30,c=1+rand()%w;
  verify(Uint8Array.from({length:w*h*4},()=>rand()>>>24),w,h,c,[3,2,1,0]);}
 const w=511,h=201,n=w*h,[a,b]=buffers(n*4,1),max=new Uint8Array(n*4).fill(255),out=new Uint32Array(b.length);
 for(const v of [255,0]){max.fill(v);a.write(max);assert.equal(app.run('scope',a,b,511n,201n,1n,3n),BigInt(n));b.readInto(out);assert.equal(out[v],n);assert.equal(out[256+v],n);assert.equal(out[255-v],0);assert.equal(out[256+255-v],0);}
 const before=b.readPrefix(b.length);
 for(const args of [[-1,1,1,3],[1,0,1,3],[512,201,1,3],[511,201,0,3],[511,201,129,3],[511,201,1,9],[511,201,2,3],[8193,1,1,0]]){
  assert.equal(app.run('scope',a,b,...args.map(BigInt)),-1n);assert.deepEqual(before,b.readPrefix(b.length));}
 const empty=app.allocate('I',0,'u8');assert.equal(app.run('scope',empty,b,0n,0n,1n,3n),-1n);
 const raw=(await WebAssembly.instantiate(mod)).exports;
 assert.throws(()=>raw.scope(span(0,0,4),span(2,0,512),1n,1n,1n,3n),WebAssembly.RuntimeError);
 assert.throws(()=>raw.scope(span(2,0,4),span(2,32,512),1n,1n,1n,3n),WebAssembly.RuntimeError);
}
""")
    def test_packed_sibling_slots_and_ui_preservation(self):
        src=self.code('@1(Iii)i{?$2>0{$3:i=$1;$0[$3]=$0[$3]+1;}:{$3:i=$1+1;$0[$3]=$0[$3]-2;}^0;}')
        packed=self.d/'packed.nb';self.cli('pack',src,'--ownership','checked','-o',packed)
        m=self.pair(packed,'--web-layout','f1=u32')
        self.js(m,"""
assert.equal(nUpdates(mods[1]),2);
for(const mod of mods){const app=await openCompactArrays(mod),a=app.allocate('I',2,'u32');a.write(Uint32Array.of(3,4));
 app.run('f1',a,0n,1n);app.run('f1',a,0n,0n);assert.deepEqual([...a.readPrefix(2)],[4,2]);}
""")
        src=self.code(':names @1:init(a:I){a[0]=0;^0;} @2:event(id,kind,a:I){a[0]=a[0]+1;^0;}')
        m=self.pair(src,'--web-ui','--web-layout','init=u32','--export','init','--export','event')
        self.js(m,"""
for(const mod of mods){assert.equal(WebAssembly.Module.customSections(mod,'cicada.ui-buffers.v1').length,1);
 const app=await openCompactArrays(mod),a=app.allocate('I',1,'u32');assert.equal(app.run('init',a),0n);assert.equal(app.run('event',1n,2n,a),0n);assert.deepEqual([...a.readPrefix(1)],[1]);}
""")
    @unittest.skipUnless(sys.platform=='linux' and platform.machine() in ('x86_64','amd64'),'native x64 required')
    def test_native_and_packed_wasm_parity(self):
        packed=self.d/'scope.nb';self.cli('pack',SRC,'--ownership','checked','-o',packed)
        m=self.pair(packed,'--web-layout','f1=u8,u32','--export','@1','--web-opt-ranges')
        actual=self.js(m,"""
const app=await openCompactArrays(mods[1]),a=app.allocate('I',13*9*4,'u8'),b=app.allocate('I',8*256,'u32');
a.write(Uint8Array.from({length:a.length},(_,i)=>(i*59+5)%256));app.run('f1',a,b,13n,9n,7n,3n);console.log([...b.readPrefix(b.length)].join('\\n'));
""")
        src=self.code(SRC.read_text()+'''
@0()i{using a:=I(468);using b:=I(2048);for k in 468{a[k]=(k*59+5)%256;}scope(a,b,13,9,7,3);
 for k in 2048{!b[k];}^0;}
''')
        self.assertEqual(self.cli('run',src,'--ownership','checked','-O','3'),actual)
    def test_cli_error_preserves_output_and_offline_bytes_rebuild(self):
        f=self.d/'keep.wasm';f.write_bytes(b'keep');self.cli('wasm',SRC,'--web-opt-updates','-o',f,rc=2);self.assertEqual(f.read_bytes(),b'keep')
        src=SRC.parent;dst=self.d/'examples/web-photo-scopes';dst.mkdir(parents=True)
        # Mirror the deterministic packager into a temporary tree, never rewrite repository files.
        for p in ('build.py','index.html','scopes.cicada','view.mjs'):shutil.copy2(src/p,dst/p)
        (self.d/'web').mkdir()
        for host in ('cicada-compact.mjs','cicada-pass.mjs','bundle_pass.py'):shutil.copy2(ROOT/'web'/host,self.d/'web'/host)
        (self.d/'cicada.py').write_text('import os,sys\nos.execv(sys.executable,[sys.executable,'+repr(str(ROOT/'cicada.py'))+',*sys.argv[1:]])\n')
        subprocess.run([sys.executable,dst/'build.py'],check=True,capture_output=True)
        for p in ('standalone.html','scopes.wasm'):self.assertEqual((src/p).read_bytes(),(dst/p).read_bytes())
