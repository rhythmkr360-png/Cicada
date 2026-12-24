"""Finite loop proof, native register lifetimes, and exact FP semantics for induction tables."""
import os,platform,shutil,struct,subprocess,sys,tempfile,unittest
from fractions import Fraction as Q
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import native_x64, niral
from induction_tables import D,Unknown,exact,operation,apply
from optimizer import walk
from typed_x64 import TypedCompiler

def parse(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs
def gen(src,on=True,**opts):
    fs=parse(src);wire=niral.pack(fs);counts={}
    b=native_x64.generate(fs,report=counts,induction_tables=on,**opts)
    assert wire==niral.pack(fs)
    return b,counts
def run(*cmd,env=None):return subprocess.run(list(map(str,cmd)),capture_output=True,timeout=30,env=env)
S='@0()i{$0:=0.0;$1:=0;~$1<32{$2:=d($1-3)/8.0;$0=$0+$2*$2+($2*0.25);$1=$1+1;}^i($0);}'
class InductionProof(unittest.TestCase):
    def test_exact_dyadic_only_and_signed_zero(self):
        self.assertEqual(exact(Q(3,8)),D(Q(3,8),0))
        for q in (Q(1,3),Q(1,2**1074),Q(2**1024),Q(2**58+1)):
            with self.assertRaises(Unknown):exact(q)
        a,b=exact(Q(1,8)),exact(-Q(1,8));both=operation('+',a,b,False)
        self.assertEqual(both.zero,3);self.assertEqual(operation('*',both,both,True).zero,1)
        self.assertEqual(operation('*',both,exact(Q(2)),False).zero,3)
        self.assertEqual(operation('-',D(Q(0),2),D(Q(0),1),False).zero,2)
        self.assertEqual(operation('+',D(Q(0),2),D(Q(0),2),False).zero,2)
        with self.assertRaises(Unknown):operation('/',a,D(Q(0),1),False)
    def test_limits_and_no_wire_changes(self):
        f=parse(S)[0]
        for budget in ([0,100000],[32768,2],[8,200000]):
            c={};initial=niral.pack([f]);out=apply(f,c,budget);self.assertIs(out,f);self.assertEqual(initial,niral.pack([f]));self.assertFalse(c)
        c={};out=apply(f,c,[32768,262144]);self.assertEqual(c['induction_table_loops'],1)
        self.assertEqual(c['induction_table_data_bytes'],512)
        self.assertEqual([x for x in walk(f.body) if x.op=='induction_lut'],[])
        self.assertEqual(len({x.a[1] for x in walk(out.body) if x.op=='induction_lut'}),2)
    def test_ineligible_trip_shapes_and_single_table(self):
        for src in [S.replace('$1:=0','$1:=1'),S.replace('$1<32','$1<=32'),S.replace('$1<32','$1<65'),S.replace('$1<32','$1<7'),
                    S.replace('$1=$1+1','$1=$1+2'),S.replace('$2:=d','?$1==4{$1=$1+1;}$2:=d'),
                    S.replace('+($2*0.25)',''),S.replace('$2:=d','$3:=0;~$3<2{$3=$3+1;}$2:=d')]:
            b,r=gen(src);self.assertFalse(r.get('induction_table_loops'),src);self.assertEqual(b,gen(src,False)[0])
    def test_other_targets_levels_and_cli(self):
        b,r=gen(S);self.assertEqual(r['induction_table_loops'],1);self.assertNotEqual(b,gen(S,False)[0])
        for opts in [dict(opt=k) for k in ('0','1','2','s')]+[dict(target='windows-x64'),dict(freestanding=True,target='linux-x64')]:
            old,_=gen(S,False,**opts);new,r=gen(S,True,**opts);self.assertEqual(old,new);self.assertFalse(r.get('induction_table_sites'))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'s.nr';p.write_text(S)
            cmd=run(sys.executable,ROOT/'niral.py','build',p,'--backend','c','--no-induction-tables','-o',Path(d)/'out')
            self.assertEqual(cmd.returncode,2);self.assertIn(b'native backend only',cmd.stderr)

@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64'),'native Linux x86-64')
class InductionExecution(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.d=Path(temp.name)
    def binaries(self,src,**opts):
        result=[]
        for on in (False,True):
            img,counts=gen(src,on,**opts);p=self.d/('new' if on else 'old');p.write_bytes(img);p.chmod(0o755)
            self.assertEqual(bool(counts.get('induction_table_loops')),on);result.append(p)
        return result,counts
    def compare(self,ex,code=0,env=None,file=True):
        vals=[]
        for n,e in enumerate(ex):
            dst=self.d/f'out{n}';dst.unlink(missing_ok=True);p=run(e,dst,env=env)
            vals.append((p.returncode,p.stdout,p.stderr,dst.read_bytes() if file else None))
        self.assertEqual(*vals);self.assertEqual(vals[0][0],code,vals[0][:3]);return vals[0]
    def test_buffer_cursor_and_integer_oracle(self):
        src='@0()i{$0:=x0(32);$5:=d(x10()+62);$1:=0;~$1<32{$2:=d($1)/32.0;$3:=$2*$2;$4:=$2*(1.0-$2);x3($0,$1,i(128.0*$3+$5*$4));$1=$1+1;}x6(x11(1),$0);^0;}'
        ex,r=self.binaries(src);self.assertGreater(r.get('register_buffer_bases',0),0)
        self.assertGreater(r.get('protected_induction_table_sites',0),0)
        actual=self.compare(ex)[-1];self.assertEqual(actual,bytes((128*i*i+64*i*(32-i))//1024 for i in range(32)))
    def test_two_live_buffer_bases_spilled_index(self):
        src='@0()i{$0:=x0(256);$1:=x0(256);$2:=0;~$2<32{$3:=$2*8;$4:=d($2-12)/8.0;x17($0,$3,$4*$4);x17($1,$3,($4+0.5)*0.25);$2=$2+1;}x6(x11(1),$0);!x16($1,248);^0;}'
        ordinary=TypedCompiler.enter
        def spill_ints(self,slots,hot=(),constants=(),fhot=(),**kwargs):
            return ordinary(self,slots,(),constants,fhot,**kwargs)
        with patch.object(TypedCompiler,'enter',spill_ints):
            ex,r=self.binaries(src,prove_indexed_records=True)
        self.assertGreater(r.get('frame_induction_table_indexes',0),0);self.assertGreater(r.get('checked_indexed_record_loops',0),0)
        self.assertGreater(r.get('protected_induction_table_sites',0),0)
        data=self.compare(ex)[-1];self.assertEqual(struct.unpack('<32d',data),tuple(((i-12)/8.)**2 for i in range(32)))
    def test_branch_fact_does_not_leak_and_mutable_inputs_stay_dynamic(self):
        src='@0()i{$0:=x0(32*24);$1:=0;~$1<32{$2:=d($1-3)/8.0;$3:=$2*$2;$4:=$2*0.25;?$1%3==0{$3=9.0;}x17($0,24*$1,$3+2.0);x17($0,24*$1+8,$4);x17($0,24*$1+16,($2+2.0)*0.5);$1=$1+1;}x6(x11(1),$0);^0;}'
        ex,_=self.binaries(src);rows=struct.iter_unpack('<3d',self.compare(ex)[-1])
        for i,(a,b,c) in enumerate(rows):
            v=(i-3)/8.;self.assertEqual((a,b,c),((9. if i%3==0 else v*v)+2.,v*0.25,(v+2.)*0.5))
    def test_short_circuit_trap_and_early_return(self):
        src='@0()i{$0:=x0(0);$2:=0.0;$1:=0;~$1<32{$3:=d($1)/8.0;$2=$2+$3*$3+$3*0.25;?$1==4{!i($2*1024.0);?$1==4&&x2($0,0)==0{^8;}}$1=$1+1;}^0;}'
        ex,_=self.binaries(src);p=self.compare(ex,code=70,file=False);self.assertTrue(p[1]);self.assertIn(b'buffer access out of bounds',p[2])
        src=src.replace('?$1==4&&x2($0,0)==0{^8;}','^8;')
        ex,_=self.binaries(src);self.compare(ex,code=8,file=False)
    def test_random_dyadic_tables_match_independent_integer_oracle(self):
        import random
        rng=random.Random(22919)
        for n in (8,16,32,64):
            for _ in range(4):
                a=rng.choice((1,2,3,4));bias=rng.randrange(1,32);b=rng.choice((8,16,32))
                c=rng.randrange(1,32);f=rng.choice((8,16,32));d=rng.randrange(1,9)
                src=(f'@0()i{{$0:=x0({16*n});$1:=0;~$1<{n}{{'
                     f'$2:=d($1*{a}-{bias})/{b}.0;$3:=d($1-{c})/{f}.0;'
                     f'x17($0,16*$1,$2*$2+$3);x17($0,16*$1+8,$3*$3-$2*{d}.0);'
                     '$1=$1+1;}x6(x11(1),$0);^0;}')
                ex,_=self.binaries(src);data=self.compare(ex)[-1]
                for i,(v,w) in enumerate(struct.iter_unpack('<dd',data)):
                    left,right=Q(i*a-bias,b),Q(i-c,f)
                    self.assertEqual((v,w),(left**2+right,right**2-left*d))
    @unittest.skipUnless(shutil.which('cc'),'MXCSR test fixture')
    def test_rounding_zero_bits_and_traps(self):
        src='@0()i{$0:=x0(32*32);$1:=0;~$1<32{$2:=d($1-4)/8.0;$3:=$2+0.125;x17($0,32*$1,$3);x17($0,32*$1+8,$3*$3);x17($0,32*$1+16,$2*0.25);x17($0,32*$1+24,$2/3.0);$1=$1+1;}x6(x11(1),$0);^0;}'
        ex,_=self.binaries(src);c=self.d/'mx.c';so=self.d/'mx.so'
        c.write_text('#include <xmmintrin.h>\n#include <stdlib.h>\n__attribute__((constructor)) static void mx(void){unsigned v=strtoul(getenv("NR_FP_MODE"),0,0);unsigned x=_mm_getcsr();x&=~(0xe000u|63u);if(v==1)x&=~(1u<<12);else x|=v;_mm_setcsr(x);}')
        self.assertEqual(run('cc','-std=c11','-shared','-fPIC',c,'-o',so).returncode,0)
        for rounding in (0,0x2000,0x4000,0x6000):
            for ftz in (0,0x8000):
                env={**os.environ,'NR_FP_MODE':str(rounding|ftz),'LD_PRELOAD':str(so)}
                data=self.compare(ex,env=env)[-1];v=struct.unpack_from('<4Q',data,3*32)
                self.assertEqual(v[0],1<<63 if rounding==0x2000 else 0);self.assertEqual(v[1],0)
        # The inexact division must remain a real operation, even though two
        # other expressions in the same loop are valid exact table candidates.
        self.compare(ex,code=-8,env={**os.environ,'NR_FP_MODE':'1','LD_PRELOAD':str(so)},file=False)
