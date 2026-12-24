"""A literal may be reloaded across a straight-line inline, not a live local."""
import os, platform, random, shutil, struct, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import native_x64, niral

METRIC='scheduled_literal_inline_pairs'
SIMPLE='@1(d)d=$0+$0 @0()i{$0:=0;$1:=0.0;~$0<3{$1=96.0-@1(d($0));$0=$0+1;}^i($1);}'

def generated(source, enabled, opt='3', **kwargs):
    fs=niral.Parser(source).program()
    niral.Checker(fs).check()
    report={}
    image=native_x64.generate(fs,opt=opt,report=report,schedule_float_inlines=enabled,**kwargs)
    return image,report

def run(*args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=35,env=env)

class SchedulingShape(unittest.TestCase):
    def test_opt_in_scope_and_disable_switch(self):
        for opts in [dict(target='linux-x64',opt=o) for o in ('0','1','2','s')]+[dict(target='windows-x64')]:
            a,counts=generated(SIMPLE,True,**opts)
            self.assertEqual(a,generated(SIMPLE,False,**opts)[0]);self.assertFalse(counts.get(METRIC))
        scalar='@1(d)d=$0+$0 @2(d)d=2.0-@1($0+3.0) @0()i=i(@2(4.0))'
        opts=dict(target='linux-x64',freestanding=True)
        self.assertEqual(generated(scalar,True,**opts)[0],generated(scalar,False,**opts)[0])
        a,counts=generated(SIMPLE,True,target='linux-x64')
        self.assertEqual(counts.get(METRIC),1);self.assertNotEqual(a,generated(SIMPLE,False,target='linux-x64')[0])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.nr';p.write_text(SIMPLE)
            pr=run(sys.executable,ROOT/'niral.py','build',p,'--backend','c','--no-schedule-float-inlines','-o',Path(d)/'a')
            self.assertEqual(pr.returncode,2);self.assertIn(b'direct native backend only',pr.stderr)

    def test_no_delay_for_variable_or_multi_exit_inline(self):
        for src in ['@1(d)d=$0+$0 @0()i{$0:=d(x10());!i($0-@1(d(x10())));^0;}',
                    '@1(d)d{?$0<1.0{^7.0;}^$0;} @0()i{!i(4.0-@1(d(x10())));^0;}']:
            a,r=generated(src,True,target='linux-x64')
            self.assertFalse(r.get(METRIC));self.assertEqual(a,generated(src,False,target='linux-x64')[0])

@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64'),'native Linux x64')
class SchedulingExecution(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def pair(self,src):
        exes=[]
        for on in (False,True):
            b,r=generated(src,on);exe=self.d/('new' if on else 'old');exe.write_bytes(b);exe.chmod(0o755)
            self.assertEqual(bool(r.get(METRIC)),on,src);exes.append(exe)
        return exes
    def test_binding_effects_nested_return_and_trap_order(self):
        helper='@4(i)d{!$0;^d($0);} @7(dd)d=$0*$0+$1*$1 '
        for src,stdout,ret in [
            (helper+'@0()i{!i(99.0-@7(@4(3),@4(5)));^0;}',b'3\n5\n65\n',0),
            (helper+'@0()i{$0:=x0(0);!i(99.0-@7(@4(3),x16($0,0)));!91;^0;}',b'3\n',70)
        ]:
            ans=[run(exe) for exe in self.pair(src)]
            self.assertEqual((ans[0].returncode,ans[0].stdout,ans[0].stderr),(ans[1].returncode,ans[1].stdout,ans[1].stderr))
            self.assertEqual((ans[1].returncode,ans[1].stdout),(ret,stdout))
    def raw(self):
        # Exercise noncommutative operators and ordered/unordered predicates.
        exprs=['2.0'+op+'@1(x16($0,$2))' for op in ('+','-','*','/')]
        exprs+=['d(2.0'+op+'@1(x16($0,$2)))' for op in ('<','>','<=','>=','==','!=')]
        ops=''.join('x17($1,$2*10+'+str(k*8)+','+e+');' for k,e in enumerate(exprs))
        src='@1(d)d=$0+$0 @0()i{$0:=x5(x11(1));$1:=x0(x1($0)*10);$2:=0;~$2<x1($0){'+ops+'$2=$2+8;}x6(x11(2),$1);^0;}'
        exes=self.pair(src)
        vals=[0,1,2,(1<<52)-1,1<<52,0x3ff0000000000000,0x4000000000000000,
              0x7fefffffffffffff,0x7ff0000000000000,0x7ff8000000123456,0x7ff0000000271828]
        vals+= [x|(1<<63) for x in vals]
        rng=random.Random(8897);vals += [(e<<52)|rng.getrandbits(52) for e in range(0,2048,3)]
        inp=self.d/'in';inp.write_bytes(struct.pack('<%dQ'%len(vals),*vals))
        return exes,inp,vals
    def compare_raw(self,exes,inp,env=None):
        bodies=[]
        for i,exe in enumerate(exes):
            out=self.d/f'out{i}';p=run(exe,inp,out,env=env);self.assertEqual((p.returncode,p.stderr),(0,b''));bodies.append(out.read_bytes())
        self.assertEqual(*bodies);self.assertEqual(len(bodies[0]),len(inp.read_bytes())*10)
        return list(struct.iter_unpack('<10Q',bodies[1]))
    def test_ieee_outputs_and_predicates_bit_for_bit(self):
        exes,inp,vals=self.raw();rows=self.compare_raw(exes,inp)
        def f(x):return struct.unpack('<d',struct.pack('<Q',x))[0]
        def w(x):return struct.unpack('<Q',struct.pack('<d',x))[0]
        for orig,row in zip(vals,rows):
            x=f(orig);rhs=x+x
            preds=(2<rhs,2>rhs,2<=rhs,2>=rhs,2==rhs,2!=rhs)
            self.assertEqual(row[4:],tuple(w(float(y)) for y in preds))
        self.assertEqual(rows[5][:4],(w(4.),w(0.),w(4.),w(1.)))
        self.assertEqual((rows[0][3],rows[11][3]),(0x7ff0000000000000,0xfff0000000000000))
    @unittest.skipUnless(shutil.which('cc'),'MXCSR fixture needs C')
    def test_rounding_and_ftz(self):
        exes,inp,_=self.raw();src=self.d/'round.c';shim=self.d/'round.so'
        src.write_text('#include <xmmintrin.h>\n#include <stdlib.h>\n__attribute__((constructor)) static void mode(void){ unsigned old=_mm_getcsr(); _mm_setcsr((old&~0xe000u)|(unsigned)strtoul(getenv("NIRAL_ROUND"),0,0)); }')
        p=run('cc','-O2','-fPIC','-shared',src,'-o',shim);self.assertEqual(p.returncode,0,p.stderr)
        for rounding in (0,0x2000,0x4000,0x6000):
            for ftz in (0,0x8000):
                self.compare_raw(exes,inp,{**os.environ,'LD_PRELOAD':str(shim),'NIRAL_ROUND':hex(rounding|ftz)})
    def test_dynamic_short_circuit_and_nested_destinations(self):
        src='@1(i)d{!$0;^d($0);} @3(d)d=$0*$0 @0()i{$0:=d(x10());?x10()==2&&4.0>@3(@1(1)){!17;}!i($0+(100.0-@3(1.0-@3(@1(2)))));^0;}'
        exes=self.pair(src)
        for args,want in [((),b'2\n92\n'),(('yes',),b'1\n17\n2\n93\n')]:
            for exe in exes:
                p=run(exe,*args);self.assertEqual((p.returncode,p.stdout,p.stderr),(0,want,b''))
