#!/usr/bin/env python3
"""Two ordinary programs with a constant left operand and an inlined floating helper."""
import argparse, hashlib, json, os, platform, runpy, shlex, statistics, struct, subprocess, sys, tempfile, time
from pathlib import Path
from PIL import Image

HERE=Path(__file__).resolve().parent; BM=HERE.parent; ROOT=BM.parent
V=runpy.run_path(str(BM/'volume-rays/bench_volume.py'))
OFF='--no-schedule-float-inlines'; LANGS=('previous','scheduled','cpp','rust')
FIXTURE='cd67492dc384a2516604b5b0e7432146424025832306b310336e123045900eba'
def sha(b):return hashlib.sha256(b).hexdigest()
def run(*cmd,env=None):
    return subprocess.run(list(map(str,cmd)),capture_output=True,text=True,check=True,timeout=90,env=env)
def options():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cpu',type=int,required=True);p.add_argument('--rounds',type=int,default=48)
    p.add_argument('--fixture',type=Path,required=True);p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--reverse-order',action='store_true');p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if not 8<=a.rounds<=160 or a.rounds%8:p.error('use a multiple of eight balanced rounds (8..160)')
    return a
def balanced(fn,n,reverse):
    rows=[]
    for i in range(-2,n):
        k=i%4;order=list(LANGS[k:]+LANGS[:k])
        if ((i//4)%2==1) != reverse:order.reverse()
        row={name:fn(name) for name in order}
        if i>=0:rows.append(row)
    result={}
    for field in ('compute_ms','wall_ms'):
        previous=[r['previous'][field] for r in rows]
        ratio=[r['scheduled'][field]/b for b,r in zip(previous,rows)]
        result[field]={'median':{k:statistics.median(r[k][field] for r in rows) for k in LANGS},
                       'median_paired_scheduled_over_previous':statistics.median(ratio),
                       'scheduled_faster_pairs':sum(v<1 for v in ratio)}
    return {'summary':result,'raw_rounds':rows}
def main():
    a=options();os.sched_setaffinity(0,{a.cpu})
    old=a.baseline.resolve();fixture=a.fixture.resolve()
    if sha(fixture.read_bytes())!=FIXTURE:raise ValueError('unexpected source JPEG')
    cxx=shlex.split(os.environ.get('CXX','c++'));rs=shlex.split(os.environ.get('RUSTC','rustc'));cc=shlex.split(os.environ.get('CC','cc'))
    data={'baseline_commit':'7e3be37846733a672ba89da97aadf4c548fdc9a7','platform':platform.platform(),'affinity':sorted(os.sched_getaffinity(0)),
          'rounds':a.rounds,'reverse_order':a.reverse_order,'reference_compilers':{'cpp':run(*cxx,'--version').stdout.splitlines()[0],'rust':run(*rs,'-V').stdout.strip()},
          'method':'Balance each contender at every order position and both traversal directions; two full warmups. One logical CPU and one volume worker. Volume compute = five resident frames after the first of six; photo compute = one full mask pass. Startup, reading input and writing the full output appear only in wall_ms. Every timed run checks its final output; each of the six volume seeds is checked separately first.',
          'source_jpeg_sha256':FIXTURE,'benchmarks':{}}
    with tempfile.TemporaryDirectory(prefix='niral-float-inlines-') as td:
        d=Path(td);inp=d/'input';cfg=d/'config';out=d/'output';shim=d/'clock.so'
        run(*cc,'-O2','-fPIC','-shared',BM/'parallel-input/phase_clock.c','-o',shim,'-ldl');env={**os.environ,'LD_PRELOAD':str(shim)}
        for case,src in [('volume',BM/'volume-rays/volume.nr'),('shadows',HERE/'shadows.nr')]:
            ex={k:d/(case+'-'+k) for k in LANGS};disabled=d/'disabled'
            run(sys.executable,old/'niral.py','build',src,'-O3','-o',ex['previous'])
            run(sys.executable,ROOT/'niral.py','build',src,'-O3',OFF,'-o',disabled)
            if disabled.read_bytes()!=ex['previous'].read_bytes():raise ValueError('ablation differs from actual previous compiler')
            run(sys.executable,ROOT/'niral.py','build',src,'-O3','-o',ex['scheduled'])
            run(*cxx,'-O3','-std=c++17','-march=x86-64','-ffp-contract=off',src.with_suffix('.cpp'),'-o',ex['cpp'])
            run(*rs,'--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1',src.with_suffix('.rs'),'-o',ex['rust'])
            stats=json.loads(run(sys.executable,ROOT/'niral.py','opt-report',src,'-O3').stdout)['counts']
            prevstats=json.loads(run(sys.executable,old/'niral.py','opt-report',src,'-O3').stdout)['counts']
            result={'source_sha256':{ext:sha(src.with_suffix(ext).read_bytes()) for ext in ('.nr','.cpp','.rs')},
                    'previous_and_disabled_identical':True,'binaries_sha256':{k:sha(v.read_bytes()) for k,v in ex.items()},
                    'scheduled_sites':stats.get('scheduled_literal_inline_pairs',0),
                    'float_spill_sites_before_after':[prevstats.get('floating_spills',0),stats.get('floating_spills',0)]}
            if not result['scheduled_sites']:raise ValueError('fixture no longer exercises this optimization')
            def one(k,expected,frames=0):
                args=[ex[k],inp,cfg,out] if case=='volume' else [ex[k],inp,out]
                start=time.perf_counter_ns();pr=run(*args,env=env);end=time.perf_counter_ns()
                l=next(ln for ln in pr.stderr.splitlines() if ln.startswith('NIRAL-INPUT ')).split();n=int(l[1])
                if n!=(frames+1 if case=='volume' else 2):raise ValueError(('invalid boundary count',n))
                ticks=list(map(int,l[2:2+n]));ms=(ticks[-1]-ticks[1])/(frames-1)/1e6 if frames>1 else (ticks[-1]-ticks[0])/1e6
                if out.read_bytes()!=expected:raise ValueError(('mismatched output',case,k))
                return {'compute_ms':ms,'wall_ms':(end-start)/1e6}
            if case=='volume':
                words=[i*2654435761&0xffffffff for i in range(V['N'])];inp.write_bytes(struct.pack('<%dI'%len(words),*words))
                seeds=V['SEEDS'];expected={seed:V['oracle'](seed,words)[0] for seed in seeds}
                for seed,gold in expected.items():
                    cfg.write_bytes(struct.pack('<2q',1,seed))
                    for k in LANGS:one(k,gold,1)
                cfg.write_bytes(struct.pack('<7q',1,*seeds));result.update(
                    frame=[V['W'],V['H']],samples_per_ray=48,verified_pixels_per_implementation=len(words)*len(seeds),
                    independent_oracle='integer world coordinates and exact sphere/ellipsoid geometry',
                    independent_frame_sha256={seed:sha(v) for seed,v in expected.items()})
                measure=lambda k:one(k,expected[seeds[-1]],len(seeds))
            else:
                im=Image.open(fixture).convert('L');im.thumbnail((1024,1024))
                raw=im.tobytes();inp.write_bytes(raw)
                # t=(2*gray+1)/512; compute 255*(1 - (3*t^2-2*t^3)) with integers.
                gold=bytes(255*(512**3-(2*v+1)**2*(3*512-2*(2*v+1)))//512**3 for v in range(256))
                target=raw.translate(gold)
                result.update(dimensions=im.size,verified_pixels_per_implementation=len(raw),independent_mask_sha256=sha(target),
                              independent_oracle='integer rational inverse-cubic mask at pixel-bin centers')
                for k in LANGS:one(k,target)
                measure=lambda k:one(k,target)
            result['input_sha256']=sha(inp.read_bytes());result.update(balanced(measure,a.rounds,a.reverse_order))
            print(case,result['summary']['compute_ms'],flush=True)
            data['benchmarks'][case]=result
    a.output.write_text(json.dumps(data,indent=1)+'\n')
if __name__=='__main__':main()
