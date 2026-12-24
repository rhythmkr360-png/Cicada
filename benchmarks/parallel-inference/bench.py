#!/usr/bin/env python3
"""Cold dispatch, second dispatch, warm throughput and whole-process wall time."""
from pathlib import Path
import argparse,hashlib,json,os,platform,random,runpy,statistics as st,subprocess as sp,sys,tempfile,time
H=Path(__file__).resolve().parent;R=H.parents[1];NN=H.parent/'neural-inference'
T=runpy.run_path(str(NN/'bench.py'));sha=T['sha'];REPS=12
def source(text):
 if 'x6(x11(3),$2)' in text:
  a=text.index(' ~$5<3');b=text.index('x6(x11(3),$2)',a);one='@1($0,$1,$2,$3);'
  return text[:a]+' x12($4);'+one+'x12($4);'+one+'x12($4);$5=0;~$5<'+str(REPS)+'{'+one+'$5=$5+1;}x12($4);'+text[b:]
 a=text.index(' $6:=0;~$6<3');b=text.index('x6(x11(3),$4)',a)
 one='@1($0,$1,$2,$4,$3);'
 return text[:a]+' x12($5);'+one+'x12($5);'+one+'x12($5);$6:=0;~$6<'+str(REPS)+'{'+one+'$6=$6+1;}x12($5);'+text[b:]
def run(*cmd,**kw):return sp.run([str(c) for c in cmd],check=True,capture_output=True,timeout=60,**kw)
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--baseline',type=Path,required=True)
 ap.add_argument('--matrix',action='store_true');ap.add_argument('--references',action='store_true');ap.add_argument('--rounds',type=int,default=16);ap.add_argument('--reverse',action='store_true')
 ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
 if not 3<=a.rounds<=100:ap.error('rounds must be 3..100')
 topo=runpy.run_path(str(H.parent/'parallel-chunks/bench_chunks.py'))['topology']()
 cpus=sorted(os.sched_getaffinity(0));unique=[]
 for c in cpus:
  if c in topo and topo[c] not in [topo[v] for v in unique]:unique.append(c)
 if len(unique)<8:raise SystemExit('This comparison requires 8 distinct guest-visible cores')
 cores=(unique[::-1] if a.reverse else unique)[:8]
 rec={'parent':'dc60abb8f5d837696f54d8e100cc87d4f29c0974','rounds':a.rounds,'steady_reps':REPS,
      'workload':'matrix' if a.matrix else 'neural','platform':platform.platform(),'cpu':next(l.split(':')[1].strip() for l in Path('/proc/cpuinfo').read_text().splitlines() if l.startswith('model name')),
      'cores':cores,'topology':{i:topo[i] for i in cores},'units':['cold_us','second_us','steady_us_per_call','whole_process_us'],
      'method':'Exact outputs of every timed invocation. Count affinity before child exec. Whole includes launch, loading, allocations, 14 passes, output and shutdown. First two phase samples time single calls including worker creation; steady divides time for the next 12 by 12. Identical empty-stdout clock markers, no BLAS, no fast math, no GPU. Reversed repeat uses distinct ordered masks from available guest cores.',
      'binaries':{},'cases':{}}
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);wt=d/'w';inp=d/'x';out=d/'y';shim=d/'clock.so';run('cc','-O2','-fPIC','-shared',H.parent/'parallel-input/phase_clock.c','-ldl','-o',shim)
  files={}
  for kind,src in [('original',NN/'dense.nr'),('records',H/'records.nr')]:
   f=d/(kind+'.nr');f.write_text(source((H.parent/'row-tiles/matrix.nr' if a.matrix else src).read_text()));files[kind]=f
  opts={'original':(a.baseline,1,'original',[]),'serial':(R,1,'records',[])}
  for w in [2,4,8]:opts['force'+str(w)]=(R,w,'records',['--batch-workers',str(w),'--batch-min-records','1'])
  opts['auto8']=(R,8,'records',['--batch-workers','8'])
  for tag,(co,w,kind,flags) in opts.items():
   run(sys.executable,co/'niral.py','build',files[kind],'-O3',*flags,'-o',d/tag)
   report=json.loads(run(sys.executable,co/'niral.py','opt-report',files[kind],*flags).stdout)['counts']
   assert report['independent_dot_row_loops']>=(1 if a.matrix else 2) and report.get('parallel_record_functions',0)==(w>1)
   rec['binaries'][tag]={'sha256':sha((d/tag).read_bytes()),'bytes':(d/tag).stat().st_size,'flags':flags,'row_tiles':report['independent_dot_row_loops']}
  if a.references:
   cpp=os.environ.get('CXX','c++');rs=os.environ.get('RUSTC','rustc');wide=int(a.matrix)
   cf=['-O3','-std=c++17','-march=x86-64','-ffp-contract=off','-pthread','-DMATRIX='+str(wide),'-DTILED=8']
   rf=['--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1','--cfg','tiled','--cfg','tile8','--crate-type','staticlib']+(['--cfg','matrix'] if a.matrix else [])
   run(cpp,*cf,H/'strict_reference.cpp',H/'strict_host.cpp','-o',d/'cpp8')
   run(rs,*rf,H/'strict_reference.rs','-o',d/'rust.a');run(cpp,*cf,H/'strict_host.cpp',d/'rust.a','-ldl','-lm','-o',d/'rust8')
   rec['reference']={'cpp':run(cpp,'--version').stdout.decode().splitlines()[0],'rust':run(rs,'-V').stdout.decode().strip(),'cpp_flags':cf,'rust_flags':rf,'method':'Manually row-tiled Rust and C++ with the same separate persistent POSIX semaphore/threads host. Eight participants including the caller, except smaller batches. The Niral test uses its own native pool. Includes scheduler/library/guard and scratch-layout differences; this is not a pure ranking of languages.'}
   for k in ('cpp8','rust8'):
    opts[k]=(None,8,None,[]);rec['binaries'][k]={'sha256':sha((d/k).read_bytes()),'bytes':(d/k).stat().st_size}
  names=list(opts)
  for n in ([83,1024] if a.matrix else [64,1024] if a.references else [1,16,64,256,1024]):
   x,w,y=(runpy.run_path(str(H.parent/'row-tiles/bench.py'))['matrix'] if a.matrix else T['data'])(n);inp.write_bytes(x);wt.write_bytes(w)
   def take(tag):
    out.unlink(missing_ok=True);mask=cores[:opts[tag][1]];start=time.perf_counter_ns()
    v=run(d/tag,inp,wt,out,env=dict(os.environ,LD_PRELOAD=str(shim)),preexec_fn=lambda:os.sched_setaffinity(0,mask))
    wall=time.perf_counter_ns()-start;ts=v.stderr.split()
    assert not v.stdout and out.read_bytes()==y and ts[:2]==[b'NIRAL-INPUT',b'4'],(tag,n,v)
    a,b,c,e=map(int,ts[2:6]);return [(b-a)/1000,(c-b)/1000,(e-c)/1000/REPS,wall/1000]
   raw=[];rng=random.Random(442419+n+int(a.reverse))
   for j in range(a.rounds+1):
    order=names.copy();rng.shuffle(order);vals={name:take(name) for name in order}
    if j:raw.append(vals)
   sm={k:[st.median(t[k][i] for t in raw) for i in range(4)] for k in names}
   ratio={k:st.median(t['original'][2]/t[k][2] for t in raw) for k in names}
   rec['cases'][n]={'expected_sha256':sha(y),'outputs':n*(77 if a.matrix else 8),'median_us':sm,'median_paired_warm_speedup_vs_original':ratio,'raw':raw}
   print(n,'cold/steady µs', {k:(round(v[0],1),round(v[2],1)) for k,v in sm.items()},flush=True)
 a.output.write_text(json.dumps(rec,indent=1)+'\n')
if __name__=='__main__':main()
