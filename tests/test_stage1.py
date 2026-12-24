"""Self-hosting compiler integration and differential tests on Linux x86-64."""
import os, sys, tempfile, subprocess, unittest, random, struct, stat
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral
from bootstrap.make_seed import seed

@unittest.skipUnless(sys.platform.startswith('linux') and __import__('platform').machine().lower() in ('x86_64','amd64'),'Linux x64/glibc')
class Stage1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup)
        cls.dir=Path(cls.tmp.name)
        cls.seed=cls.dir/'runtime.seed';cls.seed.write_bytes(seed())
        cls.src=ROOT/'bootstrap'/'stage1.nr'
        cls.env={**os.environ,'PATH':'','CC':'missing','PYTHONHOME':'/unavailable'}
        initial=cls.dir/'initial'
        subprocess.run([sys.executable,str(ROOT/'niral.py'),'build',str(cls.src),'-O','2','-o',str(initial)],capture_output=True,check=True,timeout=30)
        cls.compiler=cls.dir/'self'
        subprocess.run([str(initial),str(cls.src),str(cls.compiler),str(cls.seed)],env=cls.env,capture_output=True,check=True,timeout=30)
    def setUp(self):
        self.case=tempfile.TemporaryDirectory(dir=self.dir);self.addCleanup(self.case.cleanup);self.d=Path(self.case.name)
    def invoke(self,*args,code=0,compiler=None):
        p=subprocess.run([str(compiler or self.compiler),*map(str,args)],env=self.env,capture_output=True,timeout=15)
        self.assertEqual(p.returncode,code,(p.stdout,p.stderr,args))
        return p
    def source(self,s):
        src=self.d/'source.nr';src.write_text(s,encoding='utf-8');return src
    def packed(self,s):
        fs=niral.Parser(s).program();niral.Checker(fs).check()
        return niral.pack(fs)
    def differential(self,s,args=(),status=0,expected=None):
        src=self.source(s);p=self.d/'packed.nb';p.write_bytes(self.packed(s))
        a=self.d/'a';b=self.d/'b';c=self.d/'reference'
        self.invoke(src,a);self.invoke(p,b)
        self.assertEqual(a.read_bytes(),b.read_bytes())
        subprocess.run([sys.executable,str(ROOT/'niral.py'),'build',str(src),'-O','3','-o',str(c)],check=True,capture_output=True,timeout=15)
        outputs=[subprocess.run([str(x),*map(str,args)],env=self.env,capture_output=True,timeout=10) for x in (a,b,c)]
        self.assertEqual([r.returncode for r in outputs],[status]*3)
        self.assertEqual(outputs[0].stdout,outputs[2].stdout)
        if expected is not None:self.assertEqual(outputs[0].stdout,expected)
        return outputs[0]
    def test_reproducible_self_host_from_text_and_packed(self):
        a=self.d/'a';b=self.d/'b';p=self.d/'packed.nb';q=self.d/'q'
        self.invoke(self.src,a);self.invoke(self.src,b,compiler=a)
        self.assertEqual(self.compiler.read_bytes(),a.read_bytes())
        self.assertEqual(a.read_bytes(),b.read_bytes())
        self.invoke('--pack',self.src,p,compiler=b);self.assertEqual(p.read_bytes(),self.packed(self.src.read_text()))
        self.invoke(p,q,compiler=b);self.assertEqual(q.read_bytes(),a.read_bytes())
        # No seed file supplied; each generation carries its own runtime.
        self.assertEqual(a.stat().st_mode&0o777,0o700)
    def test_recursive_forward_calls_many_args_and_loop(self):
        self.differential('@0()i{$0:=0;$1:=0;~$0<10{$1=$1+@1($0);$0=$0+1;}!$1;!@2(1,2,3,4,5,6,7,8);^0;} @1(i)i{?$0<2{^$0;} : {^@1($0-1)+@1($0-2);}} @2(iiiiiiii)i=$0+$1+$2+$3+$4+$5+$6+$7',expected=b'88\n36\n')
    def test_scopes_and_sparse_slots(self):
        self.differential('@0()i{$1023:=5;?T{$4:=7;!$4;} : {$4:=8;!$4;}{$4:=9;!$4;}$4:=10;!$4;!$1023;^0;}',expected=b'7\n9\n10\n5\n')
    def test_boolean_and_short_circuit(self):
        self.differential('@1()b{!999;^T;} @0()i{!F&&@1();!T||@1();!T&&@1();!F||@1();!1==2;!1!=2;!1<2;!1<=1;!2>1;!2>=2;!i(T);!b(-3);!b(0);!!F;^0;}',expected=b'false\ntrue\n999\ntrue\n999\ntrue\nfalse\ntrue\ntrue\ntrue\ntrue\ntrue\n1\ntrue\nfalse\ntrue\n')
    def test_integer_semantics_and_canonical_pack(self):
        src='@0()i{!9223372036854775807+1;!-9223372036854775808;!-9223372036854775808%-1;!-7/3;!-7%3;!8+2*3-4;!(-5+2)*3;^0;}'
        self.differential(src,expected=b'-9223372036854775808\n-9223372036854775808\n0\n-2\n-1\n10\n-9\n')
        out=self.d/'out.nb';self.invoke('--pack',self.source(src),out);self.assertEqual(out.read_bytes(),self.packed(src))
    def test_division_and_exit_traps(self):
        for expr in ('1/0','1%0','-9223372036854775808/-1','-1','256'):
            with self.subTest(expr=expr):
                src=self.source('@0()i='+expr);out=self.d/'o'
                if out.exists():out.unlink()
                self.invoke(src,out)
                r=subprocess.run([str(out)],env=self.env,capture_output=True,timeout=5)
                self.assertEqual(r.returncode,70);self.assertIn(b'Niral trap:',r.stderr)
    def test_utf8_string_and_all_integer_runtime_ops(self):
        src=r'''@0()i{
          $0:="a#\"\\\n\u0000\ud83d\ude00é";!x1($0);x12($0);
          $1:=x0(16);x8($1,0,-42);x9($1,8,$1,0,8);!x7($1,8);
          x13($1,24);!x7($1,16);x3($1,23,255);!x2($1,23);
          !x10();$2:=x11(1);x12($2);x4($0);x4($1);x4($2);x14(17);^0;
        }'''
        self.differential(src,args=('arg',),status=17,expected='12\na#"\\\n\0😀é-42\n0\n255\n2\narg'.encode())
        out=self.d/'out.nb';self.invoke('--pack',self.source(src),out);self.assertEqual(out.read_bytes(),self.packed(src))
    def test_files(self):
        raw=bytes(range(256))*4;inp=self.d/'input';inp.write_bytes(raw);out=self.d/'output'
        src=self.source('@0()i{$0:=x11(1);$1:=x11(2);$2:=x5($0);!x6($1,$2);x4($2);x4($1);x4($0);^0;}')
        a=self.d/'a';self.invoke(src,a)
        r=subprocess.run([str(a),str(inp),str(out)],env=self.env,capture_output=True,check=True)
        self.assertEqual(r.stdout,b'1024\n');self.assertEqual(out.read_bytes(),raw)
    def test_malformed_text(self):
        cases=['@0()d=1.0','@0()i=$0','@0()i{^T;}','@0()i{^0;!2;}','@0()i{?$1{^0;}^1;}',
               '@0()i{?T{$1:=2;}^$1;}','@0()i{^@1();}','@0()i=0 @0()i=0',
               '@0()i{^0;','@0()i=9223372036854775808','@0()i=-9223372036854775809',
               '@0()i="\\ud800"','@0()i="\\udc00"','@0()i="\\q"','@0()i=x16(1,0)',
               '@0()i{~T{^0;}}','@0()i=@0()','@0()i=1+T','@0()i{!2;^0;}garbage']
        for src in cases:
            with self.subTest(src=src):
                out=self.d/'out';p=self.invoke(self.source(src),out,code=2)
                self.assertFalse(out.exists());self.assertIn(b'stage1:',p.stderr)
    def test_malformed_packed(self):
        good=self.packed('@0()i=0')
        cases=[good[:-1],good+b'\x00',b'NRL\x02'+good[4:],b'NRL\x01\x81\x00'+good[5:],
               b'NRL\x01\x01\x00\x01\x03\x02',b'NRL\x01\x01\x00\x01\x20\x02\xc0\x80',
               b'NRL\x01\x01\x00\x01\x01'+b'\xff'*10, b'NRL\x01\x01\x00\x01'+b'\x07'*205+b'\x68']
        for i,raw in enumerate(cases):
            with self.subTest(i=i):
                p=self.d/'raw';p.write_bytes(raw);out=self.d/'out'
                self.invoke(p,out,code=2);self.assertFalse(out.exists())
    def test_refuses_overwrite(self):
        src=self.source('@0()i=42');out=self.d/'out';out.write_bytes(b'keep')
        self.invoke(src,out,code=70);self.assertEqual(out.read_bytes(),b'keep')
        self.invoke('--pack',src,src,code=70);self.assertEqual(src.read_text(),'@0()i=42')
    def test_elf_segments_not_writable_executable(self):
        out=self.d/'out';self.invoke(self.source('@0()i=42'),out);raw=out.read_bytes()
        self.assertEqual(raw[:4],b'\x7fELF')
        phoff=struct.unpack_from('<Q',raw,32)[0];num=struct.unpack_from('<H',raw,56)[0]
        phs=[struct.unpack_from('<IIQQQQQQ',raw,phoff+56*i) for i in range(num)]
        self.assertTrue(all((flags&3)!=3 for _,flags,*_ in phs))
        self.assertEqual(sum(t==1 and flags==5 for t,flags,*_ in phs),2)
        self.assertEqual(subprocess.run([str(out)],env=self.env).returncode,42)
    def test_float_math_casts_and_packed_canonical(self):
        src="""@2(dd)d=$0+$1 @0()i{$0:=@2(1.2e2,-0.5);!$0;!s(4.0);!i($0);!d(3);!b(-0.0);!b(0.0/0.0);!0.0/0.0==0.0;!0.0/0.0!=0.0;!0.0/0.0<0.0;!0.0/0.0>0.0;!0.0/0.0<=0.0;!0.0/0.0>=0.0;!1.0>=1.0;!1.0<2.0;$1:=x0(8);x17($1,0,3.5);!x16($1,0);x4($1);^0;} &3=T"""
        self.differential(src,expected=b'119.5\n2\n119\n3\nfalse\ntrue\nfalse\ntrue\nfalse\nfalse\nfalse\nfalse\ntrue\ntrue\n3.5\n')
        p=self.d/'packed';self.invoke('--pack',self.source(src),p);self.assertEqual(p.read_bytes(),self.packed(src))
    def test_decimal_pack_differential(self):
        rng=random.Random(7)
        literals=['0.0','-0.0','1e-324','5e-324','2.2250738585072014e-308','1.7976931348623157e308','1e+002','9007199254740993.0','0.9999999999999999999']
        literals += [str(rng.randrange(1,10**19))+'e'+str(rng.randrange(-320,280)) for _ in range(100)]
        src='@0()i{'+''.join('!'+x+';' for x in literals)+'^0;}'
        p=self.d/'packed';self.invoke('--pack',self.source(src),p)
        self.assertEqual(p.read_bytes(),self.packed(src))
    def test_float_cast_traps_and_decimal_overflow(self):
        for expr in ('i(0.0/0.0)','i(1.0/0.0)','i(9223372036854775808.0)'):
            a=self.d/'a'
            if a.exists():a.unlink()
            self.invoke(self.source('@0()i='+expr),a)
            self.assertEqual(subprocess.run([str(a)],env=self.env,capture_output=True).returncode,70)
        p=self.d/'overflow';self.invoke(self.source('@0()i{!1e999;^0;}'),p,code=70)
        self.assertFalse(p.exists())
    def test_test_definitions_validated_but_not_run(self):
        self.differential('@0()i=0 &1=T &2=F')
        for src in ('@0()i=@1() &1=T','@0()i=0 &1=3','@0()i=0 &0=T'):
            self.invoke(self.source(src),self.d/'out',code=2)
    def test_3d_scene(self):
        src=(ROOT/'benchmarks'/'3d'/'scene'/'scene.nr').read_text()+'\n@0()i{!@13(24,16,T);^0;}'
        r=self.differential(src)
        self.assertEqual(len(r.stdout.splitlines()),24*16+1)
    def test_shipped_binary_rebuild(self):
        shipped=ROOT/'bootstrap'/'niral-stage1-linux-x64'
        if not shipped.exists():self.skipTest('prebuilt artifact not installed')
        out=self.d/'out';self.invoke(self.src,out,compiler=shipped)
        self.assertEqual(shipped.read_bytes(),out.read_bytes())
        self.assertEqual(shipped.read_bytes(),self.compiler.read_bytes())
