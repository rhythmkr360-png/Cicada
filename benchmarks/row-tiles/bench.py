#!/usr/bin/env python3
"""Compare corresponding strict scalar and four- and eight-row schedules, one CPU at a time."""
import argparse,json,os,platform,random,runpy,statistics,subprocess,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[1]
OLD=HERE.parent/'neural-inference'
tools=runpy.run_path(str(OLD/'bench.py'));run=tools['run'];binary=tools['binary'];sha=tools['sha']
def matrix(n):
    r=random.Random(10409);k,m=97,77
    x=[r.randrange(-512,512) for _ in range(n*k)]
    w=[r.randrange(-512,512) for _ in range(m*k)]
    y=[sum(x[q*k+i]*w[j*k+i] for i in range(k))/4096 for q in range(n) for j in range(m)]
    return binary([v/64 for v in x]),binary([v/64 for v in w]),binary(y)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline',type=Path,required=True);ap.add_argument('--cpu',type=int,required=True)
    ap.add_argument('--rounds',type=int,default=32);ap.add_argument('--reverse',action='store_true')
    ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
    if not 4<=a.rounds<=100:ap.error('rounds must be 4..100')
    os.sched_setaffinity(0,{a.cpu})
    rs=os.environ.get('RUSTC','rustc');cpp=os.environ.get('CXX','c++')
    cflags=['-O3','-std=c++17','-march=x86-64','-ffp-contract=off']
    rflags=['--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1']
    rec=dict(parent='fb6df9a7ab4341dc352185331c89694479c87eec',cpu=a.cpu,rounds=a.rounds,reverse=a.reverse,
      platform=platform.platform(),processor=next(s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),
      flags={'cpp':cflags,'rust':rflags},cpp=run(cpp,'--version').stdout.decode().splitlines()[0],
      rust=run(rs,'-V').stdout.decode().strip(),method='One warmed forward/matrix pass, no BLAS, three warmups, process startup, allocation, weight loading and writing excluded. Interleaved eight builds, every output compared to exact independent integer oracle.',benchmarks={})
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);clock=d/'clock.so'
        run(os.environ.get('CC','cc'),'-O2','-fPIC','-shared',HERE.parent/'parallel-input/phase_clock.c','-ldl','-o',clock)
        env=dict(os.environ,LD_PRELOAD=str(clock))
        keys=['old','new','cpp','rust','cpp_tile4','rust_tile4','cpp_tile8','rust_tile8']
        ex={k:d/k for k in keys}
        for wide in [False,True]:
            source=HERE/'matrix.nr' if wide else OLD/'dense.nr'
            for key,co,flags in [('old',a.baseline,[]),('new',ROOT,[]),('off',ROOT,['--no-row-tiles'])]:
                run(sys.executable,co/'niral.py','build',source,'-O3',*flags,'-o',d/key)
            assert (d/'off').read_bytes()==ex['old'].read_bytes()
            counts=json.loads(run(sys.executable,ROOT/'niral.py','opt-report',source).stdout)['counts']
            assert counts.get('independent_dot_row_loops',0)>=1,counts
            for tile in [0,4,8]:
                suffix=('_tile'+str(tile)) if tile else ''
                run(cpp,*cflags,'-DTILED='+str(int(tile)),'-DMATRIX='+str(int(wide)),HERE/'reference.cpp','-o',ex['cpp'+suffix])
                opts=(['--cfg','matrix'] if wide else [])+(['--cfg','tiled'] if tile else [])+(['--cfg','tile8'] if tile==8 else [])
                run(rs,*rflags,*opts,HERE/'reference.rs','-o',ex['rust'+suffix])
            for n in ([83] if wide else [1,64]):
                x,w,y=(matrix if wide else tools['data'])(n);inp,wt,out=[d/k for k in ('x','w','y')]
                inp.write_bytes(x);wt.write_bytes(w)
                def measure(k):
                    out.unlink(missing_ok=True);r=run(ex[k],inp,wt,out,env=env)
                    assert not r.stdout and out.read_bytes()==y,(n,k,'wrong output')
                    line=[s.split() for s in r.stderr.splitlines() if s.startswith(b'NIRAL-INPUT ')][0]
                    assert line[1]==b'2';t=int(line[3])-int(line[2]);assert t>0;return t
                for k in keys:measure(k)
                raw=[]
                for i in range(a.rounds):
                    order=keys[i%len(keys):]+keys[:i%len(keys)]
                    if bool((i//len(keys))%2)^a.reverse:order=order[::-1]
                    raw.append({k:measure(k) for k in order})
                ratio=[v['old']/v['new'] for v in raw];med={k:statistics.median(v[k] for v in raw)/1000 for k in keys}
                tag='matrix83x97x77' if wide else 'dense'+str(n)
                rec['benchmarks'][tag]=dict(outputs=len(y)//8,oracle_sha256=sha(y),input_sha256=sha(x),
                    weights_sha256=sha(w),exe_hashes={k:sha(b.read_bytes()) for k,b in ex.items()},
                    raw_ns=raw,median_us=med,median_paired_speedup=statistics.median(ratio),new_wins=sum(v>1 for v in ratio))
                print(tag,med,statistics.median(ratio),flush=True)
    a.output.write_text(json.dumps(rec,indent=2)+'\n')
if __name__=='__main__':main()
