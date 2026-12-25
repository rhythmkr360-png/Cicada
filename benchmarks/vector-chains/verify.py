#!/usr/bin/env python3
"""Reproduce checked vector-chain results. --baseline is a clean pinned checkout."""
import argparse, hashlib, json, os, platform, random, runpy, statistics, subprocess, sys, tempfile, time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]; BEN=HERE.parent; FLAG='--vector-chains'
PARENT='e4634561214a9e8230d21d340889ef8e64799259'
FLAGS=['-O3','-march=x86-64','-fno-fast-math','-ffp-contract=off']
def run(*args):return subprocess.run(list(map(str,args)),check=True,capture_output=True,timeout=120).stdout
def sha(b):return hashlib.sha256(b).hexdigest()
def build(tree,src,dst,*extra):run(sys.executable,tree/'cicada.py','build',src,'-O3',*extra,'-o',dst)
def timed(f):
    t=time.perf_counter_ns();v=f();return (time.perf_counter_ns()-t)/1e6,v
def paired(cpus,rounds,modes,check):
    saved=os.sched_getaffinity(0);out=[]
    try:
        for cpu in cpus:
            os.sched_setaffinity(0,{cpu});rng=random.Random(cpu+2219);rows=[]
            for i in range(rounds+3):
                order=list(modes);rng.shuffle(order);r={}
                for k in order:
                    elapsed,v=timed(modes[k]);check(k,v);r[k]=elapsed
                if i>=3:rows.append(r)
            med={k:statistics.median(v[k] for v in rows) for k in modes}
            out.append(dict(cpu=cpu,rounds=rounds,raw_process_ms=rows,median_process_ms=med,
                paired_wins=sum(r['on']<r['off'] for r in rows),paired_speedup=statistics.median(r['off']/r['on'] for r in rows)))
            print(cpu,med,flush=True)
    finally:os.sched_setaffinity(0,saved)
    return out

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--baseline',required=True,type=Path);ap.add_argument('--output',required=True,type=Path)
    ap.add_argument('--cpu',type=int,action='append',required=True);ap.add_argument('--rounds',type=int,default=24);a=ap.parse_args()
    assert run('git','-C',a.baseline,'rev-parse','HEAD').decode().strip()==PARENT
    data=dict(parent=PARENT,flag=FLAG,flags=FLAGS,platform=platform.platform(),gcc=run('gcc','--version').decode().splitlines()[0],
              cpu_model=next(s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),
              method='Randomized paired single-core whole-process timings including startup; 3 discarded warmups per mode. Room processes render 6 320x200 views from the same prebuilt map. No fast-math, FMA, FPS guarantee, or hardware-GPU result.',workloads={})
    checked=lambda expected:lambda _,received: assert_same(expected,received)
    with tempfile.TemporaryDirectory() as td:
        d=Path(td)
        def artifacts(name,src):
            r=data['workloads'][name]={};ex={k:d/(name+k) for k in ('off','on','native-reference')}
            build(ROOT,src,ex['on'],FLAG);build(ROOT,src,ex['off'])
            build(a.baseline,src,d/'parent');assert (d/'parent').read_bytes()==ex['off'].read_bytes()
            packed=d/'src.nb';run(sys.executable,ROOT/'cicada.py','pack',src,'-o',packed);build(ROOT,packed,d/'packed',FLAG)
            assert (d/'packed').read_bytes()==ex['on'].read_bytes()
            counts=json.loads(run(sys.executable,ROOT/'cicada.py','opt-report',src,FLAG))['counts']
            r['counts']={k:v for k,v in counts.items() if k.startswith('vector_chain')};r['executable_sha256']={k:sha(v.read_bytes()) for k,v in ex.items() if k!='native-reference'}
            return r,ex
        C=BEN/'adaptive-light-cache';U=BEN/'unnormalized-lighting';s=U/'room.cicada'
        r,ex=artifacts('room',s);run('gcc',*FLAGS,'-std=c17',C/'export.c','-lm','-o',d/'export')
        run('gcc',*FLAGS,'-std=c17','-DADAPTIVE=0','-DCACHE_DIFFUSE=0','-DSPEC_CULL=0',C/'room.c','-lm','-o',d/'oracle')
        run('gcc',*FLAGS,'-std=c17','-DADAPTIVE=1','-DCACHE_DIFFUSE=0','-DSPEC_CULL=0','-DBYTE_MAP=1','-DCHECKSUM_ONLY=1',U/'room.c','-lm','-o',ex['native-reference'])
        maps=[]
        for shift in (0,.35):
            mp=d/f'map{shift}';run(d/'export',mp,shift);maps.append(mp)
        r['quality']=[]
        for w,h in ((320,200),(640,400)):
            txt=s.read_text()
            for a0,b0 in [('for y in 200{for x in 320',f'for y in {h}{{for x in {w}'),('pixel(x,y,320,200,',f'pixel(x,y,{w},{h},'),('total+=r*65536+g*256+b;','!r,g,b;'),(' !total;','')]:
                assert txt.count(a0)==1;txt=txt.replace(a0,b0)
            src=d/'rgb.cicada';src.write_text(txt);build(ROOT,src,d/'pixel-on',FLAG);build(ROOT,src,d/'pixel-off')
            for shift,mp in zip((0,.35),maps):
                for view in range(6):
                    run(d/'oracle','--width',w,'--height',h,'--view',view,'--shift',shift,'--output',d/'rgb')
                    want=(d/'rgb').read_bytes();assert len(want)==w*h*3
                    for k in ('on','off'):assert bytes(map(int,run(d/('pixel-'+k),mp,view,1).split()))==want
                    r['quality'].append([w,h,shift,view,sha(want)])
        want=run(ex['off'],maps[0],0,6);checksum=0
        for n in map(int,want.split()):checksum=(checksum*3141592653+n)%(1<<64)
        def roomcheck(k,out):
            if k=='native-reference':assert json.loads(out)['checksum']==checksum
            else:assert out==want
        modes={'on':lambda:run(ex['on'],maps[0],0,6),'off':lambda:run(ex['off'],maps[0],0,6),'native-reference':lambda:run(ex['native-reference'],'--map',maps[0],'--frames',6,'--cycle')}
        r['quality_pixels']=sum(z[0]*z[1] for z in r['quality']);print('room',flush=True);r['timing']=paired(a.cpu,a.rounds,modes,roomcheck)
        for row in r['timing']:row['median_ms_per_frame']={k:v/6 for k,v in row['median_process_ms'].items()}
        V=BEN/'vector-return-helpers'
        for name,src,ref in [('response',HERE/'response.cicada',HERE/'response.cpp'),('vector',V/'advance-vector.cicada',V/'advance.cpp')]:
            r,ex=artifacts(name,src);run('g++',*FLAGS,'-std=c++17',ref,'-o',ex['native-reference'])
            want=run(ex['native-reference']);r['end_state']=want.decode().splitlines()
            print(name,flush=True);r['timing']=paired(a.cpu,a.rounds,{k:lambda v=v:run(v) for k,v in ex.items()},checked(want))
            text=src.read_text()
            if name=='response':
                text=text.replace('filter4(900000)','filter4(2048)').replace('0.000007,-0.000002);','0.000007,-0.000002);!p.x,p.y,p.z,p.w;')
                run('g++',*FLAGS,'-std=c++17','-DDIAG','-DSTEPS=2048',ref,'-o',d/'cppdiag')
            else:
                a0='p=advance(p,goal,k);sum=sum+p;';assert text.count(a0)==1;text=text.replace(a0,a0+'!p.x,p.y,p.z,sum.x,sum.y,sum.z;')
                a0='for(int n=0;n<3;++n)s[n]+=p[n];';c=ref.read_text();assert c.count(a0)==1
                dt=d/'diag.cpp';dt.write_text(c.replace(a0,a0+'for(double x:p)std::printf("%.17g\\n",x);for(double x:s)std::printf("%.17g\\n",x);'))
                run('g++',*FLAGS,'-std=c++17',dt,'-o',d/'cppdiag')
            want=run(d/'cppdiag');ds=d/'diag.cicada';ds.write_text(text)
            for xx in ((),(FLAG,)):
                build(ROOT,ds,d/'diag',*xx);assert run(d/'diag')==want
            r['diagnostic_values']=len(want.split());r['diagnostic_sha256']=sha(want)
        D=BEN/'direct-fp-memory';inputs=runpy.run_path(str(D/'verify.py'))['inputs']
        for name in ('particle','diffusion'):
            r,ex=artifacts(name,D/(name+'.cicada'));run('g++',*FLAGS,'-std=c++17',D/(name+'.cpp'),'-o',ex['native-reference'])
            raw,answer,n,total=inputs(name);dp=d/'input';dp.write_bytes(raw);want=f'{total}\n'.encode()
            for v in ex.values():
                out=d/'out';out.unlink(missing_ok=True);assert run(v,dp,out)==want and out.read_bytes()==answer
            r.update(diagnostic_values=n,diagnostic_sha256=sha(answer))
            print(name,flush=True);r['timing']=paired(a.cpu,a.rounds,{k:lambda v=v:run(v,dp) for k,v in ex.items()},checked(want))
    a.output.write_text(json.dumps(data,sort_keys=True,separators=(',',':'))+'\n')
def assert_same(a,b):assert a==b
if __name__=='__main__':main()
