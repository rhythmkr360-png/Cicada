"""Exercise compiled compact UI modules through the public mountUI entry."""
import shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
NODE=shutil.which('node')
SRC='''
:names
@1:init(rows:I,bytes:I)i{
 rows[0]=11;rows[1]=0;rows[2]=1;rows[3]=22;rows[4]=1;rows[5]=1;
 bytes[0]=65;bytes[1]=66;remember(0,2);remember(1,2);^0;
}
@2:event(id,kind,rows:I,bytes:I)i{
 init(rows,bytes);
 ?kind==4{?id!=1||memory(2)!=22||memory(3)!=1:^1;rows[0]=22;rows[1]=1;rows[3]=11;rows[4]=0;^0;}
 ?memory(2)!=0||memory(3)!=0:^1;
 ?id==2:rows[3]=11;:?id==3:rows[0]=0;:?id==4:rows[2]=3;
 :?id==5:bytes[0]=192;:?id==6:remember(0,3);:?id==7:remember(1,-1);
 :?id==8:remember(1,3);:?id==9:remember(0,0);:?id==10:^1;^0;
}
'''
@unittest.skipUnless(NODE,'Node required')
class UIListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup)
        d=Path(cls.tmp.name);src=d/'f.cicada';src.write_text(SRC);cls.wasm=d/'f.wasm'
        cls.compile(src,'init=u32,u8',cls.wasm,'--ui-prelude')
    @staticmethod
    def compile(src,layout,out,*extra):
        subprocess.run([sys.executable,ROOT/'cicada.py','wasm',src,'--web-ui','--web-compact','--web-layout',layout,'--web-opt-ranges',*extra,'--export','init','--export','event','-o',out],check=True,timeout=40,capture_output=True)
    def check(self,mode,path=None):
        p=subprocess.run([NODE,ROOT/'tests/ui_lists_check.mjs',mode,path or self.wasm],capture_output=True,timeout=30)
        self.assertEqual(p.returncode,0,(p.stderr,p.stdout))
    def test_keys_order_focus_lifecycle_reentry(self):self.check('interact')
    def test_lengths_malformed_utf8_keys_and_spans(self):self.check('errors')
    def test_metadata_scope_and_managed_buffers(self):self.check('policy')
    def test_cross_list_action_isolation_and_validate_before_publish(self):
        d=Path(self.tmp.name);src=d/'both.cicada';w=d/'both.wasm'
        src.write_text(""":names
@1:init(a:I,b:I,c:I,d:I)i{
 a[0]=1;a[1]=0;a[2]=1;b[0]=65;c[0]=2;c[1]=0;c[2]=1;d[0]=66;
 remember(0,1);remember(1,1);remember(4,1);remember(5,1);^0;
}
@2:event(id,k,a:I,b:I,c:I,d:I)i{
 init(a,b,c,d);
 ?k==4{?id!=2||memory(2)!=0||memory(3)!=0||memory(6)!=2||memory(7)!=1:^1;d[0]=81;}
 ?id==3{a[0]=3;d[0]=192;}^0;
}""")
        self.compile(src,'init=u32,u8,u32,u8',w,'--ui-prelude');self.check('both',w)
    def test_all_five_key_permutations_keep_identity_with_minimum_moves(self):
        d=Path(self.tmp.name);src=d/'permutations.cicada';w=d/'permutations.wasm'
        src.write_text(""":names
@1:init(order:I,rows:I,pool:I)i{
 for i in l(order){pool[i]=65+i;}
 n:=0;for i in l(order){
  key:=order[i];?key>0{rows[n*3]=key;rows[n*3+1]=key-1;rows[n*3+2]=1;n+=1;}
 }remember(0,n);remember(1,l(order));^0;
}
@2:event(id,k,order:I,rows:I,pool:I)i=init(order,rows,pool)""")
        self.compile(src,'init=u8,u32,u8',w,'--ui-prelude');self.check('permutations',w)
    def test_layout_creation_same_length_byte_cache_and_managed_reads(self):
        w=Path(self.tmp.name)/'mutation.wasm'
        self.compile(ROOT/'tests/ui_list_mutation.cicada','init=u32,u8',w,'--ui-prelude')
        self.check('layout',w)
    def test_compiled_reading_queue_search_actions_and_literal_utf8(self):
        w=Path(self.tmp.name)/'queue.wasm'
        self.compile(ROOT/'web-reading-queue.nproj','init=u8,u8,u8,u32,u8',w)
        self.assertEqual(w.read_bytes(),(ROOT/'examples/web-reading-queue/queue.wasm').read_bytes())
        self.check('demo',w)

if __name__=='__main__':unittest.main()
