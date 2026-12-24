#!/usr/bin/env python3
"""Pin one CPU, time complete strict f64 minibatch training updates; verify every output after every run."""
import argparse,hashlib,json,os,platform,statistics,subprocess,sys,tempfile
from pathlib import Path
from oracle import results,check_gradient
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];PARENT='aa8a59b851775496740ba8eb37887356d4ac7961'
def sha(b):return hashlib.sha256(b).hexdigest()
def run(*a,env=None):return subprocess.run(list(map(str,a)),env=env,check=True,capture_output=True,timeout=90)
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--cpu',type=int,required=True);p.add_argument('--rounds',type=int,default=24);p.add_argument('--sizes',type=int,nargs='+',default=[1,32,256]);p.add_argument('--reverse',action='store_true');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 if not 3<=a.rounds<=100 or not all(0<n<=4096 for n in a.sizes):p.error('rounds 3..100, batch sizes 1..4096')
 os.sched_setaffinity(0,{a.cpu});cpp=os.getenv('CXX','c++');rs=os.getenv('RUSTC','rustc');cc=os.getenv('CC','cc')
 cf=['-std=c++17','-O3','-march=x86-64','-ffp-contract=off'];rf=['--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1']
 stages=['clear_grad','forward','residual_and_loss','hidden_backprop','parameter_grad','sgd']
 out=dict(parent=PARENT,cpu=a.cpu,model=next(s.split(':')[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),platform=platform.platform(),rounds=a.rounds,reverse=a.reverse,cpp=run(cpp,'--version').stdout.decode().splitlines()[0],rust=run(rs,'-V').stdout.decode().strip(),flags={'cpp':cf,'rust':rf},stages=stages,finite_differences=check_gradient(),batches={})
 with tempfile.TemporaryDirectory() as td:
  d=Path(td);keys=['old','new','cpp','rust','cpp_tile8','rust_tile8'];source=HERE/'train.nr'
  for name,tree,extra in [('old',a.baseline,[]),('new',ROOT,[]),('off',ROOT,['--no-array-streams'])]:run(sys.executable,tree/'niral.py','build',source,'-O3',*extra,'-o',d/name)
  assert (d/'old').read_bytes()==(d/'off').read_bytes();counts=json.loads(run(sys.executable,ROOT/'niral.py','opt-report',source).stdout)['counts'];assert counts['checked_f64_stream_loops']>=4
  for name in keys[2:]:
   if name.startswith('cpp'):run(cpp,*cf,*(['-DTILE=8'] if 'tile' in name else []),HERE/'reference.cpp','-o',d/name)
   else:run(rs,*rf,*(['--cfg','tiled'] if 'tile' in name else []),HERE/'reference.rs','-o',d/name)
  run(cc,'-O2','-shared','-fPIC',HERE.parent/'parallel-input'/'phase_clock.c','-ldl','-o',d/'clock.so')
  env=dict(os.environ,LD_PRELOAD=str(d/'clock.so'));out['binaries']={k:sha((d/k).read_bytes()) for k in keys};out['opt_report']=counts
  ip=[d/x for x in ('features','targets','parameters')];op=[d/x for x in ('updated','gradient','loss','prediction')]
  for n in a.sizes:
   ins,want,ls=results(n)
   for f,v in zip(ip,ins):f.write_bytes(v)
   def once(k):
    for f in op:f.unlink(missing_ok=True)
    proc=run(d/k,*ip,*op,env=env)
    for f,v in zip(op,want):
     got=f.read_bytes()
     if got!=v:raise ValueError((n,k,f.name,len(got),len(v),next((i for i,(x,y) in enumerate(zip(got,v)) if x!=y),None)))
    marks=next(s.split() for s in proc.stderr.splitlines() if s.startswith(b'NIRAL-INPUT '));assert marks[1]==b'7'
    t=list(map(int,marks[2:]));return [b-a for a,b in zip(t,t[1:])]
   for k in keys:once(k)
   rows=[]
   for j in range(a.rounds):
    order=keys[j%len(keys):]+keys[:j%len(keys)];order=order[::-1] if (j//len(keys))%2^a.reverse else order
    rows.append({k:once(k) for k in order})
   med={k:statistics.median(sum(r[k]) for r in rows)/1e3 for k in keys};paired=statistics.median(sum(r['old'])/sum(r['new']) for r in rows)
   phases={k:[statistics.median(r[k][j] for r in rows)/1e3 for j in range(6)] for k in keys}
   out['batches'][str(n)]={'loss_history':ls,'input_sha256':list(map(sha,ins)),'output_sha256':list(map(sha,want)),'median_us':med,'paired_old_over_new':paired,'wins':sum(sum(r['new'])<sum(r['old']) for r in rows),'phase_us':phases,'raw_ns':rows};print(n,med,paired,phases['old'],phases['new'],ls,flush=True)
 a.output.write_text(json.dumps(out,indent=1)+'\n')
if __name__=='__main__':main()
