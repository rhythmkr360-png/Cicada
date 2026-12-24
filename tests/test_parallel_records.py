"""Check range admission, borrowed storage, actual native workers and per-job arithmetic state."""
import json,os,platform,runpy,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; NN=ROOT/'benchmarks/neural-inference'; H=ROOT/'benchmarks/parallel-inference'
def db(a):return struct.pack('<%dd'%len(a),*a)
def sample(extra='',dst='($4*8+$5)*8'):
 return '''
@1(iiii)i{
 $4:=0;~$4<$3{
  $5:=0;~$5<8{
   $6:=0.0;$7:=0;~$7<4{
    $6=$6+x16($0,($4*4+$7)*8)*x16($1,($5*4+$7)*8);$7=$7+1;
   }x17($2,DEST,$6);$5=$5+1;
  }EXTRA $4=$4+1;
 }^37;
}
@0()i{
 $0:=x5(x11(1));$1:=x5(x11(2));$2:=x5(x11(3));$3:=x5(x11(4));$4:=x7($3,0);$5:=x7($3,8);
 ?$5==1{$2=$0;}?$5==2{$2=$1;}?$5==3{$1=$0;}
 ?$5==4{x4($0);}?$5==5{x4($1);}?$5==6{x4($2);}
 $6:=x0(0);$7:=0;~$7<4{x12($6);$8:=@1($0,$1,$2,$4);?$8!=37{^2;}x12($2);$7=$7+1;}
 ^0;
}'''.replace('DEST',dst).replace('EXTRA',extra)

@unittest.skipUnless(sys.platform=='linux' and platform.machine() in ('x86_64','amd64'),'Linux/x86-64')
class ParallelRecords(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name);self.src=self.d/'code.nr'
  self.ser=self.d/'serial';self.par=self.d/'parallel'
 def cli(self,*v):
  return subprocess.run([sys.executable,ROOT/'niral.py',*map(str,v)],capture_output=True,timeout=15)
 def good(self,*v):
  p=self.cli(*v);self.assertEqual(p.returncode,0,p.stderr);return p.stdout
 def build(self,src):
  self.src.write_text(src);self.good('build',self.src,'-O3','-o',self.ser)
  self.good('build',self.src,'-O3','--batch-workers','4','--batch-min-records','1','-o',self.par)
  self.assertEqual(json.loads(self.good('opt-report',self.src,'--batch-workers','4'))['counts']['parallel_record_functions'],1)
 def hook(self):
  if not shutil.which('cc'):self.skipTest('test-only C observer unavailable')
  lib=self.d/'observe.so';subprocess.run(['cc','-shared','-fPIC','-O2',H/'test_hooks.c','-ldl','-pthread','-o',lib],check=True)
  return {'LD_PRELOAD':str(lib)}
 def case(self,x,w,y,n,mode=0,env=None):
  paths=[self.d/name for name in ['x','w','y','cfg']]
  for p,v in zip(paths,(x,w,y,struct.pack('<qq',n,mode))):p.write_bytes(v)
  def call(e):
   p=subprocess.run([e,*paths],capture_output=True,env=dict(os.environ,**(env or {})),timeout=6)
   lines=p.stderr.splitlines();team=next((list(map(int,l.split()[1:])) for l in lines if l.startswith(b'TEAM ')),None)
   return (p.returncode,p.stdout,[l for l in lines if not l.startswith(b'TEAM ')]),team
  a,sa=call(self.ser);b,sb=call(self.par);self.assertEqual(a,b)
  return a,sb
 def test_modes_flags_daZ_ftZ_across_reused_team(self):
  self.build(sample());env=self.hook()|{'NIRAL_TEST_FENV':'1'}
  # Only the first chunk encounters subnormal, non-exact or overflow.
  x=db([1.7e308,0.1,5e-324,2.718281828]+[1.,0.,0.,0.]*15)
  w=db([3.33333333333333,-7.2,0.1,2.3]*8)
  (rc,y,flags),team=self.case(x,w,bytes(1029),16,env=env)
  self.assertEqual(rc,0);self.assertEqual(len(flags),4);self.assertEqual(team,[3,3,3])
  self.assertTrue(all(int(l.split()[1],16)&8 for l in flags));self.assertTrue(all(int(l.split()[1],16)&4 for l in flags))
  self.assertEqual(len(y),4*1029);self.assertNotEqual(y[:1029],y[1029:2058])
 def test_submitting_caller_live_float_registers(self):
  code=sample().replace('$6:=x0(0);$7:=0;~$7<4{', '$6:=x0(0);$9:=x16($0,0);$10:=x16($0,8);$11:=x16($0,16);$12:=x16($0,24);$7:=0;~$7<4{').replace('?$8!=37{^2;}','?$8!=37{^2;}?$9+$10+$11+$12!=21.0{^3;}')
  self.build(code);env=self.hook()|{'NIRAL_TEST_CLOBBER_XMM':'1'}
  (rc,y,_),team=self.case(db([2.,4.,6.,9.]*16),db([1.]*32),bytes(1024),16,env=env)
  self.assertEqual((rc,y),(0,db([21.]*(16*8))*4));self.assertEqual(team,[3,3,3])
 def test_unmasked_first_exception_after_warm_team(self):
  self.build(sample());env=self.hook()|{'NIRAL_TEST_FENV':'1','NIRAL_TEST_TRAP':'1'}
  x=db([1.7e308,1.,1.,1.]+[0.,1.,1.,1.]*15);w=db([4.,0.,1.,1.]+[float('inf'),1.,1.,1.]*7)
  self.assertEqual(self.case(x,w,bytes(1024),16,env=env)[0][0],87)
 def test_partial_provision_odd_and_small_ranges(self):
  self.build(sample());env=self.hook()
  for n in (0,1,3,17,19):
   xs=[i%11-4 for i in range(n*4)];ws=[i%7-3 for i in range(32)]
   y=db([sum(xs[i*4+k]*ws[j*4+k] for k in range(4)) for i in range(n) for j in range(8)])+b'TAIL'
   for lim in (0,1,3):
    (rc,out,_),team=self.case(db(xs),db(ws),bytes(n*64)+b'TAIL',n,env=env|{'NIRAL_TEST_MAX_HELPERS':str(lim)})
    self.assertEqual((rc,out),(0,y*4));self.assertEqual(team[1:],[min(lim,max(0,n-1))]*2)
 def test_dynamic_pool_tiles_do_not_drop_or_overlap_output_slabs(self):
  # Non-idempotent in-place accumulation: duplicate or missing work alters the payload.
  code=sample().replace('$6:=0.0;', '$6:=x16($2,($4*8+$5)*8);')
  self.build(code);env=self.hook();n=4101  # >1024 records per participant: use atomic tile queue
  xs=[(i*7)%29+1 for i in range(n*4)];ws=[i%3+1 for i in range(32)]
  per=[sum(xs[i*4+k]*ws[j*4+k] for k in range(4)) for i in range(n) for j in range(8)]
  expect=b''.join(db([r*v for v in per]) for r in range(1,5))
  (rc,y,_),team=self.case(db(xs),db(ws),bytes(n*64),n,env=env)
  self.assertEqual((rc,y,team),(0,expect,[3,3,3]))
 def test_adaptive_cold_and_reused_worker_counts(self):
  env=self.hook();src=(H/'records.nr').read_text();single=src[:src.index(' $6:=0;~$6<3')]+src[src.index(' x12($5);@1'):]
  def count(calls,n):
   self.src.write_text(single if calls==1 else src)
   self.good('build',self.src,'-O3','--batch-workers','8','-o',self.par)
   inp,w,out=[self.d/f for f in ['x','w','y']]
   inp.write_bytes(bytes(n*1024));w.write_bytes(bytes(70208))
   p=subprocess.run([self.par,inp,w,out],capture_output=True,check=True,timeout=5,env=dict(os.environ,**env))
   self.assertEqual(out.read_bytes(),bytes(n*64));return list(map(int,p.stderr.split()[1:]))
  self.assertEqual(count(4,16),[0,0,0]);self.assertEqual(count(1,64),[0,0,0]);self.assertEqual(count(4,64),[1,1,1]);self.assertEqual(count(1,1024),[7,7,7])
 def test_borrowed_alias_prefix_errors_and_empty(self):
  self.build(sample());env=self.hook();n=8;data=db([i%7-2 for i in range(72)])
  for mode in (0,1,2,3):
   res,team=self.case(data,data,data,n,mode,env)
   self.assertEqual(res[0],0);self.assertEqual(team[1],0 if mode in (1,2) else 3)
  for mode in (4,5,6):
   # Writing output to stdout may itself fail when mode=6, after the empty loop.
   res,team=self.case(data,data,data,0,mode,env);self.assertEqual(team[1],0)
  for xx,ww,yy,nn,md in [(data[:-321],data[:1],data,n,5),(data,data,bytes(511),n,0),(data,data,data,(1<<63)-1,0),(data,data,data,8,4),(data,data,data,-2,0)]:
   res,team=self.case(xx,ww,yy,nn,md,env);self.assertEqual(team[1],0)
 def test_reject_unknown_effects_or_overlap_and_optin_only(self):
  good=sample()
  for code in [sample('!$4;'),sample(dst='($4*7+$5)*8'),sample(dst='$5*8'),good.replace('($4*4+$7)*8','x7($2,0)+$7*8'),good.replace('^37;','^$4;'),(NN/'dense.nr').read_text()]:
   self.src.write_text(code)
   self.assertFalse(json.loads(self.good('opt-report',self.src,'--batch-workers','4'))['counts'].get('parallel_record_functions'))
   self.good('build',self.src,'-O3','-o',self.ser);self.good('build',self.src,'-O3','--batch-workers','4','-o',self.par)
   self.assertEqual(self.ser.read_bytes(),self.par.read_bytes())
  self.src.write_text(good);self.good('build',self.src,'-O3','-o',self.ser);self.good('build',self.src,'-O3','--batch-workers','1','-o',self.par)
  self.assertEqual(self.ser.read_bytes(),self.par.read_bytes())
  for flags in [['--batch-workers','0'],['--batch-workers','65'],['--batch-min-records','-1'],['--batch-workers','4','-O2'],['--batch-workers','4','--backend','c']]:
   self.assertNotEqual(self.cli('build',self.src,*flags,'-o',self.par).returncode,0)
 def test_dense_neural_and_matrix_packed(self):
  for src,n,data in [(H/'records.nr',16,runpy.run_path(str(NN/'bench.py'))['data']),(ROOT/'benchmarks/row-tiles/matrix.nr',17,runpy.run_path(str(ROOT/'benchmarks/row-tiles/bench.py'))['matrix'])]:
   self.build(src.read_text());nb=self.d/'file.nb';self.good('pack',self.src,'-o',nb)
   pack=self.d/'packed';self.good('build',nb,'--batch-workers','4','--batch-min-records','1','-O3','-o',pack)
   self.assertEqual(pack.read_bytes(),self.par.read_bytes())
   x,w,y=data(n);inp,wt,out=[self.d/name for name in ('x','w','y')]
   inp.write_bytes(x);wt.write_bytes(w);subprocess.run([pack,inp,wt,out],capture_output=True,check=True,timeout=4)
   self.assertEqual(out.read_bytes(),y)
