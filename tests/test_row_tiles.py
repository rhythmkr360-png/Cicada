"""Differential tests for changing the schedule, not arithmetic, across dot-product rows."""
import json,os,platform,random,runpy,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];CLI=ROOT/'niral.py';OFF='--no-row-tiles'
A='x16($0,$6+$9*8)';B='x16($1,$7+($4*7+$9)*8)';CLAMP='?$10<0.0{$10=0.0;}'
def program(a=A,b=B,seed='x16($1,$11+$4*8)',op='+',clamp=CLAMP,extra=''):
    return """
@1(iiii)i{
 $4:=x7($3,0);$5:=x7($3,8);$6:=x7($3,16);$7:=x7($3,24);
 $8:=x7($3,32);$11:=x7($3,40);$9:=-123;$10:=-314.5;
 ~$4<$5{
  $10=SEED;$9=0;~$9<7{$10=$10 OP ATERM*BTERM;$9=$9+1;}
  CLAMP x17($2,$8+$4*8,$10);EXTRA $4=$4+1;
 }
 x8($3,56,$4);x8($3,64,$9);x17($3,72,$10);^0;
}
@0()i{$0:=x5(x11(1));$1:=x5(x11(2));$2:=x5(x11(3));$3:=x5(x11(4));$4:=x7($3,48);
 ?$4==1{$2=$0;}?$4==2{$2=$1;}?$4==3{$1=$0;}
 ?$4==4{x4($0);}?$4==5{x4($1);}?$4==6{x4($2);}
 @1($0,$1,$2,$3);x6(x11(5),$2);x6(x11(6),$3);^0;}""".replace('SEED',seed).replace('OP',op).replace('ATERM',a).replace('BTERM',b).replace('CLAMP',clamp).replace('EXTRA',extra)
def doubles(v):return struct.pack('<%dd'%len(v),*v)
def words(v):return struct.pack('<%dQ'%len(v),*v)
@unittest.skipUnless(sys.platform=='linux' and platform.machine() in ('x86_64','amd64'),'Linux x86-64')
class IndependentRows(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'a.nr';self.ex=[self.d/k for k in ('tiled','off','o0')]
    def cli(self,*argv):
        r=subprocess.run([sys.executable,CLI,*map(str,argv)],capture_output=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stderr);return r.stdout
    def build(self,**kw):
        self.src.write_text(program(**kw))
        for e,flags in zip(self.ex,[['-O3'],['-O3',OFF],['-O0']]):self.cli('build',self.src,*flags,'-o',e)
        self.assertTrue(json.loads(self.cli('opt-report',self.src))['counts'].get('independent_dot_row_loops'))
    def case(self,x,w,y,start=0,end=8,a=0,b=0,c=0,bias=448,mode=0,env=None,strict_o0=True):
        paths=[self.d/i for i in ('x','w','y','cfg','out','post')]
        cfg=struct.pack('<10q',start,end,a,b,c,bias,mode,0,0,0)
        for p,v in zip(paths,[x,w,y,cfg]):p.write_bytes(v)
        got=[]
        for e in self.ex:
            for p in paths[-2:]:p.unlink(missing_ok=True)
            r=subprocess.run([e,*paths],capture_output=True,env=env,timeout=4)
            got.append((r.returncode,r.stdout,r.stderr,*[p.read_bytes() if p.exists() else b'' for p in paths[-2:]]))
        self.assertEqual(got[0],got[1])
        if strict_o0:self.assertEqual(got[0],got[2])
        return got[0]
    def test_every_tail_liveout_unaligned_and_exact_oracle(self):
        self.build();x=[2,-3,0,4,7,-3,2];ws=[((i*11+3)%17)-6 for i in range(7*19)];bias=[j-7 for j in range(19)]
        for n in range(18):
            start=1 if n%2==0 else 0
            data=b'A'+doubles(x);wt=b'BCD'+doubles(ws+bias);out=bytes([19])+bytes([99])*8*19
            rc,_,_,y,cfg=self.case(data,wt,out,start,n,1,3,1,3+len(ws)*8)
            self.assertEqual(rc,0);res=[max(0,v+sum(a*b for a,b in zip(x,ws[i*7:(i+1)*7]))) for i,v in enumerate(bias)]
            exp=bytearray(out)
            for i in range(start,n):exp[1+8*i:1+8*(i+1)]=doubles([res[i]])
            self.assertEqual(y,bytes(exp));self.assertEqual(struct.unpack_from('<qqd',cfg,56),(max(start,n),7 if n>start else -123,res[n-1] if n>start else -314.5))
    def test_read_alias_and_output_aliases(self):
        self.build(clamp='')
        data=doubles([((i*3)%13)-4.25 for i in range(100)])
        for m in (0,1,2,3):
            self.assertEqual(self.case(data,data,data,start=1,end=10,bias=16,mode=m)[0],0)
    def test_original_first_error_and_failed_final_row(self):
        self.build()
        x=doubles([2.]*7);w=doubles([3.]*64);y=bytes(64)
        self.assertEqual(self.case(x,w,y,5,5,a=-1,bias=-1,mode=4)[0],0)
        for args in [dict(bias=-1,mode=4),dict(end=9,bias=0),dict(a=-1,mode=6),dict(c=(1<<63)-1,bias=0),dict(b=(1<<63)-2,bias=0),dict(start=-1,end=4,bias=0),dict(end=(1<<63)-1,bias=0)]:
            rc,_,err,_,_=self.case(x,w,y,**args);self.assertNotEqual(rc,0);self.assertIn(b'buffer',err)
        rc,_,err,_,_=self.case(x,w,y,mode=5,a=-1);self.assertIn(b'invalid buffer handle',err)
    def test_operand_order_payloads_signed_zero_infinities(self):
        q=0x7ff8000000000000;s=0x7ff0000000000000
        vals=[q|32,q|55,s|16,s,(1<<63)|q|11,1,1<<63,0]
        for a,b,op,seed,cl in ((A,B,'+','-0.0',CLAMP),(B,A,'-','1.0','?$10>0.0{$10=0.0;}')):
            self.build(a=a,b=b,op=op,seed=seed,clamp=cl)
            for j in range(len(vals)):
                x=words([vals[j]]*7);w=words([vals[(i+j)%len(vals)] for i in range(84)])
                self.assertEqual(self.case(x,w,bytes(96),end=11)[0],0)
    @unittest.skipUnless(shutil.which('cc'),'test-only floating point hook')
    def test_rounding_flags_and_first_unmasked_exception(self):
        self.build(seed='0.0',clamp='')
        code=self.d/'fp.c';so=self.d/'fp.so';code.write_text(r'''
#define _GNU_SOURCE
#include <fenv.h>
#include <signal.h>
#include <stdlib.h>
#include <stdio.h>
#include <unistd.h>
static void trap(int sig,siginfo_t *i,void *p){_exit(i->si_code==FPE_FLTOVF?87:88);}
__attribute__((constructor))static void set(void){const char*v=getenv("ROW_FP");if(!v)return;
 if(*v=='x'){struct sigaction s={0};s.sa_sigaction=trap;s.sa_flags=SA_SIGINFO;sigaction(SIGFPE,&s,0);feenableexcept(FE_INVALID|FE_OVERFLOW);}
 else fesetround(*v=='d'?FE_DOWNWARD:*v=='u'?FE_UPWARD:*v=='z'?FE_TOWARDZERO:FE_TONEAREST);}
__attribute__((destructor))static void get(void){fprintf(stderr,"exceptions %d\n",fetestexcept(FE_ALL_EXCEPT));}
''')
        subprocess.run(['cc','-shared','-fPIC','-O2',code,'-lm','-o',so],check=True)
        x=doubles([1.,2.,1e16,-1e16,.1,0.,1.])
        w=doubles([.99,-1.,3.25,3.25,-3.75,.1,.33]*8)
        for md in 'nduz':
            self.assertEqual(self.case(x,w,bytes(64),end=8,env=dict(os.environ,LD_PRELOAD=str(so),ROW_FP=md))[0],0)
        # Row 0's last product overflows. Row 1's FIRST product is invalid.
        # A speculative lane schedule without the MXCSR guard would signal invalid first.
        x=doubles([0.,1.,1.,1.,1.,1.,1.7e308]);w=doubles(([1.]*6+[4.])+([float('inf')]+[1.]*6)+[1.]*42)
        self.assertEqual(self.case(x,w,bytes(64),end=8,env=dict(os.environ,LD_PRELOAD=str(so),ROW_FP='x'))[0],87)
    def test_reject_effects_strides_mutable_bounds_and_modes(self):
        for kw in [dict(extra='!$4;'),dict(b=B.replace('$9)*8','$9)*4')),dict(seed='x16($1,$9*8)'),dict(a=A.replace('$9*8','x7($3,0)+$9*8'))]:
            self.src.write_text(program(**kw));self.assertFalse(json.loads(self.cli('opt-report',self.src))['counts'].get('independent_dot_row_loops'),kw)
        self.src.write_text(program());nb=self.d/'p.nb';self.cli('pack',self.src,'-o',nb)
        for s,e in zip([self.src,nb],self.ex):self.cli('build',s,'-O3','-o',e)
        self.assertEqual(self.ex[0].read_bytes(),self.ex[1].read_bytes())
        for args in [[OFF],['--no-ordered-dots'],['-O0'],['-O1'],['-O2'],['-Os'],['--no-hoist-buffer-ranges'],['--no-inline-buffers']]:
            self.assertFalse(json.loads(self.cli('opt-report',self.src,*args))['counts'].get('independent_dot_row_loops'),args)
    def test_rectangular_matrix_against_integer_oracle(self):
        folder=ROOT/'benchmarks/row-tiles';get=runpy.run_path(str(folder/'bench.py'))['matrix']
        self.cli('build',folder/'matrix.nr','-O3','-o',self.ex[0])
        for n in [0,1,5]:
            inp,wt,y=get(n);x,w,o=[self.d/t for t in ('x','w','out')];x.write_bytes(inp);w.write_bytes(wt)
            subprocess.run([self.ex[0],x,w,o],check=True,capture_output=True)
            self.assertEqual(o.read_bytes(),y)
