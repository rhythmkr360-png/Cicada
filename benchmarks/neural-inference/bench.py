#!/usr/bin/env python3
"""Reproduce strict f64 dense-network CPU inference timings (no libraries or training)."""
import argparse,hashlib,json,os,platform,random,statistics,struct,subprocess,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[1]
PARENT='eb8280be6faaae2453252c42be8a88da82ca8279'
def run(*args,env=None):
    return subprocess.run([str(a) for a in args],capture_output=True,check=True,env=env,timeout=90)
def sha(x):return hashlib.sha256(x).hexdigest()
def binary(v):return struct.pack('<%dd'%len(v),*v)
def data(n):
    rng=random.Random(36307)
    def integers(k):return [rng.randrange(-15,16) for _ in range(k)]
    w1,w2,b1,b2=[integers(k) for k in (8192,512,64,8)]
    x=integers(n*128);outputs=[]
    for start in range(0,n*128,128):
        row=x[start:start+128]
        h=[max(0,bias+sum(i*w for i,w in zip(row,w1[j*128:(j+1)*128]))) for j,bias in enumerate(b1)]
        outputs.extend((bias+sum(i*w for i,w in zip(h,w2[j*64:(j+1)*64])))/16384 for j,bias in enumerate(b2))
    return (binary([v/16 for v in x]),binary([v/32 for v in w1+w2]+[v/512 for v in b1]+[v/16384 for v in b2]),binary(outputs))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',required=True,type=Path,help='untouched parent compiler checkout')
    p.add_argument('--cpu',type=int,required=True);p.add_argument('--rounds',type=int,default=24)
    p.add_argument('--reverse',action='store_true');p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if not 4<=a.rounds<=100:p.error('rounds 4..100')
    os.sched_setaffinity(0,{a.cpu});rs=os.environ.get('RUSTC','rustc');cpp=os.environ.get('CXX','c++')
    cflags=['-std=c++17','-O3','-march=x86-64','-ffp-contract=off']
    rflags=['--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1']
    record=dict(parent=PARENT,platform=platform.platform(),cpu=a.cpu,
      processor=next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),
      flags={'cpp':cflags,'rust':rflags},rust=run(rs,'-V').stdout.decode().strip(),cpp=run(cpp,'--version').stdout.decode().splitlines()[0],
      dimensions=[128,64,8],rounds=a.rounds,method='single pinned core, three unmeasured in-process passes, two fflush(NULL) monotonic timestamps around fourth pass; loading, allocation and file output excluded',
      benchmarks={})
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);ks=['old','new','cpp','rust'];ex={k:d/k for k in ks}
        src=HERE/'dense.nr'
        for k,cli,opts in [('old',a.baseline/'niral.py',[]),('new',ROOT/'niral.py',[]),('off',ROOT/'niral.py',['--no-ordered-dots'])]:
            run(sys.executable,cli,'build',src,'-O3',*opts,'-o',d/k)
        assert (d/'off').read_bytes()==ex['old'].read_bytes(),'ablation differs from prior compiler'
        assert json.loads(run(sys.executable,ROOT/'niral.py','opt-report',src).stdout)['counts']['ordered_dot_loops']==2
        run(cpp,*cflags,HERE/'reference.cpp','-o',ex['cpp'])
        run(rs,*rflags,HERE/'reference.rs','-o',ex['rust'])
        run(os.environ.get('CC','cc'),'-fPIC','-shared','-O2',HERE.parent/'parallel-input'/'phase_clock.c','-ldl','-o',d/'clock.so')
        env=dict(os.environ,LD_PRELOAD=str(d/'clock.so'));record['binaries_sha256']={k:sha(v.read_bytes()) for k,v in ex.items()}
        for n in (1,64):
            x,w,y=data(n);inp,weights,out=[d/k for k in ('x','w','y')]
            inp.write_bytes(x);weights.write_bytes(w)
            def measure(k):
                out.unlink(missing_ok=True);res=run(ex[k],inp,weights,out,env=env)
                assert res.stdout==b'' and out.read_bytes()==y,(n,k,'output mismatch')
                marker=[i for i in res.stderr.splitlines() if i.startswith(b'NIRAL-INPUT ')][0].split()
                assert marker[1]==b'2';dt=int(marker[3])-int(marker[2]);assert dt>0
                return dt
            for k in ks:measure(k)
            rows=[]
            for i in range(a.rounds):
                order=ks[i%4:]+ks[:i%4]
                if (i//4)%2 ^ a.reverse:order=order[::-1]
                rows.append({k:measure(k) for k in order})
            ratios=[r['old']/r['new'] for r in rows]
            rec={'input_sha256':sha(x),'weights_sha256':sha(w),'output_sha256':sha(y),'outputs':8*n,
                 'raw_ns':rows,'median_us':{k:statistics.median(r[k] for r in rows)/1000 for k in ks},
                 'median_paired_speedup':statistics.median(ratios),'new_wins':sum(r>1 for r in ratios)}
            record['benchmarks'][str(n)]=rec;print(n,rec['median_us'],rec['median_paired_speedup'],flush=True)
    a.output.write_text(json.dumps(record,indent=2)+'\n')
if __name__=='__main__':main()
