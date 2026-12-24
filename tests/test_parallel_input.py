"""x22 checked immutable source, full-span validation, ABI and mixed pool reuse."""
import json,os,platform,random,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];MASK=(1<<64)-1
def signed(x):return ((x+(1<<63))&MASK)-(1<<63)
def words(vals):return b''.join(struct.pack('<q',signed(x)) for x in vals)
@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine() in ('x86_64','amd64'),'Linux x64 required')
class InputMap(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.d=Path(td.name);self.nr=self.d/'app.nr';self.exe=self.d/'exe'
    def cli(self,*args,ok=True):
        p=subprocess.run([sys.executable,ROOT/'niral.py',*args],capture_output=True,text=True,timeout=15)
        self.assertEqual(p.returncode==0,ok,p.stderr);return p
    def build(self,src,*fl):
        self.nr.write_text(src);self.cli('build',self.nr,'-o',self.exe,*fl)
    def runprog(self,*args,env=None):
        return subprocess.run([self.exe,*args],capture_output=True,text=True,timeout=15,env=env)
    base='''@9(iii)i=$1*37+$0*3-$2
@7(iii)i{@9($0,$1,$2);?$0%7==0{^-$1+$2-$0;}^@9($0,$1,$2);}
@8(iii)i=$0+$1*3+$2
@6(ii)i=$0-$1
@0()i{
 $0:=x5(x11(1));$1:=x5(x11(2));$2:=x5(x11(3));$3:=x7($2,0);$4:=x7($2,8);$5:=x7($2,16);
 !x22(7,$0,$1,$3,$4,$5);
 x6(x11(4),$1);x6(x11(5),$0);^0;
}'''
    def test_boundary_words_input_immutable_and_output_suffix_all_levels(self):
        rnd=random.Random(197);values=[-(1<<63),(1<<63)-1,-1,0,1,5,-8]+[rnd.getrandbits(64) for _ in range(2068)]
        original=words(values)+b'\x91\xfe';a,b,c,out,src=(self.d/x for x in ('a','b','c','out','src'))
        a.write_bytes(original);sentinel=b'\x9e'*(len(original)+7);b.write_bytes(sentinel)
        for mode in ('0','s','1','2','3'):
            self.build(self.base,'-O',mode)
            for n,w,seed in [(0,64,-3),(1,64,12),(17,4,-(1<<63)),(2075,2,(1<<63)-1)]:
                c.write_bytes(words([n,seed,w]));p=self.runprog(a,b,c,out,src)
                self.assertEqual((p.returncode,p.stdout,p.stderr),(0,f'{n}\n',''))
                expect=words((-signed(v)+seed-i if not i%7 else signed(v)*37+i*3-seed) for i,v in enumerate(values[:n]))
                self.assertEqual(out.read_bytes(),expect+sentinel[n*8:]);self.assertEqual(src.read_bytes(),original)
    def test_packed_reachability_and_rejection_for_unsupported_backends(self):
        self.nr.write_text(self.base);nb=self.d/'a.nb';self.cli('pack',self.nr,'-o',nb);self.cli('build',nb,'-o',self.exe)
        row={v['id']:v for v in json.loads(self.cli('index',nb).stdout)['symbols']}
        self.assertIn(7,row[0]['calls']);self.assertIn(9,row[7]['calls']);self.assertIn(22,row[0]['runtime_ops']);self.assertIn('x22(7',self.cli('edit-context',nb,'7').stdout)
        for flags in [('--backend','c'),('--target','windows-x64'),('--freestanding',)]:
            self.assertIn('x22 parallel map requires',self.cli('build',nb,'-o',self.exe,*flags,ok=False).stderr)
        self.assertIn('x22 parallel map requires',self.cli('emit-c',nb,'-o',self.d/'ref.c',ok=False).stderr)
        a,b,c,out,src=(self.d/x for x in ('a','b','c','out','src'))
        a.write_bytes(words([5,8]));b.write_bytes(words([57,11]));c.write_bytes(words([2,33,2]));p=self.runprog(a,b,c,out,src,env={**os.environ,'PATH':'','PYTHONHOME':'/missing'})
        self.assertEqual((p.returncode,p.stdout,p.stderr),(0,'2\n',''));self.assertEqual(out.read_bytes(),words([28,266]))
    def test_checked_invalid_aliased_empty_and_no_worker_before_validation(self):
        src='''@1(iii)i=$0+$1+$2
@0()i{$0:=x5(x11(1));$1:=x0(x7($0,0));$2:=x0(x7($0,8));
 ?x7($0,40)!=0{x4($1);} ?x7($0,48)!=0{x4($2);} ?x7($0,56)!=0{$2=$1;}
 !x22(1,$1,$2,x7($0,16),x7($0,32),x7($0,24));x6(x11(2),$2);^0;}'''
        self.build(src);cfg=self.d/'cfg';out=self.d/'out';so=None
        if shutil.which('cc'):
            from test_native_pool import HOOK
            h=self.d/'h.c';h.write_text(HOOK);so=self.d/'h.so'
            subprocess.run(['cc','-O2','-shared','-fPIC',h,'-ldl','-pthread','-o',so],check=True,capture_output=True)
        for szin,szout,n,w,fi,fo,alias,msg in [
            (0,0,-1,0,1,1,1,'parallel count out of range'),(0,0,8388609,1,0,0,0,'parallel count out of range'),
            (0,0,0,65,1,1,1,'parallel workers out of range'),(0,0,0,0,0,0,1,'parallel workers out of range'),
            (0,0,0,1,1,1,1,'invalid buffer handle'),(15,0,2,2,0,1,0,'parallel input buffer too short'),
            (16,15,2,2,0,0,0,'buffer access out of bounds'),(16,16,2,2,0,1,0,'invalid buffer handle'),
            (0,0,0,1,0,1,0,'invalid buffer handle'),(0,0,0,1,0,0,1,'parallel input and output must be distinct'),
            (16,16,2,2,0,0,1,'parallel input and output must be distinct')]:
            cfg.write_bytes(words([szin,szout,n,w,1,fi,fo,alias]));out.unlink(missing_ok=True)
            p=self.runprog(cfg,out,env={**os.environ,**({'LD_PRELOAD':str(so)} if so else {})})
            self.assertEqual((p.returncode,p.stdout),(70,''));self.assertIn('Niral trap: '+msg,p.stderr);self.assertFalse(out.exists())
            if so:self.assertIn('POOL 0 0 0 0 0 0 0 0 0 0 0 ',p.stderr)
    def test_argument_order_nested_expression_and_no_effect_in_kernel(self):
        src='@4(iii)i=$0+$1+$2\n@3(i)i{!$0;^$0;}\n@0()i{$0:=x0(8);$1:=x0(8);!x22(4,@3($0),@3($1),@3(1),@3(8),@3(1));!x7($1,0);^0;}'
        self.build(src);p=self.runprog();self.assertEqual((p.returncode,p.stdout,p.stderr),(0,'1\n2\n1\n8\n1\n1\n8\n',''))
        # An ordinary caller may nest x22 in argument evaluation. Its first map
        # completes and stack context unwinds before it becomes the outer seed.
        self.build('@4(iii)i=$0+$1+$2\n@0()i{$0:=x0(16);$1:=x0(16);$2:=x0(16);x8($0,0,23);!x22(4,$1,$2,2,x22(4,$0,$1,2,7,2),2);!x7($2,0);^0;}')
        self.assertEqual(self.runprog().stdout,'2\n32\n')
        for kernel,why in [
          ('@4(ii)i=0','(iii)i'),('@4(iii)b=T','(iii)i'),('@4(iii)i=x7($1,0)','effect'),
          ('@4(iii)i=@3($0) @3(i)i=x4($0)','effect'),('@4(iii)i=$1/$0','positive literal'),
          ('@4(iii)i=i(d($1))','floating'),('@4(iii)i=@4($0,$1,$2)','recursive'),
          ('@4(iii)i=x21(6,$1,1,0,1) @6(ii)i=0','effect'),('@4(iii)i{?F{x15($2);}^0;}','effect'),
          ('@4(iii)i=x22(4,$0,$1,1,0,1)','effect')]:
            self.nr.write_text(kernel+'\n@0()i{$0:=x0(8);$1:=x0(8);^x22(4,$0,$1,1,9,2);}')
            p=self.cli('check',self.nr,ok=False);self.assertIn('x22',p.stderr);self.assertIn(why,p.stderr)
        self.nr.write_text('@4(iii)i=0\n@0()i{$0:=4;^x22($0,1,2,1,0,1);}')
        self.assertIn('literal function ID',self.cli('check',self.nr,ok=False).stderr)
    def test_reused_pool_alternates_x21_x22_dynamic_tile_boundaries_and_handles(self):
        src='''@4(iii)i=$1*17+$0-$2
@5(ii)i=$0*51+$1
@0()i{$0:=x5(x11(1));$1:=x0(x1($0));$2:=x0(x1($0));$3:=0;
 ~$3<8{
   $4:=8191+$3%3;$5:=2+$3%7;
   x21(5,$1,$4,$3,$5);x22(4,$0,$2,$4,$3,$5);x22(4,$2,$1,$4,-$3,$5);
   $6:=0;$7:=0;~$6<$4{$7=$7*31+x7($1,$6*8);$6=$6+1;}!$7;
   x4($2);$2=x0(x1($0));x13($1,x1($0));$3=$3+1;
 }x6(x11(2),$0);^0;}'''
        self.build(src)
        vals=[signed(i*9418753231675473) for i in range(8193)];a=self.d/'a';b=self.d/'b';a.write_bytes(words(vals))
        expect=[]
        for j in range(8):
            h=0
            for i,v in enumerate(vals[:8191+j%3]):h=signed(h*31+(v*17+i-j)*17+i+j)
            expect.append(h)
        p=self.runprog(a,b);self.assertEqual((p.returncode,p.stdout,p.stderr),(0,''.join(f'{v}\n' for v in expect),''));self.assertEqual(a.read_bytes(),b.read_bytes())
        if shutil.which('cc'):
            from test_native_pool import HOOK
            h=self.d/'pool-faults.c';h.write_text(HOOK);so=self.d/'pool-faults.so'
            subprocess.run(['cc','-O2','-shared','-fPIC',h,'-ldl','-pthread','-o',so],check=True,capture_output=True)
            for mode in ('2','3','5','6'):
                p=self.runprog(a,b,env={**os.environ,'LD_PRELOAD':str(so),'POOL_HOOK':mode})
                self.assertEqual((p.returncode,p.stdout),(0,''.join(f'{v}\n' for v in expect)),p.stderr)
                self.assertTrue(p.stderr.startswith('POOL '),p.stderr);self.assertEqual(a.read_bytes(),b.read_bytes())
