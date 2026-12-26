"""Exercise generic bounded UTF-8 input/output with actual compiled Wasm."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
NODE=shutil.which('node')
SOURCE='''
:names
@1:init(a:I,b:I,x:I,y:I)i{
 n:=memory(0);m:=memory(1);
 for j in n{x[j]=a[j];}
 for j in m{y[j]=b[j];}
 remember(2,n);remember(3,m);
 display(5,d(memory(4)),0);^0;
}
@2:event(id,k,a:I,b:I,x:I,y:I)i{
 remember(4,memory(4)+1);init(a,b,x,y);
 ?id==6{
  ?a[0]==49:remember(3,99);
  ?a[0]==50{y[0]=192;remember(3,1);}
  ?a[0]==51:remember(3,-1);
  ?a[0]==52:^1;
 }
 ^0;
}
'''

@unittest.skipUnless(NODE,'Node required')
class UITextTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.d=Path(self.tmp.name);self.src=self.d/'echo.cicada';self.wasm=self.d/'echo.wasm'
        self.src.write_text(SOURCE)
        self.cli('wasm',self.src,'--web-ui','--web-compact','--ui-prelude','--web-layout','init=u8,u8,u8,u8',
                 '--export','init','--export','event','-o',self.wasm)
    def cli(self,*args):
        p=subprocess.run([sys.executable,ROOT/'cicada.py',*args],capture_output=True,timeout=30)
        self.assertEqual(p.returncode,0,p.stderr)
    def check(self,mode,*extra):
        p=subprocess.run([NODE,ROOT/'tests/ui_text_check.mjs',mode,self.wasm,*extra],capture_output=True,timeout=40)
        self.assertEqual(p.returncode,0,(p.stderr,p.stdout))
    def test_multiple_fields_atomic_recoverable_validation_composition_and_reentry(self):
        self.check('interact')
    def test_invalid_output_group_failure_cleanup_and_remount(self):
        self.check('failure')
    def test_opt_in_scope_capabilities_slots_and_immutable_plan(self):
        scalar=self.d/'scalar.cicada';out=self.d/'scalar.wasm'
        scalar.write_text(':names @1:init()i=0 @2:event(id,k)i=0')
        self.cli('wasm',scalar,'--web-ui','--export','init','--export','event','-o',out)
        self.check('policy',out)
    def test_demo_exact_outline_at_logical_length_and_real_wasm(self):
        self.src.write_bytes((ROOT/'examples/web-outline/outline.cicada').read_bytes())
        self.cli('wasm',ROOT/'web-outline.nproj','--web-ui','--web-compact','--web-layout','init=u8,u8',
                 '--web-opt-ranges','--export','init','--export','event','-o',self.wasm)
        self.assertEqual(self.wasm.read_bytes(),(ROOT/'examples/web-outline/outline.wasm').read_bytes())
        self.check('outline')

if __name__=='__main__':unittest.main()
