"""Packed conditional sums preserve i64 wrapping, all source state, FP flags and traps."""
import os,platform,random,shutil,struct,subprocess,sys,tempfile,unittest
from fractions import Fraction as Q
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import native_x64,niral,packed_reductions,typed_x64

FIRST="""@0()i{
$20:=x5(x11(2));$0:=x0(56);
$1:=d(x2($20,0)-128)/8.0;$2:=d(x2($20,1)-128)/16.0;
$3:=d(x2($20,2)-128)/32.0;$4:=d(x2($20,3)-128)/64.0;
$5:=d(x2($20,4)-128)/128.0;$6:=d(x2($20,5)-128)/256.0;
$7:=x7($20,8);$8:=x7($20,16);$9:=0;
~$9<32{?$1>0.0{$7=$7+i($1*8.0);} ?0.0<$2{$8=$8+i(4.0*$2);}
$1=$1+$3;$2=$2+$4;$9=$9+1;}
x8($0,0,$7);x8($0,8,$8);x17($0,16,$1);x17($0,24,$2);x17($0,32,$3);x17($0,40,$4);x8($0,48,$9);
x6(x11(1),$0);^0;}"""
SECOND=FIRST.replace('$2=$2+$4;','$2=$2+$4;$4=$4+$6;$3=$3+$5;')
def parse(s):
    fs=niral.Parser(s).program();niral.Checker(fs).check();return fs
def gen(s,on=True,**args):
    fs=parse(s);wire=niral.pack(fs);report={};b=native_x64.generate(fs,report=report,packed_reductions=on,**args)
    assert niral.pack(fs)==wire
    return b,report
def run(*args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=12,env=env)
def blob(co,lo=0,hi=0):
    return bytes(co)+b'\0\0'+struct.pack('<qq',lo,hi)
def oracle(co,lo,hi,n,quad):
    a,b,da,db,dda,ddb=[Q(x-128,2**(k+3)) for k,x in enumerate(co)]
    for k in range(n):
        if a>0:lo+=int(8*a)
        if b>0:hi+=int(4*b)
        a+=da;b+=db
        if quad:da+=dda;db+=ddb
    return struct.pack('<QQ4dQ',lo%(1<<64),hi%(1<<64),float(a),float(b),float(da),float(db),n)
class Rules(unittest.TestCase):
    def test_gate_wire_and_ablations(self):
        for s,level in [(FIRST,'first'),(SECOND,'second')]:
            on,r=gen(s)
            self.assertEqual(r['packed_'+level+'_order_reduction_loops'],1)
            self.assertEqual(r['packed_reduction_lanes'],2)
            direct,dr=gen(s,polynomial_loops=False,induction_tables=False)
            self.assertEqual(dr['packed_reduction_lanes'],2);self.assertEqual(on,direct)
            self.assertNotEqual(on,gen(s,False)[0])
            for op in ('660fe6c0','660fd4f0','660f58dc'):self.assertIn(bytes.fromhex(op),on)
            self.assertTrue(any(y in on for y in (bytes.fromhex('0fae5d'),bytes.fromhex('0fae9d'))))
            fs=niral.Reader(niral.pack(parse(s))).program();niral.Checker(fs).check();wire=niral.pack(fs)
            self.assertEqual(native_x64.generate(fs),on)
            self.assertEqual(native_x64.generate(fs,packed_reductions=False),gen(s,False)[0]);self.assertEqual(wire,niral.pack(fs))
        for t in ('0','1','2','s'):
            self.assertEqual(gen(FIRST,opt=t)[0],gen(FIRST,False,opt=t)[0])
        pure='@0(i)i{'+FIRST.split('$1:=',1)[1].split('x8($0,0',1)[0]
        pure=pure.replace('@0(i)i{d(x2($20,0)-128)','@0(i)i{$1:=d($0%63)').replace('$7:=x7($20,8);$8:=x7($20,16);','$7:=0;$8:=0;')
        for n in range(1,6):pure=pure.replace(f'x2($20,{n})-128',f'$0%{63-n}')
        pure='@0()i=@7(37)\n'+pure.replace('@0(i)i{','@7(i)i{')+'^$7+$8;}'
        for kwargs in [dict(target='windows-x64'),dict(freestanding=True)]:
            self.assertEqual(gen(pure,**kwargs)[0],gen(pure,False,**kwargs)[0])
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'demo.nr';p.write_text(FIRST)
            r=run(sys.executable,ROOT/'niral.py','build',p,'--backend','c','--no-packed-reductions','-o',Path(td)/'out')
            self.assertEqual(r.returncode,2);self.assertIn(b'native backend only',r.stderr)
    def test_unproved_range_and_trip_counts_keep_scalar(self):
        for old,new in [('$9<32','$9<7'),('$9<32','$9<65'),('$9:=0','$9:=1'),('$9=$9+1','$9=$9+2'),
            ('$9:=0;','$9:=0;?x2($20,0)>12{$9=2;}'),('d(x2($20,0)-128)/8.0','x16($20,0)'),
            ('/32.0','/3.0'),('/64.0','*1e-310'),('8.0);}', '8000000000.0);}'),
            ('4.0*$2','(-4.0)*$2'),('4.0*$2','0.0*$2'),('4.0*$2','4.000000000000001*$2')]:
            t=FIRST.replace(old,new);self.assertNotEqual(t,FIRST)
            with self.subTest(change=new):
                b,r=gen(t);self.assertNotIn('packed_positive_reduction_loops',r);self.assertEqual(b,gen(t,False)[0])
    def test_alias_effect_bailouts(self):
        for src in [FIRST.replace('$8=$8+i','$7=$7+i'),FIRST.replace('$1=$1+$3','$1=$1+$2'),
            FIRST.replace('$2=$2+$4;','$2=$2+$4;$4=$4+$6;'),
            SECOND.replace('$1=$1+$3;', '').replace('$3=$3+$5;','$3=$3+$5;$1=$1+$3;'),
            FIRST.replace(' ?0.0<','!$9;?0.0<'),FIRST.replace('$9=$9+1;','?$9==17{^9;}$9=$9+1;'),
            FIRST.replace('i(4.0*$2)','i($1*4.0)'), FIRST.replace('?$1>0.0','?$1>=0.0')]:
            with self.subTest(src=src):
                b,r=gen(src);self.assertNotIn('packed_positive_reduction_loops',r);self.assertEqual(b,gen(src,False)[0])
    def test_proof_fuel_and_unrelated_loops(self):
        f=parse(FIRST)[0];wire=niral.pack([f])
        self.assertIs(packed_reductions.annotate(f,[0]),f)
        self.assertIs(packed_reductions.annotate(f,[12]),f)
        q=packed_reductions.annotate(f,[20000]);self.assertIsNot(q,f);self.assertEqual(niral.pack([f]),wire)
        self.assertTrue(any(hasattr(n,'_packed_reduction_trip') for n in packed_reductions.walk(q.body)))
        self.assertFalse(any(hasattr(n,'_packed_reduction_trip') for n in packed_reductions.walk(f.body)))
@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64'),'native Linux x64')
class Execute(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.d=Path(d.name)
    def exes(self,s,expected=True):
        es=[];reports=[]
        for tag in (False,True):
            b,r=gen(s,tag);p=self.d/str(int(tag));p.write_bytes(b);p.chmod(0o755);es.append(p);reports.append(r)
        self.assertEqual(reports[1].get('packed_positive_reduction_loops',0)>0,expected);return es
    def compare(self,ex,inp,rc=0,env=None):
        q=self.d/'in';q.write_bytes(inp);out=self.d/'out'
        values=[]
        for p in ex:
            out.unlink(missing_ok=True);r=run(p,out,q,env=env)
            values.append((r.returncode,r.stdout,r.stderr,out.read_bytes() if out.exists() else None))
        self.assertEqual(*values);self.assertEqual(values[0][0],rc,values[0][:3]);return values[0]
    def test_fraction_oracle_wrapping_and_restored_state(self):
        r=random.Random(18862069)
        for n in (8,32,64):
            for s,second in [(FIRST,False),(SECOND,True)]:
                e=self.exes(s.replace('$9<32',f'$9<{n}'))
                cases=[[128]*6,[0]*6,[255]*6,[127,130,130,126,126,130]]+[[r.randrange(256) for _ in range(6)] for _ in range(8)]
                for co in cases:
                    for a,b in [(r.getrandbits(62),-r.getrandbits(62)),((1<<63)-1,-(1<<63))]:
                        self.assertEqual(self.compare(e,blob(co,a,b))[-1],oracle(co,a,b,n,second))
    def test_compacted_aliases_and_all_frame_spills(self):
        s=SECOND.replace('?$1>0.0{$7=$7+i($1*8.0);} ?0.0<$2{$8=$8+i(4.0*$2);}', '$10:=$1;$11:=$2;?$10>0.0{$7=$7+i($10*8.0);} ?0.0<$11{$8=$8+i(4.0*$11);}')
        co=(129,220,190,40,0,255)
        enter=typed_x64.TypedCompiler.enter
        with patch.object(typed_x64.TypedCompiler,'enter',lambda self,slots,hot=(),constants=(),fhot=(),**kwargs:enter(self,slots,(),constants,(),**kwargs)):
            e=self.exes(s)
        self.assertEqual(self.compare(e,blob(co))[-1],oracle(co,0,0,32,True))
    def test_int32_cutoff_and_non_power_of_two_scales(self):
        # End of the allowed cast interval. The delta is nonpositive for all
        # possible input bytes, not just this one run.
        src=FIRST.replace('d(x2($20,0)-128)/8.0','d(x2($20,0))+2147483392.0').replace('d(x2($20,2)-128)/32.0','d(0-x2($20,2))').replace('i($1*8.0)','i($1)')
        co=(255,160,0,132,128,128)
        ex=self.exes(src);out=self.compare(ex,blob(co))[-1]
        self.assertEqual(struct.unpack_from('<Q',out)[0],32*((1<<31)-1))
        ex=self.exes(src.replace('2147483392.0','2147483393.0'),False)
        self.assertEqual(struct.unpack_from('<Q',self.compare(ex,blob(co))[-1])[0],32*(1<<31))
        # Non-power-of-two scales which are exactly representable on these inputs.
        ex=self.exes(FIRST.replace('8.0);}', '1.5);}').replace('4.0*$2','0.375*$2'))
        a,b=Q(co[0]-128,8),Q(co[1]-128,16);da,db=Q(co[2]-128,32),Q(co[3]-128,64)
        want=tuple(sum(int(max(Q(0),v+i*d)*sc) for i in range(32)) for v,d,sc in [(a,da,Q(3,2)),(b,db,Q(3,8))])
        self.assertEqual(struct.unpack_from('<QQ',self.compare(ex,blob(co))[-1]),want)
    def test_shared_read_only_velocity_or_acceleration(self):
        co=[145,135,190,120,110,235]
        for src in (FIRST.replace('$2=$2+$4;','$2=$2+$3;'),SECOND.replace('$4=$4+$6;','$4=$4+$5;')):
            self.assertIsNotNone(self.compare(self.exes(src),blob(co))[-1])
    def test_checked_cast_and_early_effect_order(self):
        s=FIRST.replace('d(x2($20,0)-128)/8.0','x16($20,0)').replace('$9<32{','$9<32{!$9;')
        e=self.exes(s,False)
        for bits in [0x7ff0000000000000,0x7fefffffffffffff]:
            x=self.compare(e,struct.pack('<Qqq',bits,0,0),rc=70)
            self.assertIn(b'float to integer out of range',x[2]);self.assertIsNone(x[-1]);self.assertTrue(x[1])
        for bits in [0x7ff800000000005a,1,0x8000000000000000]:
            self.assertIsNotNone(self.compare(e,struct.pack('<Qqq',bits,0,0))[-1])
    def modes(self):
        src=self.d/'csr.c';so=self.d/'csr.so'
        src.write_text(r"""#include <xmmintrin.h>
#include <stdlib.h>
#include <unistd.h>
__attribute__((constructor)) static void set(void){_mm_setcsr((unsigned)strtoul(getenv("NRMX"),0,0));}
__attribute__((destructor)) static void read_flags(void){
    unsigned x=_mm_getcsr()&63; const char *digits="0123456789abcdef";char msg[]="NR_FLAGS=00\n";
    msg[9]=digits[x/16];msg[10]=digits[x%16];write(2,msg,sizeof(msg)-1);
}""")
        self.assertEqual(run('cc','-O2','-shared','-fPIC',src,'-o',so).returncode,0)
        return lambda x:{**os.environ,'LD_PRELOAD':str(so),'NRMX':str(x)}
    @unittest.skipUnless(shutil.which('cc'),'needs preload C tool')
    def test_masked_precision_flags_and_ieee_modes(self):
        env=self.modes();e=self.exes(SECOND)
        for rounding in (0,0x2000,0x4000,0x6000):
            for denorm in (0,0x8040):
                for seed,flag in [([129,129,128,128,128,128],0x20),([127,127,128,128,128,128],0)]:
                    x=self.compare(e,blob(seed),env=env(0x1f80|rounding|denorm|0x04))
                    self.assertIn(('NR_FLAGS=%02x'%(flag|0x04)).encode(),x[2])
    @unittest.skipUnless(shutil.which('cc'),'needs preload C tool')
    def test_unmasked_precision_preserves_scalar_trap_order_and_clean_path(self):
        env=self.modes();e=self.exes(FIRST)
        self.compare(e,blob([129,129,128,128,128,128]),rc=-8,env=env(0x0f80))
        self.assertIsNotNone(self.compare(e,blob([160,160,128,128,128,128]),env=env(0x0f80))[-1])
        self.assertIsNotNone(self.compare(e,blob([129,129,128,128,128,128]),env=env(0x1f00))[-1])
    @unittest.skipUnless(shutil.which('cc'),'needs preload C tool')
    def test_signed_zero_exit_state(self):
        e=self.exes(FIRST);env=self.modes()
        z=self.compare(e,blob([128]*6),env=env(0x1f80|0x2000))[-1]
        # Zero-producing integer casts are +0; the first update can cancel
        # exactly under directed rounding. Keep the raw sign, not a rederived zero.
        self.assertEqual(len(z),56)
        n=self.compare(e,blob([136,136,127,127,128,128]),env=env(0x1f80|0x2000))[-1]
        self.assertEqual(struct.unpack_from('<2Q',n,16),(1<<63,1<<63))
        self.assertEqual(struct.unpack_from('<Q',n,48),(32,))
if __name__=='__main__':unittest.main()
