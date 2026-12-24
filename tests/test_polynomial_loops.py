"""Exact finite-difference lowering, numeric edge cases, observable uses and effects."""
import math,os,platform,random,shutil,struct,subprocess,sys,tempfile,unittest
from fractions import Fraction as Q
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import native_x64,niral
from kernel_ranges import Dy
from polynomial_loops import Analysis,Bail,checked,apply

S='''@0()i{$0:=x0(256);$1:=d(x10()%11-3)/8.0;$2:=0;
~$2<32{$3:=d($2-4)/8.0;$4:=($3+$1)*($3+$1)+($3-0.5)*($3-0.5)-1.0;
x8($0,$2*8,i($4*64.0));$2=$2+1;}x6(x11(1),$0);^0;}'''
P='($3+$1)*($3+$1)+($3-0.5)*($3-0.5)-1.0'
def parse(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs
def gen(src,on=True,**kw):
    fs=parse(src);before=niral.pack(fs);counts={}
    result=native_x64.generate(fs,report=counts,polynomial_loops=on,**kw)
    assert before==niral.pack(fs)
    return result,counts
def run(*c,env=None):return subprocess.run(list(map(str,c)),capture_output=True,timeout=20,env=env)
class ProofTests(unittest.TestCase):
    def test_range_fuel_and_precision(self):
        for bad in [Dy(-2**53,2**53,0),Dy(1,2,-1023),Dy(1,2,1023)]:
            with self.assertRaises(Bail):checked(bad)
        self.assertEqual(checked(Dy(-(2**53-1),2**53-1,0)).q,0)
        fs=parse(S);raw=niral.pack(fs)
        for budget in ([0,10],[10000,0],[2,4]):
            report={};self.assertIs(apply(fs[0],report,budget),fs[0]);self.assertFalse(report)
        counts={};self.assertIsNot(apply(fs[0],counts,[100000,1]),fs[0]);self.assertEqual(counts['exact_polynomial_quadratics'],1)
        self.assertEqual(raw,niral.pack(fs))
    def test_gate_and_ordinary_packed_input(self):
        new,c=gen(S);self.assertEqual(c['exact_polynomial_values'],1);self.assertNotEqual(gen(S,False)[0],new)
        fs=niral.Reader(niral.pack(parse(S))).program();niral.Checker(fs).check();self.assertEqual(native_x64.generate(fs),new)
        for opts in [dict(opt=t) for t in ('0','1','2','s')]:
            self.assertEqual(gen(S,**opts)[0],gen(S,False,**opts)[0])
        pure=S.replace('x0(256)','9').replace('x10()%11','6').replace('x8($0,$2*8,i($4*64.0));','$0=$0+i($4*64.0);').replace('x6(x11(1),$0);^0;','^$0;')
        for opts in [dict(target='windows-x64'),dict(target='linux-x64',freestanding=True)]:
            self.assertEqual(gen(pure,**opts)[0],gen(pure,False,**opts)[0])
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'p.nr';src.write_text(S)
            p=run(sys.executable,ROOT/'niral.py','build',src,'--backend','c','--no-polynomial-loops','-o',Path(d)/'out')
            self.assertEqual(p.returncode,2);self.assertIn(b'native backend only',p.stderr)
    def test_reject_unsafe_and_unprofitable_roots(self):
        for text in [
            S.replace('$2<32','$2<65'),S.replace('$2<32','$2<7'),S.replace('$2:=0','$2:=1'),S.replace('$2=$2+1','$2=$2+2'),
            S.replace('$3:=d($2-4)/8.0','$3:=d($2-4)/3.0'),
            S.replace('$3:=d($2-4)/8.0','$3:=d($2-4)*1e-309'),
            S.replace('d(x10()%11-3)/8.0','x16($0,0)'),
            S.replace(P,'($3+$1)*($3+$1)*($3+$1)-1.0'),
            S.replace(P,'($3+$1)*($3+$1)+($3-0.5)*($3-0.5)-1e300'),
            S.replace('d($2-4)','d(($2-4)*9223372036854775807)'),
            S.replace('$3:=d($2-4)/8.0;','$1=$1+1.0;$3:=d($2-4)/8.0;'),
            S.replace('i($4*64.0)','i(1.0/$4)'),S.replace('x8($0,$2*8,i($4*64.0))','x17($0,$2*8,$4)'),
            S.replace('$1:=d(x10()%11-3)/8.0','$1:=0.125'),
            S.replace('$2=$2+1;','?$2==9{$2=$2+1;}$2=$2+1;')]:
            with self.subTest(source=text):
                code,r=gen(text)
                self.assertNotIn('exact_polynomial_values',r)
                self.assertEqual(code,gen(text,False)[0])
    def test_module_and_per_loop_budgets(self):
        f=parse(S)[0];r={};budget=[100000,1];first=apply(f,r,budget);self.assertIsNot(first,f);self.assertIs(apply(f,r,budget),f);self.assertEqual(budget[1],0)
@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64'),'native Linux x64')
class RunTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.d=Path(d.name)
    def exes(self,src,on=True):
        a=[]
        for state in (False,True):
            code,q=gen(src,state);p=self.d/str(int(state));p.write_bytes(code);p.chmod(0o755);a.append(p)
        self.assertEqual(q.get('exact_polynomial_values',0)>0,on);return a
    def compare(self,exe,*args,env=None,output=True,rc=0):
        vals=[]
        for i,e in enumerate(exe):
            p=self.d/'out';p.unlink(missing_ok=True)
            proc=run(e,p,*args,env=env);vals.append((proc.returncode,proc.stdout,proc.stderr,p.read_bytes() if output and p.exists() else None))
        self.assertEqual(*vals);self.assertEqual(vals[0][0],rc,vals[0][:3]);return vals[0]
    def test_quadratic_exact_integer_oracle_and_linear(self):
        e=self.exes(S);out=self.compare(e)[-1];bias=Q(-1,8)
        for j,(n,) in enumerate(struct.iter_unpack('<q',out)):
            x=Q(j-4,8);self.assertEqual(n,int(((x+bias)**2+(x-Q(1,2))**2-1)*64))
        linear='($3+$1)*0.5+($3+$1)*0.25+($3+0.125)*0.125'
        s=S.replace(P,linear).replace('64.0','512.0');e=self.exes(s);ex=self.compare(e)[-1]
        self.assertEqual(gen(s)[1].get('exact_polynomial_quadratics'),0)
        self.assertEqual(tuple(n for n, in struct.iter_unpack('<q',ex)),tuple(int(((Q(j-4,8)+bias)*Q(3,4)+(Q(j-4,8)+Q(1,8))*Q(1,8))*512) for j in range(32)))
    def test_exact_random_coefficients_and_i64_extremes(self):
        rng=random.Random(74013)
        seeds=(-(1<<63),-91,-1,0,37,(1<<63)-1)
        for index in range(15):
            n=(8,16,32,48,64)[index%5];shift=rng.randrange(-8,9);a,b,c=(rng.randrange(1,9) for _ in range(3))
            src=f'''@0()i{{$9:=x5(x11(2));$0:=x0({8*n});$1:=d(x7($9,0)%37)/8.0;$2:=0;
~$2<{n}{{$3:=d($2+({shift}))/8.0;$4:=($3+$1)*($3+$1)*{a}.0+($3-0.25)*{b}.0+{c}.0;
x8($0,$2*8,i($4*64.0));$2=$2+1;}}x6(x11(1),$0);^0;}}'''
            e=self.exes(src);conf=self.d/'seed'
            for seed in seeds:
                conf.write_bytes(struct.pack('<q',seed));o=self.compare(e,conf)[-1]
                bias=Q((abs(seed)%37)*(-1 if seed<0 else 1),8)
                expected=[int((a*(Q(j+shift,8)+bias)**2+b*(Q(j+shift,8)-Q(1,4))+c)*64) for j in range(n)]
                self.assertEqual(tuple(n for n, in struct.iter_unpack('<q',o)),tuple(expected))
    def test_values_beyond_loop_scope_and_early_language_trap(self):
        s=S.replace('x6(x11(1),$0);^0;','x6(x11(1),$0);^$2;');e=self.exes(s);self.compare(e,rc=32)
        s=S.replace('x8($0,$2*8,','?$2==3{!i($4*64.0);^7;}x8($0,$2*8,');e=self.exes(s)
        self.assertTrue(self.compare(e,output=False,rc=7)[1])
        s=S.replace('x8($0,$2*8,','?$2==4{!i($4*64.0);!x2($0,300);}x8($0,$2*8,');e=self.exes(s)
        p=self.compare(e,output=False,rc=70);self.assertTrue(p[1]);self.assertIn(b'buffer access out of bounds',p[2])
    def test_raw_observation_when_zero_is_excluded(self):
        p='($3+$1)*($3+$1)+($3-0.5)*($3-0.5)+100.0'
        s=S.replace(P,p).replace('x8($0,$2*8,i($4*64.0))','x17($0,$2*8,$4)');e=self.exes(s);o=self.compare(e)[-1]
        for j,(v,) in enumerate(struct.iter_unpack('<d',o)):
            z=Q(j-4,8);self.assertEqual(Q(v),(z-Q(1,8))**2+(z-Q(1,2))**2+100)
    def test_unknown_float_keeps_nonfinites_subnormals_and_conversion_traps(self):
        s=S.replace('$1:=d(x10()%11-3)/8.0;', '$8:=x5(x11(2));$1:=x16($8,0);')
        e=self.exes(s,False);conf=self.d/'bits'
        for bits,traps in ((0,False),(1,False),(1<<63,False),(0x7ff0000000000000,True),
                           (0x7ff8000000000001,True),(0x7ff0000000000001,True)):
            conf.write_bytes(struct.pack('<Q',bits))
            r=self.compare(e,conf,output=not traps,rc=70 if traps else 0)
            if traps:self.assertIn(b'float to integer out of range',r[2])
    def test_input_reads_and_effectful_arguments_are_not_repeated(self):
        s=S.replace(P,'($3+x16($0,0))*($3+x16($0,0))+($3-0.5)*($3-0.5)-1.0')
        e=self.exes(s,False);self.compare(e)
        s='@8(dd)d=$0+$0+$1\n'+S.replace(P,'@8(($3+$1)*($3+$1),x16($0,0))+($3-0.5)*($3-0.5)-1.0')
        e=self.exes(s,False);self.compare(e)
    @unittest.skipUnless(shutil.which('cc'),'MXCSR fixture needs cc')
    def test_round_modes_daz_ftz_signed_zero_and_fp_traps(self):
        c=self.d/'mx.c';so=self.d/'mx.so'
        c.write_text('#include <xmmintrin.h>\n#include <stdlib.h>\n__attribute__((constructor)) static void set(void){unsigned v=strtoul(getenv("NRMODE"),0,0),x=_mm_getcsr();x&=~(0xe040u|63u);if(v==1)x&=~(1u<<12);else x|=v;_mm_setcsr(x);}')
        self.assertEqual(run('cc','-shared','-fPIC',c,'-o',so).returncode,0)
        e=self.exes(S)
        for rm in (0,0x2000,0x4000,0x6000):
            for dz in (0,0x8040):
                env={**os.environ,'LD_PRELOAD':str(so),'NRMODE':str(rm|dz)};self.compare(e,env=env)
        env={**os.environ,'LD_PRELOAD':str(so),'NRMODE':'1'};self.compare(e,env=env)
        # Independent inexact op remains at its original use; don't erase its FP trap.
        e=self.exes(S.replace('i($4*64.0)','i($4*64.0)+i($1/3.0)'));self.compare(e,env=env,rc=-8,output=False)
        # Sign of zero is observable by a binary buffer store, so leave this
        # root on the original path even though some values cancel exactly.
        s=S.replace('x8($0,$2*8,i($4*64.0))','x17($0,$2*8,$4)').replace(P,'($3+$1)*($3+$1)-($3+$1)*($3+$1)')
        e=self.exes(s,False)
        for rm in (0,0x2000,0x4000,0x6000):self.compare(e,env={**os.environ,'LD_PRELOAD':str(so),'NRMODE':str(rm)})
if __name__=='__main__':unittest.main()
