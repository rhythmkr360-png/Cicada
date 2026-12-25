#!/usr/bin/env python3
"""Opt-in physical spill webs: exact room/training outputs and paired timing."""
import argparse, hashlib, json, os, platform, random, statistics, subprocess, sys, tempfile, time
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
ROOM=ROOT/'benchmarks/unnormalized-lighting';CACHE=ROOT/'benchmarks/adaptive-light-cache'
TRAIN=ROOT/'benchmarks/training-step';sys.path.insert(0,str(TRAIN))
from oracle import results
PARENT='3eb8d8fab3c4250259c1b7b21a2d1205f6521d77'
FLAG='--machine-spill-allocation'
CFLAGS=['-O3','-std=c17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
CXXFLAGS=['-O3','-std=c++17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
def run(*args,env=None):return subprocess.run(list(map(str,args)),check=True,capture_output=True,timeout=120,env=env).stdout
def sha(b):return hashlib.sha256(b).hexdigest()
def build(tree,src,dst,*flags):
    run(sys.executable,tree/'cicada.py','build',src,'-O3',*flags,'-o',dst)
def report(src,*flags):
    return json.loads(run(sys.executable,ROOT/'cicada.py','opt-report',src,'-O3',*flags))['counts']
def paired(cpu,rounds,functions):
    rows=[];rng=random.Random(2500+cpu);saved=os.sched_getaffinity(0)
    try:
        os.sched_setaffinity(0,{cpu})
        for i in range(rounds+2):
            names=list(functions);rng.shuffle(names);row={}
            for name in names:row[name]=functions[name]()
            if i>=2:rows.append(row)
    finally:os.sched_setaffinity(0,saved)
    return {'cpu':cpu,'rounds':rounds,'raw_ms':rows,
            'median_ms':{n:statistics.median(r[n] for r in rows) for n in functions},
            'opt_in_wins':sum(r['on']<r['off'] for r in rows)}
def proc_ms(f):
    t=time.perf_counter_ns();f();return (time.perf_counter_ns()-t)/1e6
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--cpu',type=int,action='append',default=[])
    p.add_argument('--rounds',type=int,default=12)
    a=p.parse_args();assert run('git','-C',a.baseline,'rev-parse','HEAD').decode().strip()==PARENT
    r={'parent':PARENT,'compiler_flag':FLAG,'cpu_model':next(x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),'platform':platform.platform(),'gcc':run('gcc','--version').decode().splitlines()[0],'flags':{'c':CFLAGS,'c++':CXXFLAGS},'method':'Paired randomized runs, two warmups per CPU/workload. Room: whole six-view checksum-only process, same prebuilt map. Training: complete four minibatch SGD epochs plus file IO/startup, same output buffers. Each room timing checks the six checksums; full RGB compared separately with C oracle. Every training timing checks all output bytes against the independent oracle. Opt-in never enabled by default.','room':{},'training':{}}
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);ex={};maps=[]
        run('gcc',*CFLAGS,CACHE/'export.c','-lm','-o',d/'export')
        for shift in (0,.35):
            mp=d/f'map{shift}';run(d/'export',mp,shift);maps.append(mp)
        run('gcc',*CFLAGS,'-DADAPTIVE=0','-DCACHE_DIFFUSE=0','-DSPEC_CULL=0',CACHE/'room.c','-lm','-o',d/'oracle')
        run('gcc',*CFLAGS,'-DADAPTIVE=1','-DCACHE_DIFFUSE=0','-DSPEC_CULL=0','-DBYTE_MAP=1','-DCHECKSUM_ONLY=1',ROOM/'room.c','-lm','-o',d/'gcc')
        src=ROOM/'room.cicada';flags=('--ownership','manual')
        for mode,tree,extra in [('parent',a.baseline,()),('off',ROOT,()),('on',ROOT,(FLAG,))]:
            ex[mode]=d/mode;build(tree,src,ex[mode],*flags,*extra)
        assert ex['parent'].read_bytes()==ex['off'].read_bytes()
        r['room']['binaries']={k:sha(v.read_bytes()) for k,v in ex.items()}
        r['room']['counts']=report(src,*flags,FLAG)
        # Original C (without cache) remains the full-pixel independent oracle.
        text=src.read_text();pixel=d/'pixel.cicada'
        assert text.count('total+=r*65536+g*256+b;')==text.count(' !total;')==1
        pixel.write_text(text.replace('total+=r*65536+g*256+b;','!r,g,b;').replace(' !total;',''))
        build(ROOT,pixel,d/'px',*flags,FLAG);build(ROOT,pixel,d/'px-off',*flags)
        packed=d/'room.nb';run(sys.executable,ROOT/'cicada.py','pack',src,*flags,'-o',packed)
        build(ROOT,packed,d/'packed',*flags,FLAG);assert (d/'packed').read_bytes()==ex['on'].read_bytes()
        r['room']['quality']=[]
        for shift,mp in zip((0,.35),maps):
            for view in range(6):
                rgb=d/'rgb';run(d/'oracle','--width',320,'--height',200,'--view',view,'--shift',shift,'--output',rgb)
                expected=rgb.read_bytes()
                got=bytes(map(int,run(d/'px',mp,view,1).splitlines()))
                base=bytes(map(int,run(d/'px-off',mp,view,1).splitlines()))
                assert got==base==expected and len(got)==320*200*3
                r['room']['quality'].append({'shift':shift,'view':view,'pixels':len(got)//3,'sha256':sha(got)})
        want=run(ex['off'],maps[0],0,6);checksum=0
        for v in map(int,want.splitlines()):checksum=(checksum*3141592653+v)%(1<<64)
        def room_one(mode):
            def work():
                if mode=='gcc':
                    assert json.loads(run(d/'gcc','--map',maps[0],'--frames',6,'--cycle'))['checksum']==checksum
                else:assert run(ex[mode],maps[0],0,6)==want
            return proc_ms(work)
        r['room']['checksum']=want.decode().splitlines()
        r['room']['timings']=[]
        for cpu in a.cpu:
            row=paired(cpu,a.rounds,{k:lambda k=k:room_one(k) for k in ('off','on','gcc')})
            row['median_ms_per_frame']={k:v/6 for k,v in row['median_ms'].items()};r['room']['timings'].append(row)
            print('room',cpu,row['median_ms_per_frame'],flush=True)
        # Actual training benchmark, same seeded full SGD reference as the
        # existing checked SIMD/bulk-fill study.
        src=TRAIN/'train.nr';ex={}
        for mode,tree,extra in [('parent',a.baseline,()),('off',ROOT,()),('on',ROOT,(FLAG,))]:
            ex[mode]=d/('train-'+mode);build(tree,src,ex[mode],*extra)
        assert ex['parent'].read_bytes()==ex['off'].read_bytes()
        for mode,flags in [('cpp',[]),('cpp-tile8',['-DTILE=8'])]:
            ex[mode]=d/('train-'+mode);run('g++',*CXXFLAGS,*flags,TRAIN/'reference.cpp','-o',ex[mode])
        r['training']['binaries']={k:sha(v.read_bytes()) for k,v in ex.items()}
        r['training']['counts']=report(src,FLAG)
        inp,want,_=results(256);ip=[d/x for x in ('features','targets','parameters')];op=[d/x for x in ('updated','gradient','loss','prediction')]
        for f,b in zip(ip,inp):f.write_bytes(b)
        r['training']['exact_binary64_outputs']=sum(len(x)//8 for x in want);r['training']['output_sha256']=[sha(x) for x in want]
        def train_one(mode):
            for f in op:f.unlink(missing_ok=True)
            t=time.perf_counter_ns();run(ex[mode],*ip,*op);elapsed=(time.perf_counter_ns()-t)/1e6
            assert all(f.read_bytes()==b for f,b in zip(op,want))
            return elapsed
        r['training']['timings']=[]
        for k in ('off','on','cpp','cpp-tile8'):train_one(k)
        for cpu in a.cpu:
            row=paired(cpu,a.rounds,{k:lambda k=k:train_one(k) for k in ('off','on','cpp','cpp-tile8')})
            r['training']['timings'].append(row);print('training',cpu,row['median_ms'],flush=True)
    a.output.write_text(json.dumps(r,sort_keys=True,separators=(',',':'))+'\n')
if __name__=='__main__':main()
