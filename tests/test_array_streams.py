"""Source/optimized differential tests for checked contiguous binary64 kernels."""
import json,os,platform,random,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
R=Path(__file__).resolve().parents[1];CLI=R/'niral.py';OFF='--no-array-streams'
A='x16($0,$7+$4*8)';B='x16($1,$8+$4*8)';O='$9+$4*8'
def blob(v):return struct.pack('<%dd'%len(v),*v)
def bits(v):return struct.pack('<%dQ'%len(v),*v)
def source(expr=None,offset=O,updates='$4=$4+1;',extra=''):
 return '''@1(iiii)i{
 $4:=x7($3,0);$5:=x7($3,8);$6:=x16($3,16);
 $7:=x7($3,24);$8:=x7($3,32);$9:=x7($3,40);$10:=x7($3,48);$11:=x7($3,56);
 ~$4<$5{x17($2,OFF,EXPR);EXTRA INCS}
 x8($3,64,$4);x8($3,72,$11);^0;
 }
 @0()i{$0:=x5(x11(1));$1:=x5(x11(2));$2:=x5(x11(3));$3:=x5(x11(4));$4:=x7($3,48);
 ?$4==1{$0=$2;}?$4==2{$1=$2;}?$4==3{$0=$2;$1=$2;}
 ?$4==4{x4($0);}?$4==5{x4($1);}?$4==6{x4($2);}
 @1($0,$1,$2,$3);?$4!=6{x6(x11(5),$2);}x6(x11(6),$3);^0;}'''.replace('OFF',offset).replace('EXPR',expr or (A+'+$6*'+B)).replace('EXTRA',extra).replace('INCS',updates)
@unittest.skipUnless(sys.platform=='linux' and platform.machine() in ('x86_64','amd64'),'Linux x86-64')
class Streams(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name);self.src=self.d/'case.nr';self.es=[self.d/k for k in ('fast','slow','o0')]
 def cli(self,*cmd):return subprocess.run([sys.executable,CLI,*map(str,cmd)],capture_output=True,check=True,timeout=30).stdout
 def build(self,*args,fill=False,**kw):
  self.src.write_text(source(*args,**kw));cnt=json.loads(self.cli('opt-report',self.src))['counts'];self.assertGreater(cnt.get('checked_f64_fill_loops' if fill else 'checked_f64_stream_loops',0),0)
  for e,f in zip(self.es,[['-O3'],['-O3',OFF],['-O0']]):self.cli('build',self.src,*f,'-o',e)
 def case(self,a,b,out,n=10,i=0,scale=1.5,oa=0,ob=0,od=0,mode=0,cursor=0,env=None):
  ps=[self.d/k for k in ('a','b','y','cfg','result','after')];cfg=struct.pack('<qqd7q',i,n,scale,oa,ob,od,mode,cursor,0,0)
  for p,data in zip(ps,[a,b,out,cfg]):p.write_bytes(data)
  rs=[]
  for exe in self.es:
   for p in ps[-2:]:p.unlink(missing_ok=True)
   r=subprocess.run([exe,*ps],capture_output=True,timeout=4,env=env)
   rs.append((r.returncode,r.stdout,r.stderr,*[p.read_bytes() if p.exists() else b'' for p in ps[-2:]]))
  self.assertEqual(rs[0],rs[1]);self.assertEqual(rs[0],rs[2]);return rs[0]
 def test_lengths_unaligned_and_live_inductions(self):
  self.build();a=[(i-.25) for i in range(31)];b=[-.75*i for i in range(31)];out=b'P'+b'z'*248
  for n in range(22):
   i=1 if n%2 else 0
   rc,_,_,y,cfg=self.case(b'12'+blob(a),b'a'+blob(b),out,n,i,oa=2,ob=1,od=1)
   exp=bytearray(out)
   for j in range(i,n):exp[1+8*j:1+8*(j+1)]=blob([a[j]+1.5*b[j]])
   self.assertEqual(rc,0);self.assertEqual(y,exp);self.assertEqual(struct.unpack_from('<q',cfg,64)[0],max(i,n))
  self.build(expr=A.replace('$4*8','$11')+'+$6*'+B.replace('$4*8','$11'),offset='$9+$11',updates='$4=$4+2;$11=$11+8;')
  for n in range(1,18):
   rc,_,_,_,cfg=self.case(blob(a),blob(b),out,n,1,cursor=3)
   count=(n-1+1)//2;self.assertEqual(rc,0);self.assertEqual(struct.unpack_from('<2q',cfg,64),(1+count*2,3+count*8))
 def test_identical_disjoint_and_shifted_aliases(self):
  self.build();v=blob([i*1.5-4 for i in range(64)])
  for mode in (1,2,3):
   for a,b,c in ((0,0,0),(0,16,8),(4,7,3),(0,0,160),(160,168,0),(16,8,0),(0,0,1)):
    self.assertEqual(self.case(v,v,v,17,oa=a,ob=b,od=c,mode=mode)[0],0)
 def test_invalid_bounds_and_trap_order(self):
  self.build();v=blob([1.]*24)
  for mode in (4,5,6):
   self.assertEqual(self.case(v,v,v,0,mode=mode)[0],0)
   self.assertNotEqual(self.case(v,v,v,10,mode=mode)[0],0)
  for kw in [dict(oa=-1),dict(n=25),dict(n=24,od=1),dict(oa=(1<<63)-1),dict(n=(1<<63)-1),dict(i=-1,n=1)]:
   r=self.case(v,v,v,**kw);self.assertNotEqual(r[0],0);self.assertIn(b'buffer',r[2])
  # A row with wrapped arithmetic that becomes a legal offset.
  self.build(expr=A.replace('$7+$4*8','($7+$7)+$4*8')+'+$6*'+B)
  self.assertEqual(self.case(v,v,v,18,oa=-(1<<63))[0],0)
 def test_fill_bits_unaligned_empty_short_and_liveouts(self):
  self.build(expr='$6',fill=True);v=bytes(370)
  for n in (0,1,7,15,16,17,29,32):
   for raw in (0x8000000000000000,0x7ff8000000123456,0x7ff0000000000042):
    seed=bits([raw]);val=struct.unpack('<d',seed)[0]
    rc,_,_,y,cfg=self.case(v,v,v,n=n,od=1,scale=val)
    self.assertEqual(rc,0);self.assertEqual(y,v[:1]+seed*n+v[1+8*n:]);self.assertEqual(struct.unpack_from('<q',cfg,64)[0],n)
  self.assertNotEqual(self.case(v,v,v,47,od=1)[0],0);self.assertEqual(self.case(v,v,v,0,mode=6)[0],0)
 def test_ieee_bits_and_operand_order(self):
  q=0x7ff8000000000000;inf=0x7ff0000000000000
  a=[q|11,q|17,inf|33,1,0,1<<63,inf,(1<<63)|inf]*3;b=[q|223,1,inf|94,0x8000000000000000,0,1,0,inf]*3
  for expr in (A+'+$6*'+B,B+'-'+A,'s('+A+')/('+B+'+0.5)','('+A+'*'+B+')-('+B+'*'+A+')'):
   self.build(expr=expr);self.assertEqual(self.case(bits(a),bits(b),bytes(8*len(a)),n=23)[0],0)
 @unittest.skipUnless(shutil.which('cc'),'requires FP hook')
 def test_rounding_sticky_and_unmasked_first_exception(self):
  self.build(expr='('+A+'*'+B+')/'+A)
  c=self.d/'f.c';so=self.d/'f.so'
  c.write_text("""
#define _GNU_SOURCE
#include <fenv.h>
#include <signal.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <xmmintrin.h>
static void sig(int n,siginfo_t*i,void*p){_exit(i->si_code==FPE_FLTINV?87:88);}
__attribute__((constructor))static void begin(void){int m=atoi(getenv("STREAM_ENV"));if(m==9){struct sigaction s={0};s.sa_sigaction=sig;s.sa_flags=SA_SIGINFO;sigaction(SIGFPE,&s,0);feenableexcept(FE_INVALID|FE_OVERFLOW);}else{int mods[]={FE_TONEAREST,FE_DOWNWARD,FE_UPWARD,FE_TOWARDZERO};fesetround(mods[m%4]);feraiseexcept(FE_DIVBYZERO);if(m>=4)_mm_setcsr(_mm_getcsr()|0x8040);}}
__attribute__((destructor))static void end(void){fprintf(stderr,"%x",_mm_getcsr());}
""");subprocess.run(['cc','-O2','-shared','-fPIC',c,'-lm','-o',so],check=True)
  for mode in range(8):
   a=blob([.333333333,1.1,1.e-300,1.e100,-11.]*4);b=blob([1.9,1.7,1.e-32,1.e-5,-.33]*4)
   self.assertEqual(self.case(a,b,b,19,env=dict(os.environ,LD_PRELOAD=str(so),STREAM_ENV=str(mode)))[0],0)
  # lane zero: valid multiplication then invalid division. Lane one: overflow
  # during multiplication. Packed execution would report the wrong first trap.
  a=blob([0.,1.7e308]+[1.]*8);b=blob([1.,4.]+[1.]*8)
  self.assertEqual(self.case(a,b,b,n=10,env=dict(os.environ,LD_PRELOAD=str(so),STREAM_ENV='9'))[0],87)
 def test_reject_unsupported_modes_effects_and_strides(self):
  for kw in [dict(extra='!$4;'),dict(offset='$9+$4*4'),dict(expr='x16($0,x7($1,$4*8))')]:
   self.src.write_text(source(**kw));self.assertFalse(json.loads(self.cli('opt-report',self.src))['counts'].get('checked_f64_stream_loops'))
  self.src.write_text(source());packed=self.d/'case.nb';self.cli('pack',self.src,'-o',packed)
  for src,ex in zip([self.src,packed],self.es):self.cli('build',src,'-O3','-o',ex)
  self.assertEqual(self.es[0].read_bytes(),self.es[1].read_bytes())
  for flag in ([OFF],['-O2'],['-Os'],['--no-packed-doubles'],['--no-hoist-buffer-ranges'],['--no-inline-buffers']):
   self.assertFalse(json.loads(self.cli('opt-report',self.src,*flag))['counts'].get('checked_f64_stream_loops'))
 def test_network_step_four_updates_all_parameters(self):
  base=R/'benchmarks/training-step';sys.path.insert(0,str(base))
  try:from oracle import results,check_gradient
  finally:sys.path.pop(0)
  self.assertEqual(len(check_gradient()),12);iv,ov,losses=results(3)
  self.assertLess(losses[-1],losses[0]);self.cli('build',base/'train.nr','-O3','-o',self.es[0])
  files=[self.d/f'v{k}' for k in range(7)]
  for p,v in zip(files,iv):p.write_bytes(v)
  subprocess.run([self.es[0],*files],check=True,capture_output=True)
  self.assertEqual([p.read_bytes() for p in files[3:]],ov)
