#!/usr/bin/env python3
"""Coarse crossover pilot: persistent isolated Niral processes; NOT compiler threading."""
import json,os,runpy,subprocess as sp,sys,tempfile,time,random,statistics as st,hashlib
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[1];N=H.parent/'neural-inference'
def main():
 t=runpy.run_path(str(N/'bench.py'));rounds=12;cpus=sorted(os.sched_getaffinity(0))[:8]
 assert len(cpus)>=8
 with tempfile.TemporaryDirectory() as tmp:
  d=Path(tmp);exe=d/'shard';shim=d/'gate.so';src=d/'s.nr'
  code=(N/'dense.nr').read_text()
  a=code.index(' $6:=0;~$6<3');b=code.index('x6(x11(3),$4)',a)
  src.write_text(code[:a]+f' $6:=0;~$6<{rounds+1}{{x12($5);@1($0,$1,$2,$4,$3);x12($5);$6=$6+1;}}'+code[b:])
  sp.run([sys.executable,str(R/'niral.py'),'build',src,'-O3','-o',exe],check=True)
  sp.run(['cc','-O2','-shared','-fPIC',str(H/'shard_clock.c'),'-o',shim],check=True)
  rec={'kind':'process pilot, not native threading','rounds':rounds,'cpus':cpus,'cases':{}}
  for n in (1,16,64,256,1024):
   x,w,y=t['data'](n);wp=d/'weights';wp.write_bytes(w);cases={}
   for k in (1,2,4,8):
    # No empty forks for a smaller batch, still report actual worker count.
    ns=min(k,n);parts=[]
    for i in range(ns):
     a=n*i//ns;b=n*(i+1)//ns;xp=d/f'x{i}';yp=d/f'y{i}';xp.write_bytes(x[a*1024:b*1024]);parts.append((xp,yp))
    s=time.perf_counter_ns();ps=[sp.Popen(['taskset','-c',str(cpus[i]),exe,xp,wp,yp],stdin=sp.PIPE,stdout=sp.PIPE,
     env=dict(os.environ,LD_PRELOAD=str(shim)),bufsize=0) for i,(xp,yp) in enumerate(parts)]
    assert all(p.stdout.read(1)==b'\0' for p in ps);ready=time.perf_counter_ns();ts=[]
    for j in range(rounds+1):
     a=time.perf_counter_ns()
     for p in ps:p.stdin.write(b'\0')
     for p in ps:assert p.stdout.read(1)==b'\0'
     ts.append(time.perf_counter_ns()-a)
    assert all(p.wait()==0 for p in ps);end=time.perf_counter_ns()
    assert b''.join(yp.read_bytes() for _,yp in parts)==y
    cases[k]={'actual':ns,'startup_ns':ready-s,'cold_ns':ts[0],'warm_ns':ts[1:],'whole_ns':end-s,'median_warm_us':st.median(ts[1:])/1000}
   print(n,{k:round(v['median_warm_us'],1) for k,v in cases.items()},flush=True);rec['cases'][n]=cases
  Path(sys.argv[1]).write_text(json.dumps(rec,indent=2)+'\n')
if __name__=='__main__':main()
