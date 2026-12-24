#!/usr/bin/env python3
"""Four strict steps of 1-D heat diffusion, 131,072 interior cells, integer oracle."""
import argparse,hashlib,json,os,random,statistics,struct,subprocess,sys,tempfile
from pathlib import Path
from oracle import blob
from bench import sha,run
H=Path(__file__).resolve().parent;R=H.parents[1]
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--cpus',type=int,nargs='+',required=True);p.add_argument('--rounds',type=int,default=24);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 rng=random.Random(413443);raw=[0]+[rng.randrange(-128,129) for _ in range(131072)]+[0];src=blob([v/16 for v in raw]);num=raw
 for _ in range(4):num=[0]+[l+6*m+r for l,m,r in zip(num,num[1:],num[2:])]+[0]
 oracle=blob([x/(16*8**4) for x in num]);rec={'interior_cells':131072,'sweeps':4,'seed':413443,'input_sha256':sha(src),'output_sha256':sha(oracle),'results':{}}
 with tempfile.TemporaryDirectory() as td:
  d=Path(td);ip=d/'input';ip.write_bytes(src);out=d/'output';file=H/'diffusion.nr'
  for k,tree,opts in [('old',a.baseline,[]),('new',R,[]),('off',R,['--no-array-streams'])]:run(sys.executable,tree/'niral.py','build',file,'-O3',*opts,'-o',d/k)
  assert (d/'old').read_bytes()==(d/'off').read_bytes()
  run('cc','-O2','-fPIC','-shared',H.parent/'parallel-input/phase_clock.c','-ldl','-o',d/'clock.so');env=dict(os.environ,LD_PRELOAD=str(d/'clock.so'))
  rec['binaries']={k:sha((d/k).read_bytes()) for k in ('old','new')}
  def measure(k):
   out.unlink(missing_ok=True);x=run(d/k,ip,out,env=env);assert out.read_bytes()==oracle
   s=x.stderr.split();assert s[:2]==[b'NIRAL-INPUT',b'2'];return int(s[3])-int(s[2])
  for c in a.cpus:
   os.sched_setaffinity(0,{c});rows=[]
   for k in ['old','new']:measure(k)
   for j in range(a.rounds):rows.append({k:measure(k) for k in (['old','new'] if (j+a.cpus.index(c))%2==0 else ['new','old'])})
   rec['results'][c]={'raw_ns':rows,'median_us':{k:statistics.median(r[k] for r in rows)/1e3 for k in ('old','new')},'median_paired_speedup':statistics.median(r['old']/r['new'] for r in rows)}
   print(c,rec['results'][c]['median_us'],rec['results'][c]['median_paired_speedup'])
 a.output.write_text(json.dumps(rec,indent=1)+'\n')
if __name__=='__main__':main()
