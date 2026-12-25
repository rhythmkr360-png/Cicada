"""Checked scalar/packed parity, raw binary64, fenv, sharing, and dispatch."""
import json, os, platform, random, shutil, struct, subprocess, sys, tempfile, unittest
from pathlib import Path
from test_parallel_records import sample
ROOT=Path(__file__).resolve().parents[1];CLI=ROOT/'cicada.py';FLAG='--vector-chains'
FILTER=ROOT/'benchmarks/vector-chains/response.cicada'
SRC=""":names
@1:eval(n:i,data:i,out:i)i{
 p:=v4(x16(data,0),x16(data,8),x16(data,16),x16(data,24));
 k:=v4(x16(data,32),x16(data,40),x16(data,48),x16(data,56));
 den:=v4(x16(data,64),x16(data,72),x16(data,80),x16(data,88));
 for j in n{
   z:=0.125*d(j%7);
   p=((p*k+v4(z))/den)*v4(1.0,2.0,0.5,-1.0);
 }
 x17(out,0,p.x);x17(out,8,p.y);x17(out,16,p.z);x17(out,24,p.w);^0;
}
@0(){a:=x5(x11(1));b0:=x0(32);eval(x7(a,96),a,b0);x6(x11(2),b0);^0;}
"""
HOOK=r"""
#define _GNU_SOURCE
#include <xmmintrin.h>
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>
static void trap(int sig,siginfo_t *info,void *ctx){
 (void)sig;(void)ctx;char p[]="trap=00\n";const char *d="0123456789abcdef";
 unsigned code=(unsigned)info->si_code;p[5]=d[(code>>4)&15];p[6]=d[code&15];
 write(2,p,sizeof(p)-1);_exit(100+(code&31));
}
__attribute__((constructor)) static void init(void){
 struct sigaction sa={0};sa.sa_sigaction=trap;sa.sa_flags=SA_SIGINFO;sigaction(SIGFPE,&sa,0);
 _mm_setcsr((unsigned)strtoul(getenv("VC_MXCSR"),0,0));
}
__attribute__((destructor)) static void flags(void){
 unsigned c=_mm_getcsr()&63;char p[]="flags=00\n";const char *d="0123456789abcdef";
 p[6]=d[c>>4];p[7]=d[c&15];write(2,p,sizeof(p)-1);
}
"""
def run(*args,env=None):return subprocess.run(list(map(str,args)),env=env,capture_output=True,timeout=30)
def bits(v):return struct.unpack('<Q',struct.pack('<d',v))[0]
@unittest.skipUnless(sys.platform=='linux' and platform.machine().lower() in ('x86_64','amd64'),'Linux x64 direct backend')
class VectorChains(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name);self.src=self.d/'a.cicada'
    def cli(self,*args):
        r=run(sys.executable,CLI,*args);self.assertEqual(r.returncode,0,r.stderr);return r.stdout
    def build(self,src,*,extra=(),triple=False):
        self.src.write_text(src)
        modes=[('off',()),('on',(FLAG,))]
        if triple:modes+=[('both',(FLAG,'--machine-value-dce','--machine-spill-allocation'))]
        self.ex=[]
        for name,flags in modes:
            ex=self.d/name;self.cli('build',self.src,'-O3',*extra,*flags,'-o',ex);self.ex.append(ex)
        return json.loads(self.cli('opt-report',self.src,'-O3',*extra,FLAG))['counts']
    def check(self,words,n,env=None):
        data=self.d/'data';out=self.d/'out'
        data.write_bytes(struct.pack('<12Qq',*words,n))
        results=[]
        for ex in self.ex:
            out.unlink(missing_ok=True);r=run(ex,data,out,env=env)
            results.append((r.returncode,r.stdout,r.stderr,out.read_bytes() if out.exists() else None))
        for value in results[1:]:self.assertEqual(value,results[0])
        return results[0]
    def test_opt_in_source_packed_and_binary64(self):
        r=self.build(SRC,triple=True);self.assertGreater(r.get('vector_chain_loops',0),0,r)
        self.assertNotEqual(self.ex[0].read_bytes(),self.ex[1].read_bytes())
        nb=self.d/'a.nb';self.cli('pack',self.src,'-o',nb);packed=self.d/'packed';self.cli('build',nb,'-O3',FLAG,'-o',packed)
        self.assertEqual(packed.read_bytes(),self.ex[1].read_bytes())
        rng=random.Random(33571);words=[rng.getrandbits(64) for _ in range(12)]
        for n in (-2,0):self.assertEqual(self.check(words,n)[3],struct.pack('<4Q',*words[:4]))
        for _ in range(60):self.assertEqual(self.check([rng.getrandbits(64) for _ in range(12)],rng.randrange(1,12))[0],0)
    @unittest.skipUnless(shutil.which('cc'),'test LD_PRELOAD fixture needs cc')
    def test_masked_flags_rounding_and_first_unmasked_exception(self):
        self.assertGreater(self.build(SRC,triple=True).get('vector_chain_resident_pairs',0),0)
        c=self.d/'mx.c';c.write_text(HOOK);so=self.d/'mx.so';q=run('cc','-shared','-fPIC','-O2',c,'-o',so)
        self.assertEqual(q.returncode,0,q.stderr)
        env=lambda csr:{**os.environ,'LD_PRELOAD':str(so),'VC_MXCSR':str(csr)}
        h=1<<63;I=0x7ff0000000000000;q=I|1<<51
        cases=[[0,h,1,2,q|13,h|q|37,I|9,h|I|17,0,1,h|1,bits(2.)],
               [bits(.2),bits(.37),bits(-1.5),bits(2.3),bits(3.1),bits(1.9),bits(2.7),bits(.35),bits(.4),bits(.7),bits(5.1),bits(.03)],
               [q|45,h|q|57,q|245,I|27,q|64,q|96,h|q|194,q|1,bits(1.),q|77,h|q|18,q],
               [0x0010000000000000,h|1,0x7fefffffffffffff,1,1,bits(1.),bits(2.),bits(1.),bits(1.),bits(1.),0,h]]
        for rnd in (0,0x2000,0x4000,0x6000):
            for mode in (0,0x40,0x8000,0x8040):
                for row in cases:
                    rc,_,err,raw=self.check(row,3,env(0x1f80|rnd|mode|4));self.assertEqual(rc,0);self.assertIn(b'flags=',err);self.assertEqual(len(raw),32)
        # First scalar operation with an unmasked exception wins; the
        # SIGFPE si_code is part of the comparison, not just its exit code.
        for row,csr in [(cases[0],0x1f00),(cases[1],0x0f80)]:
            rc,_,err,raw=self.check(row,3,env(csr));self.assertGreaterEqual(rc,101);self.assertIn(b'trap=',err);self.assertIsNone(raw)
        self.assertEqual(self.check(cases[0],0,env(0))[3],struct.pack('<4Q',*cases[0][:4]))
        # If a two-lane calculation incorrectly ran in an unmasked environment,
        # SIMD exception priority could be different from the ordered scalar
        # instructions. Place inexact multiplication in lane 0 and invalid
        # multiplication in lane 1 with both unmasked, then place divide by
        # zero in lane 0 *after* lane 1's invalid multiply.
        row=[bits(.1),0,bits(1.),bits(1.),bits(.1),I,bits(1.),bits(1.),0,bits(1.),bits(1.),bits(1.)]
        rc,_,err,raw=self.check(row,2,env(0x0f00));self.assertEqual((rc,err,raw),(106,b'trap=06\n',None))
        row[0]=row[4]=bits(1.)
        rc,_,err,raw=self.check(row,2,env(0x1d00));self.assertEqual((rc,err,raw),(107,b'trap=07\n',None))
        early=SRC.replace(' for j in n{',' failure:=x16(out,40);!failure;for j in n{')
        self.build(early);self.assertEqual(self.check(row,2,env(0x1d00))[0],70)
        late=SRC.replace('x17(out,0,p.x);','x17(out,40,p.x);')
        self.build(late);self.assertEqual(self.check(row,2,env(0x1d00))[0],107)

    def test_bounds_order_and_detected_parallel_dispatch(self):
        code=SRC.replace('x17(out,0,p.x);','x17(out,32,p.x);')
        self.build(code);r=self.check([bits(1.)]*12,5);self.assertEqual(r[0],70);self.assertIsNone(r[3])
        # Same backing buffer is both input and output; all input reads must
        # precede the writes. The entire 104-byte result is compared.
        self.build(SRC.replace('b0:=x0(32)','b0:=a'),triple=True)
        raw=self.check([bits((j+1)*.125) for j in range(12)],8)[3];self.assertEqual(len(raw),104)

        r=self.build(sample(),extra=('--batch-workers','4','--batch-min-records','1'))
        self.assertGreater(r['parallel_record_functions'],0);self.assertFalse(any(k.startswith('vector_chain') for k in r))
        self.assertEqual(self.ex[0].read_bytes(),self.ex[1].read_bytes())
    def test_target_and_optimization_gates(self):
        self.src.write_text(FILTER.read_text())
        for opts in [('-O0',),('-O1',),('-O2',),('-Os',),('--target','windows-x64')]:
            self.assertEqual(self.cli('opt-report',self.src,*opts),self.cli('opt-report',self.src,*opts,FLAG))
        for opts in [('--machine-value-dce',),('--machine-spill-allocation',),('--machine-spill-allocation','--machine-value-dce')]:
            # Machine alias information is only word-sized. Decline the new
            # pass rather than letting word-level rewrites touch packed state.
            self.assertEqual(self.cli('opt-report',self.src,*opts),self.cli('opt-report',self.src,*opts,FLAG))
            for dst,extra in [('m',()),('mv',(FLAG,))]:
                self.cli('build',self.src,*opts,*extra,'-o',self.d/dst)
            self.assertEqual((self.d/'m').read_bytes(),(self.d/'mv').read_bytes())
        q=run(sys.executable,CLI,'build',self.src,'--backend','c',FLAG,'-o',self.d/'bad')
        self.assertNotEqual(q.returncode,0);self.assertIn(b'direct native',q.stderr)
    def test_mutable_cross_lane_order_and_checked_buffer_barrier(self):
        # An in-place second scalar lane must read the *new* first lane,
        # not the value it had at block entry. Checked loads may trap; no
        # region may combine arithmetic on opposite sides of that barrier.
        src=""":names
@0(){h:=x5(x11(1));v:=x16(h,0);w:=x16(h,8);
 a:=v*0.5;b0:=w*0.25;a=(a+0.1)*2.0;b0=(b0+a)*3.0;
 z:=x16(h,16);a=(a+z)*0.35;b0=(b0+a)*0.95;!a,b0;^0;}
"""
        self.build(src)
        for row in ((1.2,2.4,4.8),(-0.0,3.,-2.),(5.,12.)):
            data=self.d/'m';data.write_bytes(struct.pack('<'+'d'*len(row),*row))
            q=[run(e,data) for e in self.ex];self.assertEqual((q[0].returncode,q[0].stdout,q[0].stderr),(q[1].returncode,q[1].stdout,q[1].stderr))
            self.assertEqual(q[0].returncode,0 if len(row)==3 else 70)
