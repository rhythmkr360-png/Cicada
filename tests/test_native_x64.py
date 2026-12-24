"""Additional direct-codegen regression and differential tests."""
import os
from pathlib import Path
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

class NativeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name)
    def file(self,s):
        p=self.dir/'case.nr'; p.write_text(s,encoding='utf-8'); return p
    def cmd(self,*args,env=None,code=0):
        p=subprocess.run([sys.executable,str(CLI),*map(str,args)],text=True,capture_output=True,env=env)
        self.assertEqual(p.returncode,code,p.stdout+p.stderr)
        return p

    def test_no_toolchain(self):
        # An empty PATH means the emitter cannot find gcc, clang, as or ld.
        env={**os.environ,'PATH':'','CC':'definitely-not-a-compiler'}
        self.assertEqual(self.cmd('run',ROOT/'examples'/'demo.nb',env=env).stdout,'42\n5050\n6\n144\n3\n')

    def test_linux_elf_header(self):
        fs,_=niral.load(ROOT/'examples'/'demo.nb')
        binary=native_x64.generate(fs,'linux-x64')
        self.assertEqual(binary[:4],b'\x7fELF')
        self.assertEqual(struct.unpack_from('<H',binary,18)[0],62)
        self.assertIn(b'/lib64/ld-linux-x86-64.so.2',binary)
        self.assertIn(b'libc.so.6',binary)
        self.assertTrue(b'\x48\x01\xc8' in binary or b'\x48\x05' in binary)

    @unittest.skipUnless(sys.platform.startswith('linux') and __import__('platform').machine().lower() in ('x86_64','amd64'), 'Linux x64 execution required')
    def test_freestanding(self):
        f=self.file('@0()i=40+2')
        out=self.dir/'standalone'
        self.cmd('build',f,'--freestanding','-o',out)
        b=out.read_bytes()
        self.assertLess(len(b),1024)
        self.assertNotIn(b'libc.so.6',b)
        self.assertNotIn(b'ld-linux',b)
        self.assertEqual(subprocess.run([str(out)]).returncode,42)
        f=self.file('@0()i=1/0')
        self.cmd('build',f,'--freestanding','-o',out)
        proc=subprocess.run([str(out)],capture_output=True,text=True)
        self.assertEqual(proc.returncode,70)
        self.assertIn('division by zero',proc.stderr)
        f=self.file('@0()i{!42;^0;}')
        self.cmd('build',f,'--freestanding','-o',out,code=2)

    def test_windows_pe_header(self):
        fs,_=niral.load(ROOT/'examples'/'demo.nb')
        b=native_x64.generate(fs,'windows-x64',tests=True)
        self.assertEqual(b[:2],b'MZ')
        off=struct.unpack_from('<I',b,0x3c)[0]
        self.assertEqual(b[off:off+4],b'PE\0\0')
        self.assertEqual(struct.unpack_from('<H',b,off+4)[0],0x8664)
        self.assertEqual(struct.unpack_from('<H',b,off+24)[0],0x20b)
        self.assertIn(b'msvcrt.dll\0',b)
        self.assertIn(b'printf\0',b)
        self.assertIn(b'kernel32.dll\0',b)

    def test_optimized_integer_division(self):
        rng=random.Random(812)
        values=[-(1<<63),-(1<<63)+1,-100,-11,-1,0,1,11,100,(1<<63)-1]+[rng.randrange(-(1<<63),(1<<63)) for _ in range(12)]
        divisors=[1,2,3,4,7,11,128,1009,2147483647,1<<40,(1<<63)-1]
        defs=[]; checks=[]; index=1
        for d in divisors:
            div=index; rem=index+1; index+=2
            defs.extend((f'@{div}(i)i=$0/{d}',f'@{rem}(i)i=$0%{d}'))
            for v in values:
                q=abs(v)//d*(-1 if v<0 else 1); r=v-q*d
                checks.append(f'(@{div}({v})=={q}&&@{rem}({v})=={r})')
        # Use several modest-size test functions rather than a deeply nested expression.
        tests=['&'+str(1000+i)+'='+'&&'.join(checks[i:i+10]) for i in range(0,len(checks),10)]
        f=self.file('\n'.join(defs+tests))
        out=self.cmd('test',f,'-O','3').stdout
        self.assertIn(f'{len(tests)}/{len(tests)} passed',out)
        out0=self.cmd('test',f,'-O','0').stdout
        self.assertEqual(out,out0)

    def test_float_and_cast_edges(self):
        text='''@1(dd)d=$0+$1
@2(dd)d=$0-$1
@3(dd)d=$0*$1
@4(dd)d=$0/$1
&10=@1(1.5,2.0)==3.5
&11=@2(1.5,2.0)==-0.5
&12=@3(1.5,2.0)==3.0
&13=@4(1.5,2.0)==0.75
&14=!(0.0/0.0==0.0)
&15=0.0/0.0!=0.0
&16=!(0.0/0.0<0.0)
&17=!(0.0/0.0<=0.0)
&18=!(0.0/0.0>0.0)
&19=!(0.0/0.0>=0.0)
&20=b(0.0/0.0)
&21=!b(-0.0)
&22=i(-9223372036854775808.0)==-9223372036854775808
&23=i(-3.9)==-3
&24=d(T)==1.0
&25=d(-42)==-42.0
&26=i(F)==0
&27=-(-2.5)==2.5
'''
        self.assertIn('18/18 passed',self.cmd('test',self.file(text)).stdout)
        for expr in ('i(0.0/0.0)','i(1.0/0.0)','i(-1.0/0.0)','i(9223372036854775808.0)'):
            self.assertIn('float to integer out of range',self.cmd('run',self.file('@0()i='+expr),code=70).stderr)

    def test_registers_across_calls(self):
        f=self.file('''@1(ii)i{?$0==0{^$1;}:{^@1($0-1,$1+1);}}
@2(iiiii)i=$0+$1+$2+$3+$4
@0()i{$0:=10;$1:=20;$2:=30;$3:=40;$4:=50;!@1($0,$1);!@2($0,$1,$2,$3,$4);!$0+$1+$2+$3+$4;^0;}
''')
        self.assertEqual(self.cmd('run',f,'-O','3').stdout,'30\n150\n150\n')
        self.assertEqual(self.cmd('run',f,'-O','0').stdout,'30\n150\n150\n')

    @unittest.skipUnless(shutil.which('cc'), 'optional C reference compiler unavailable')
    def test_c_backend_comparison(self):
        f=ROOT/'examples'/'demo.nr'
        self.assertEqual(self.cmd('run',f,'--backend','native').stdout,self.cmd('run',f,'--backend','c').stdout)
        self.assertEqual(self.cmd('test',f,'--backend','native').stdout,self.cmd('test',f,'--backend','c').stdout)

if __name__=='__main__': unittest.main(verbosity=2)
