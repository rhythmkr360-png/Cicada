"""Native memory, file, library and self-host bootstrap regression tests."""
from pathlib import Path
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'niral.py'
sys.path.insert(0,str(ROOT))
import niral
import native_x64

@unittest.skipUnless(sys.platform.startswith('linux') and __import__('platform').machine().lower() in ('x86_64','amd64'),'normal native Linux x64 runtime required')
class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.d=Path(self.tmp.name)
    def source(self,s):
        p=self.d/'test.nr';p.write_text(s);return p
    def cli(self,*args,code=0,env=None):
        p=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,text=True,env=env,timeout=20)
        self.assertEqual(p.returncode,code,p.stdout+p.stderr);return p
    def run_src(self,s,opt='3',code=0,backend='native',args=()):
        return self.cli('run',self.source(s),'-O',opt,'--backend',backend,*[part for a in args for part in ('--arg',a)],code=code)
    def differential(self,s,expected):
        for opt in ('0','1','2','3','s'):
            self.assertEqual(self.run_src(s,opt).stdout,expected,opt)
        if shutil.which('cc'):self.assertEqual(self.run_src(s,backend='c').stdout,expected)

    def test_utf8_binary_literal_roundtrip(self):
        s=r'''@0()i{$0:="a#\"\\\n\u0000\ud83d\ude00";!x1($0);!x2($0,5);x12($0);x4($0);^0;}'''
        expected='10\n0\na#"\\\n\0😀'
        p=self.source(s);b=self.d/'test.nb';t=self.d/'unpacked.nr';b2=self.d/'again.nb'
        self.cli('pack',p,'-o',b);self.cli('unpack',b,'-o',t);self.cli('pack',t,'-o',b2)
        self.assertEqual(b.read_bytes(),b2.read_bytes())
        self.assertEqual(self.cli('run',b).stdout,expected)
        self.differential(s,expected)

    def test_memory_copy_resize_and_signed_fields(self):
        s='''@0()i{
 $0:=x0(24);!x7($0,0);
 x8($0,0,-9223372036854775808);x8($0,8,9223372036854775807);
 x9($0,8,$0,0,16);!x7($0,8);!x7($0,16);
 !x13($0,32)==$0;!x7($0,24);x13($0,8);!x7($0,0);
 x13($0,0);!x1($0);!x9($0,0,$0,0,0);x4($0);^0;
}'''
        self.differential(s,'0\n-9223372036854775808\n9223372036854775807\ntrue\n0\n-9223372036854775808\n0\n0\n')

    def test_f64_fields_and_register_preservation(self):
        s='''@1(d)d{$1:=$0+1.0;$2:=x0(24);x17($2,0,$1);x17($2,8,-0.0);x17($2,16,0.0/0.0);x13($2,32);!x16($2,0);!1.0/x16($2,8);!x16($2,16)!=0.0;!x16($2,24);x4($2);^$1+2.0;}
@0()i{!@1(4.5);^0;}'''
        self.differential(s,'5.5\n-inf\ntrue\n0\n7.5\n')

    def test_traps_and_checked_handles(self):
        cases=[
          ('x0(-1)','buffer size out of range'),('x0(67108865)','buffer size out of range'),
          ('x1(0)','invalid buffer handle'),('x1(-1)','invalid buffer handle'),
          ('x1(65537)','invalid buffer handle'),('x2(x0(0),0)','buffer access out of bounds'),
          ('x2(x0(1),-1)','buffer access out of bounds'),('x3(x0(1),1,0)','buffer access out of bounds'),
          ('x3(x0(1),0,-1)','byte out of range'),('x3(x0(1),0,256)','byte out of range'),
          ('x7(x0(7),0)','buffer access out of bounds'),('x8(x0(8),1,9)','buffer access out of bounds'),
          ('i(x16(x0(7),0))','buffer access out of bounds'),('x17(x0(8),1,3.0)','buffer access out of bounds'),
          ('x9(x0(1),0,x0(1),0,-1)','buffer access out of bounds'),
          ('x9(x0(1),0,x0(1),0,2)','buffer access out of bounds'),
          ('x13(x0(1),-1)','buffer size out of range'),('x11(-1)','argument index out of range'),
          ('x14(256)','exit status out of range'),('x5("a\\u0000b")','embedded NUL in path'),
        ]
        for exp,msg in cases:
            for opt in ('0','3'):
                with self.subTest(exp=exp,opt=opt):
                    self.assertIn(msg,self.run_src('@0()i='+exp,opt,70).stderr)
        s='@0()i{$0:=x0(1);x4($0);$1:=x0(1);^x1($0);}'
        self.assertIn('invalid buffer handle',self.run_src(s,code=70).stderr)
        s='@0()i{$0:=x0(1);x4($0);x4($0);^0;}'
        self.assertIn('invalid buffer handle',self.run_src(s,code=70).stderr)

    def test_finite_decimal_bits(self):
        self.differential('@0()i{$0:="-0.0";$1:="1.5";$2:="5e-324";!x20($0);!x20($1);!x20($2);x4($0);x4($1);x4($2);^0;}','-9223372036854775808\n4609434218613702656\n1\n')
        for literal in ('""','"nan"','"inf"','"1e999"','"1.0junk"'):
            for backend in ('native','c') if shutil.which('cc') else ('native',):
                self.assertIn('invalid finite float',self.run_src('@0()i=x20('+literal+')',backend=backend,code=70).stderr)

    def test_system_effects_not_removed(self):
        s='''@0()i{$0:=x0(1);$1:=x3($0,0,7);!x2($0,0);$2:=x3($0,0,9);!x2($0,0);$3:="a";$4:="a";!$3!=$4;!F&&x3($0,0,4)==4;!x2($0,0);x4($0);x4($3);x4($4);^0;}'''
        self.differential(s,'7\n9\ntrue\nfalse\n9\n')

        fs=niral.Parser('@0()i=@1();@1()i=x0(1)').program();niral.Checker(fs).check()
        rows=niral.make_index(fs)
        self.assertTrue(rows[0]['may_use_runtime'])
        self.assertFalse(rows[0]['may_print'])

    def test_file_roundtrip_and_cli_args(self):
        source=self.d/'source.bin';target=self.d/'output.bin'
        raw=bytes(range(256))*32+b'\x00\xff';source.write_bytes(raw)
        s='''@0()i{!x10();$0:=x11(1);$1:=x11(2);$2:=x5($0);!x1($2);!x6($1,$2);x4($0);x4($1);x4($2);^0;}'''
        for opt in ('0','3'):
            p=self.run_src(s,opt,args=(source,target))
            self.assertEqual(p.stdout,'3\n'+str(len(raw))+'\n'+str(len(raw))+'\n')
            self.assertEqual(target.read_bytes(),raw)
        if shutil.which('cc'):
            self.assertEqual(self.run_src(s,backend='c',args=(source,target)).stdout,p.stdout)
            self.assertEqual(target.read_bytes(),raw)
        self.assertIn('file open failed',self.run_src('@0()i=x5(x11(1))',code=70,args=(self.d/'nonexistent',)).stderr)
        target.write_bytes(b'keep')
        self.assertIn('invalid buffer handle',self.run_src('@0()i=x6(x11(1),0)',code=70,args=(target,)).stderr)
        self.assertEqual(target.read_bytes(),b'keep')

    def test_exclusive_file_creation_and_executable_permissions(self):
        path=self.d/'unique'
        for backend in ('native','c') if shutil.which('cc') else ('native',):
            for op in (18,19):
                if path.exists():path.unlink()
                src='@0()i{$0:=x11(1);$1:="bytes";!x'+str(op)+'($0,$1);x4($0);x4($1);^0;}'
                self.assertEqual(self.run_src(src,backend=backend,args=(path,)).stdout,'5\n')
                self.assertEqual(path.read_bytes(),b'bytes')
                if op==18:self.assertEqual(path.stat().st_mode&0o777,0o700)
                self.assertIn('file open failed',self.run_src(src,backend=backend,args=(path,),code=70).stderr)
                self.assertEqual(path.read_bytes(),b'bytes')

    def test_stdout_stderr_and_explicit_exit(self):
        s='@0()i{!42;x12("raw\\u0000");x15("error");x14(17);^0;}'
        p=self.run_src(s,code=17);self.assertEqual(p.stdout,'42\nraw\x00');self.assertEqual(p.stderr,'error')

    def test_library_merge_pack_and_protect_inputs(self):
        lib=ROOT/'stdlib'/'buffers.nr';src=ROOT/'examples'/'memory.nr'
        self.assertEqual(self.cli('run',src,'--lib',lib).stdout,'35\n12\n3.5\nNiral\nAI compiler\n')
        packed=self.d/'merged.nb';self.cli('pack',src,'--lib',lib,'-o',packed)
        self.assertEqual(self.cli('run',packed).stdout,'35\n12\n3.5\nNiral\nAI compiler\n')
        other=self.d/'library.nr';other.write_text('@0()i=0')
        self.cli('check',src,'--lib',other,code=2)
        self.cli('pack',src,'--lib',lib,'-o',lib,code=2)

    def test_type_errors_and_unsupported_target(self):
        for s in ('@0()i=x99()','@0()i=x0()','@0()i=x0(T)','@0()i=x17(1,0,3)','@0()i=x16(1,0)','@0()i="\\ud800"'):
            self.cli('check',self.source(s),code=2)
        p=self.source('@0()i=x0(1)');out=self.d/'out'
        for flags in (('--target','windows-x64'),('--freestanding',)):
            self.assertIn('normal Linux x64',self.cli('build',p,'-o',out,*flags,code=2).stderr)
            self.assertFalse(out.exists())

    def test_native_memory_without_toolchain(self):
        env={**os.environ,'PATH':'','CC':'missing'}
        self.assertEqual(self.cli('run',self.source('@0()i{$0:=x0(8);x8($0,0,42);!x7($0,0);x4($0);^0;}'),env=env).stdout,'42\n')

@unittest.skipUnless(sys.platform.startswith('linux') and __import__('platform').machine().lower() in ('x86_64','amd64'),'Linux x64 stage0 execution required')
class Stage0Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup);cls.d=Path(cls.tmp.name)
        cls.compiler=cls.d/'stage0'
        subprocess.run([sys.executable,str(CLI),'build',str(ROOT/'bootstrap'/'stage0.nr'),'-O','2','-o',str(cls.compiler)],
                       env={**os.environ,'PATH':'','CC':'missing'},check=True,capture_output=True,timeout=20)
        cls.env={**os.environ,'PATH':'','CC':'missing','PYTHONHOME':'/nonexistent'}
    def compile(self,data,ok=True):
        src=self.d/'input';out=self.d/'output';src.write_bytes(data)
        if out.exists():out.unlink()
        p=subprocess.run([str(self.compiler),str(src),str(out)],capture_output=True,env=self.env,timeout=5)
        self.assertEqual(p.returncode,0 if ok else 2,p.stderr)
        if ok:
            image=out.read_bytes()
            self.assertEqual(image[:4],b'\x7fELF');self.assertEqual(struct.unpack_from('<H',image,18)[0],62)
            self.assertNotIn(b'libc.so',image)
            self.assertEqual(struct.unpack_from('<Q',image,96)[0],len(image))
            self.assertTrue(os.access(out,os.X_OK))
            q=subprocess.run([str(out)],env=self.env,capture_output=True,timeout=5)
            return image,q.returncode
        self.assertFalse(out.exists());self.assertIn(b'stage0:',p.stderr)
    def test_text_and_packed_native_codegen(self):
        rng=random.Random(17)
        exprs=[('40+2',42),('(8+6)*3',42),('2+3*4-4',10),('(-7)*(-6)',42),('9223372036854775807+9223372036854775807+44',42),('256',70),('-1',70)]
        exprs += [(f'({a}+{b})*{c}',(a+b)*c) for a,b,c in ((rng.randrange(1,10),rng.randrange(1,10),rng.randrange(1,10)) for _ in range(15))]
        for expr,expected in exprs:
            with self.subTest(expr=expr):
                src=('@0()i='+expr).encode()
                fs=niral.Parser(src.decode()).program();niral.Checker(fs).check()
                a,ar=self.compile(src);b,br=self.compile(niral.pack(fs))
                self.assertEqual((ar,br),(expected,expected));self.assertEqual(a,b)

    def test_packed_minimum_i64_and_return_block(self):
        s='@0()i{^(-9223372036854775808)*2+42;}'
        fs=niral.Parser(s).program();niral.Checker(fs).check()
        self.assertEqual(self.compile(niral.pack(fs))[1],42)
        self.assertEqual(self.compile(b'# comment\n @0 ( ) i { ^ ( 7 * 6 ); } # done')[1],42)

    def test_stage0_refuses_overwrite(self):
        src=self.d/'same.nr';src.write_bytes(b'@0()i=42')
        p=subprocess.run([str(self.compiler),str(src),str(src)],capture_output=True,env=self.env,timeout=5)
        self.assertEqual(p.returncode,70);self.assertEqual(src.read_bytes(),b'@0()i=42')

    def test_invalid_input_rejected(self):
        for data in (b'@0()i=1/2',b'@0()i=()',b'@0()i=42 junk',b'@0()i=9223372036854775808',b'NRL\x01\x01\x00\x01\x01\x80',b'NRL\x01\x02',b'@0()i=1.0'):
            with self.subTest(data=data):self.compile(data,False)
