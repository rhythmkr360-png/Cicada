"""One Wasm instance with checked UI events and persistent compact array slots."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'; NODE=shutil.which('node')
FRAME=ROOT/'examples/web-frame-budget/frame.cicada'
BRIDGE=('--web-ui','--web-compact')
FLAGS=('--web-layout','init=u8,u32,u32','--web-opt-ranges','--export','init','--export','event')

class UIBufferTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'app.cicada';self.out=self.d/'app.wasm'
    def build(self,source,*flags,rc=0,base=BRIDGE):
        self.src.write_text(source)
        p=subprocess.run([sys.executable,CLI,'wasm',self.src,*base,*flags,'-o',self.out],
                         capture_output=True,timeout=45)
        self.assertEqual(p.returncode,rc,(p.stdout,p.stderr))
    def js(self,mode,*args):
        p=subprocess.run([NODE,ROOT/'tests/ui_buffers_check.mjs',mode,self.out,*args],
                         capture_output=True,timeout=50)
        self.assertEqual(p.returncode,0,(p.stdout,p.stderr))
    def test_cli_shapes_contracts_atomic_and_legacy_demos(self):
        ok=':names @1:init(a:I,b:D)i=0 @2:event(id,k,a:I,b:D)i=0'
        self.build(ok,'--web-layout','event=u8,f64')
        self.out.write_bytes(b'previous')
        for src,flags in [(ok.replace('a:I,b:D)i=0 @2','q:i,a:I,b:D)i=0 @2'),()),
            (ok.replace('event(id,k,','event(k,'),()),(ok.replace('event(id,k,a:I,b:D)','event(id,k,a:D,b:I)'),()),
            (ok.replace('init(a:I,b:D)i=0','init(a:I,b:D)b=T'),()),
            (ok.replace('event(id,k,a:I,b:D)i=0','event(id,k,a:I,b:D)i{!1;^0;}'),()),
            (ok,('--export','init')),(ok,('--browser',)),(ok,('--web-layout','init=u8,f64','--web-layout','event=i64,f64')),
            (ok,('--web-layout','init=u8,f64','--web-layout','init=u8,f64'))]:
            with self.subTest(src=src,flags=flags):
                self.build(src,*flags,rc=2);self.assertEqual(self.out.read_bytes(),b'previous')
        many=','.join('a'+str(i)+':I' for i in range(17))
        self.build(':names @1:init('+many+')i=0 @2:event(id,k,'+many+')i=0',rc=2)
        self.build(ok,base=('--web-ui','--web-arrays'),rc=2)
        self.build((ROOT/'examples/web-bill/split.cicada').read_text(),'--ui-prelude','--export','init','--export','event',base=('--web-ui',))
        self.assertEqual(self.out.read_bytes(),(ROOT/'examples/web-bill/split.wasm').read_bytes())
    @unittest.skipUnless(NODE,'Node required')
    def test_real_abi_fixed_slots_descriptor_checks_and_writer_aliases(self):
        code=':names @1:init(a:I,b:I)i{b[0]=a[0];^0;} @2:event(id,k,a:I,b:I)i{b[0]=a[0]+1;^0;}'
        self.build(code,'--web-layout','event=u8,u32');self.js('raw')
    @unittest.skipUnless(NODE,'Node required')
    def test_distinct_mounts_snapshot_copy_typed_slots_and_release(self):
        self.build(""":names @1:init(a:I,b:D,c:B)i=0
@2:event(id,k,a:I,b:D,c:B)i{ a[0]=a[0]+1;b[0]=b[0]*2.0;c[0]=!c[0];^0;}""")
        self.js('copies')
    @unittest.skipUnless(NODE,'Node required')
    def test_reentrant_reads_writes_teardown_and_event_denied(self):
        self.build(""":names @1:init(a:I)i=0
@2:event(id,k,a:I)i{a[0]=a[0]+1;display(2,d(a[0]),0);^0;}""",'--ui-prelude')
        self.js('busy')
    @unittest.skipUnless(NODE,'Node required')
    def test_storage_failure_init_event_traps_and_remount(self):
        self.build(""":names @1:init(a:B,b:I)i{b[0]=i(a[0]);^0;}
@2:event(id,k,a:B,b:I)i{?id==2:b[0]=256;^4;}""",'--web-layout','init=bool,u8')
        self.js('recovery')
    @unittest.skipUnless(NODE,'Node required')
    def test_source_packed_and_unoptimized_match_reference(self):
        import niral as nr
        import wasm_backend as wb
        from niral_project import Project
        project=ROOT/'web-frame-budget.nproj'
        def build(*flags):
            subprocess.run([sys.executable,CLI,'wasm',project,*BRIDGE,*flags,'-o',self.out],check=True)
        build(*FLAGS)
        self.assertEqual(self.out.read_bytes(),FRAME.with_suffix('.wasm').read_bytes())
        original=self.out.read_bytes();build(*(x for x in FLAGS if x!='--web-opt-ranges'))
        plain=self.d/'plain.wasm';plain.write_bytes(self.out.read_bytes());self.out.write_bytes(original)
        # Pack linked numeric IDs, not a JS text parser. Target-only UI
        # declarations never become native FFI grants.
        ast=Project(nr,project).linked(check=False);wb.checked(ast,False,True,True)
        packed=self.d/'frame.nb';packed.write_bytes(nr.pack(ast));out=self.d/'packed.wasm'
        subprocess.run([sys.executable,CLI,'wasm',packed,*BRIDGE,'--ui-init','f4','--ui-event','f5',
            '--export','@4','--export','@5','--web-layout','f4=u8,u32,u32','--web-opt-ranges','-o',out],check=True)
        self.js('oracle',plain,out)

if __name__=='__main__':unittest.main()
