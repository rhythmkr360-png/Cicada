"""IEEE-bit, fault-order, live-out and CLI coverage for checked two-stream folds."""
import json,os,platform,random,runpy,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];CLI=ROOT/'niral.py';OFF='--no-ordered-dots'
BODY='$6=$6+x16($0,$4)*x16($1,$5);$2=$2+1;$4=$4+8;$5=$5+8;'
def prog(body=BODY):
    return '@1(iiiiiid)d{~$2<$3{'+body+'}!$2;!$4;!$5;^$6;}'+"""
    @0()i{$0:=x5(x11(1));$1:=x5(x11(2));$2:=x5(x11(3));$3:=x7($2,40);
    ?$3==1{$1=$0;}?$3==2{x4($0);}?$3==3{x4($1);}?$3==4{$0=0;$1=0;}
    $4:=@1($0,$1,x7($2,0),x7($2,8),x7($2,16),x7($2,24),x16($2,32));
    x17($2,0,$4);x6(x11(4),$2);^0;}"""
def ds(vals):return struct.pack('<%dd'%len(vals),*vals)
def us(vals):return struct.pack('<%dQ'%len(vals),*vals)

@unittest.skipUnless(sys.platform=='linux' and platform.machine() in ('x86_64','amd64'),'Linux x86-64')
class OrderedDots(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'p.nr';self.exe=[self.d/x for x in ('new','off','O0')]
    def cli(self,*a):
        r=subprocess.run([sys.executable,str(CLI),*map(str,a)],capture_output=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stderr);return r.stdout
    def build(self,body=BODY):
        self.src.write_text(prog(body))
        for x,args in zip(self.exe,[['-O3'],['-O3',OFF],['-O0']]):self.cli('build',self.src,*args,'-o',x)
        c=json.loads(self.cli('opt-report',self.src))['counts']
        self.assertEqual(c.get('ordered_dot_loops'),1,c)
    def run_case(self,a,b,i,n,u,v,seed=0.,mode=0,*,env=None,result=None,indices=None,err=None,rc=0):
        cfg=struct.pack('<qqqqdq',i,n,u,v,seed,mode)
        x,w,p,o=[self.d/k for k in ('x','w','p','o')]
        x.write_bytes(a);w.write_bytes(b);p.write_bytes(cfg)
        results=[]
        for exe in self.exe:
            o.unlink(missing_ok=True);r=subprocess.run([exe,x,w,p,o],capture_output=True,timeout=4,env=env)
            results.append((r.returncode,r.stdout,r.stderr,o.read_bytes()[:8] if o.exists() else None))
        self.assertEqual(results[0],results[1]);self.assertEqual(results[0],results[2])
        code,stdout,stderr,y=results[0]
        if err:self.assertNotEqual(code,0);self.assertIn(err,stderr)
        else:self.assertEqual(code,rc,(stdout,stderr))
        if result is not None:self.assertEqual(y,ds([result]))
        if indices is not None:self.assertEqual(stdout,''.join(f'{q}\n' for q in indices).encode())
        return results[0]
    def test_all_tails_and_unaligned_starts(self):
        self.build();rng=random.Random(1907)
        for n in list(range(19))+[31,65,137]:
            av=[rng.randint(-128,128)/8 for _ in range(n)];bv=[rng.randint(-128,128)/16 for _ in range(n)]
            u=n%8;v=(n*3+1)%8
            self.run_case(b'x'*u+ds(av),b'y'*v+ds(bv),3,n+3,u,v,0.125,
                          result=0.125+sum(a*b for a,b in zip(av,bv)),indices=[3+n,u+n*8,v+n*8])
    def test_subtract_alias_and_live_out(self):
        self.build(BODY.replace('$6+x16','$6-x16'))
        v=[2.,-3.,.125,17.,-0.,-8.,-2.,.25,4.]
        self.run_case(ds(v),b'',0,len(v)-1,0,8,4.,1,result=4.-sum(a*b for a,b in zip(v,v[1:])),
                      indices=[len(v)-1,(len(v)-1)*8,len(v)*8])
    def test_rounded_sum_not_reassociated_or_fused(self):
        self.build()
        # Left-to-right order and separate product rounding are both observable.
        self.run_case(ds([1e16,1.,-1e16,1.]),ds([1.]*4),0,4,0,0,result=1.)
        self.run_case(ds([(1+2**-27)]),ds([(1-2**-27)]),0,1,0,0,-1.,result=0.)
        self.run_case(ds([-0.]*9),ds([1.]*9),0,9,0,0,-0.,result=-0.)
    def test_wrap_ranges_invalid_handles_and_first_fault(self):
        self.build();a=ds([.5,2.,5.,8.])
        for mode in (2,3,4):self.run_case(a,a,6,6,-1,(1<<63)-1,3.,mode,result=3.,indices=[6,-1,(1<<63)-1])
        # A failed speculative second probe must not preempt a bad first read.
        self.run_case(a,a,0,3,-1,0,mode=3,err=b'buffer access out of bounds')
        self.run_case(a,a,0,3,0,-1,mode=2,err=b'invalid buffer handle')
        for offset in (-1,(1<<63)-1,-(1<<63),8):
            self.run_case(a,a,0,4,offset,0,err=b'buffer access out of bounds')
        self.run_case(a,a[:-1],0,4,0,0,err=b'buffer access out of bounds')
        self.run_case(a,a,-2,1,0,0,result=29.25,indices=[1,24,24])
        self.run_case(a,a,0,1<<62,0,0,err=b'buffer access out of bounds')
    def test_byte_and_separate_counters(self):
        # Controlling variable advances two elements of control space, the final
        # odd limit is not itself the post-loop value. Both addresses still step 8.
        self.build(BODY.replace('$2=$2+1','$2=$2+2'))
        self.run_case(ds([2.,-1.,3.]),ds([4.,3.,2.]),2,7,0,0,result=11.,indices=[8,24,24])
        # Modular affine formula: twice the changing cursor minus itself, plus
        # a potentially wrapping invariant (same handle permitted).
        self.build(BODY.replace('x16($0,$4)','x16($0,2*$4-$4)'))
        self.run_case(ds([2.,-1.,3.]),ds([4.,3.,2.]),0,3,0,0,result=11.)
    def test_special_values_and_payloads(self):
        self.build();Q=1<<51;I=0x7ff0000000000000;S=1<<63
        words=[0,1,(1<<52)-1,(1<<52),0x3ff0000000000000,I-1,I,I|53,I|Q|51]
        vals=words+[S|v for v in words]
        rng=random.Random(64013)
        for lhs in vals:
            rhs=vals.copy();rng.shuffle(rhs)
            self.run_case(us([lhs]*len(rhs)),us(rhs),0,len(rhs),0,0)
        for m in (1,2,3,4,8,13):
            for _ in range(4):
                self.run_case(us([rng.getrandbits(64) for _ in range(m)]),us([rng.getrandbits(64) for _ in range(m)]),0,m,0,0)
    def test_rejections_and_packed_entry(self):
        for body in (BODY.replace('$4+8','$4+4'),BODY.replace('$4+8','$4+$5'),BODY.replace('$6+x16','$6/x16'),
                     BODY.replace('$4)*x16','$4+$2)*x16'),BODY.replace('$4)*x16','$4*$2)*x16'),
                     BODY.replace('$4)*x16','$4+x7($0,0))*x16'),BODY.replace('$6=$6','!$2;$6=$6'),
                     BODY.replace('$2=$2+1','$1=$1+1;$2=$2+1')):
            self.src.write_text(prog(body))
            self.assertFalse(json.loads(self.cli('opt-report',self.src))['counts'].get('ordered_dot_loops'),body)
        self.src.write_text(prog());nb=self.d/'p.nb';self.cli('pack',self.src,'-o',nb)
        for ext,exe in zip([self.src,nb],self.exe):self.cli('build',ext,'-O3','-o',exe)
        self.assertEqual(self.exe[0].read_bytes(),self.exe[1].read_bytes())
        for flag in ['-Os','-O0','-O1','-O2',OFF,'--no-hoist-buffer-ranges','--no-inline-buffers']:
            self.assertFalse(json.loads(self.cli('opt-report',self.src,flag))['counts'].get('ordered_dot_loops'),flag)
    def test_benchmark_forward_pass_matches_integer_oracle(self):
        folder=ROOT/'benchmarks/neural-inference';source=folder/'dense.nr'
        fixture=runpy.run_path(str(folder/'bench.py'))['data']
        for exe,flags in zip(self.exe[:2],([], [OFF])):
            self.cli('build',source,'-O3',*flags,'-o',exe)
        self.assertEqual(json.loads(self.cli('opt-report',source))['counts']['ordered_dot_loops'],2)
        x,w,out=[self.d/k for k in ('x','w','out')]
        for n in (1,64):
            data,params,want=fixture(n);x.write_bytes(data);w.write_bytes(params)
            for exe in self.exe[:2]:
                out.unlink(missing_ok=True)
                subprocess.run([exe,x,w,out],check=True,capture_output=True,timeout=5)
                self.assertEqual(out.read_bytes(),want)
    @unittest.skipUnless(shutil.which('cc'),'requires test-only FP environment hook')
    def test_rounding_modes_and_unmasked_first_exception(self):
        self.build();src=self.d/'setup.c';so=self.d/'setup.so'
        src.write_text(r'''
#define _GNU_SOURCE
#include <fenv.h>
#include <stdlib.h>
#include <signal.h>
#include <unistd.h>
static void trap(int sig,siginfo_t *info,void *p){_exit(info->si_code==FPE_FLTOVF?87:88);}
__attribute__((constructor))static void init(void){
 const char *v=getenv("NR_DOT_FP");if(!v)return;
 if(*v=='x'){struct sigaction s={0};s.sa_sigaction=trap;s.sa_flags=SA_SIGINFO;sigaction(SIGFPE,&s,0);feenableexcept(FE_OVERFLOW|FE_INVALID);}
 else fesetround(*v=='d'?FE_DOWNWARD:*v=='u'?FE_UPWARD:*v=='z'?FE_TOWARDZERO:FE_TONEAREST);
}''')
        subprocess.run(['cc','-O2','-fPIC','-shared',src,'-lm','-o',so],check=True)
        x=ds([1e16,2**-52,.2,-1.,1.5,-1e16,.3]);y=ds([1.,.75,-3.,.2,.5,1.,.3])
        for m in 'nduz':
            self.run_case(x,y,0,7,0,0,env=dict(os.environ,LD_PRELOAD=str(so),NR_DOT_FP=m))
        env=dict(os.environ,LD_PRELOAD=str(so),NR_DOT_FP='x')
        # First iteration overflows before the next iteration's invalid op;
        # also before a later partial word forces the guarded version to bail out.
        for second in (ds([4.,0.,0.,0.]),ds([4.])):
            self.run_case(ds([1.7e308,float('inf'),1.,1.]),second,0,4,0,0,env=env,rc=87)
