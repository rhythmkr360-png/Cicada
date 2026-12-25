#!/usr/bin/env python3
"""Independent full-output checks and interleaved timings for direct FP memory."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics
import struct
import subprocess
import sys
import tempfile
import time
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
PARENT='5e73a95d1cd6dbafd71b54f898a2ccfb812096c0'
OFF='--no-direct-fp-memory'
CPP=['-O3','-std=c++17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
ROOM_SHA='0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87'

def run(*args):
    return subprocess.check_output(list(map(str,args)),timeout=120)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def build(repo,source,exe,*flags,ownership='manual'):
    run(sys.executable,repo/'cicada.py','build',source,'--ownership',ownership,'-O3',*flags,'-o',exe)

def code_size(b):
    table=struct.unpack_from('<Q',b,32)[0];width,n=struct.unpack_from('<HH',b,54)
    return sum(struct.unpack_from('<Q',b,table+i*width+32)[0] for i in range(n)
               if struct.unpack_from('<II',b,table+i*width)==(1,5))

def inputs(name):
    if name=='particle':
        rng=random.Random(894);raw=bytearray();out=bytearray();total=0
        for j in range(131072):
            px,py,vx,vy=[rng.randrange(-16384,16384)/1024 for _ in range(4)]
            strength=rng.randrange(64,8192)/1024;drag=rng.randrange(0,1024)/256
            raw+=struct.pack('<6d',px,py,vx,vy,strength,drag)
            dx=.25-px;dy=-.5-py
            distance=math.sqrt(dx*dx+dy*dy+.125)
            force=strength/(distance*distance+.25)
            ax=dx/distance*force;ay=dy/distance*force
            dt=.015625;den=1.+drag*dt
            ux=(vx+ax*dt)/den;uy=(vy+ay*dt)/den
            nx=px+ux*dt;ny=py+uy*dt
            out+=struct.pack('<4d',nx,ny,ux,uy)
            total+=int((nx+ny+ux+uy)*1024.)
        return bytes(raw),bytes(out),len(out)//8,total*8
    from PIL import Image
    im=Image.open(ROOT/'benchmarks/3d/results/scene.png').convert('L')
    assert im.size==(640,360)
    f=[v/8 for v in im.tobytes()];raw=struct.pack('<%dd'%len(f),*f)
    out=bytearray();total=0
    for y in range(1,359):
        for x in range(1,639):
            p=y*640+x;m=f[p]
            v=m+.125*((f[p-640]+f[p+640])+(f[p-1]+f[p+1])-4.*m)
            out+=struct.pack('<d',v);total+=int(v*1024.)
    return raw,bytes(out),len(out)//8,total*8

def timed(bins,args,want,cpu,runs):
    labels=('parent','direct','cpp');rand=random.Random(8317+cpu);times={k:[] for k in labels}
    saved=os.sched_getaffinity(0)
    try:
        os.sched_setaffinity(0,{cpu})
        for i in range(runs+4):
            order=list(labels);rand.shuffle(order)
            for k in order:
                t=time.perf_counter_ns();got=run(bins[k],*args);elapsed=(time.perf_counter_ns()-t)/1e6
                assert got==want,(k,got,want)
                if i>=4:times[k].append(elapsed)
    finally:os.sched_setaffinity(0,saved)
    ratios=[a/b for a,b in zip(times['parent'],times['direct'])]
    return dict(cpu=cpu,runs=runs,median_ms={k:statistics.median(v) for k,v in times.items()},
                median_paired_speedup=statistics.median(ratios),paired_wins=sum(x>1 for x in ratios),raw_ms=times)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--cpu',action='append',default=[],type=int)
    p.add_argument('--runs',default=40,type=int)
    a=p.parse_args();assert a.runs>0 and all(c in os.sched_getaffinity(0) for c in a.cpu)
    assert run('git','-C',a.baseline,'rev-parse','HEAD').decode().strip()==PARENT
    cpu_name=next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),'unknown')
    r=dict(parent=PARENT,cpp_flags=CPP,cpp_version=run('g++','--version').decode().splitlines()[0],
           machine=cpu_name,platform=platform.platform(),python=sys.version.split()[0],
           method='Whole process, including file loading, allocation, eight passes and checksum for particle and diffusion; renderer full 64000-pixel checksum. No timed output-file or pixel printing. Four warm-ups; randomized paired rounds on each pinned CPU. C++ baseline uses matched optimized source.',
           compiler_sha256={n:sha((ROOT/n).read_bytes()) for n in ('direct_fp_memory.py','native_x64.py','niral.py','typed_x64.py')},
           workloads={},unchanged={})
    with tempfile.TemporaryDirectory() as name:
        d=Path(name)
        sources=[('particle',HERE/'particle.cicada',HERE/'particle.cpp','manual'),
                 ('diffusion',HERE/'diffusion.cicada',HERE/'diffusion.cpp','manual'),
                 ('room',ROOT/'benchmarks/vector-return-helpers/room.cicada',ROOT/'benchmarks/reflective-room/room.cpp','checked')]
        for n,src,cpp,own in sources:
            bins={k:d/(n+k) for k in ('parent','off','direct','packed','o0','c','cpp')}
            build(a.baseline,src,bins['parent'],ownership=own)
            build(ROOT,src,bins['off'],OFF,ownership=own)
            build(ROOT,src,bins['direct'],ownership=own)
            assert bins['parent'].read_bytes()==bins['off'].read_bytes()
            packed=d/'packed.nb';run(sys.executable,ROOT/'cicada.py','pack',src,'--ownership',own,'-o',packed)
            build(ROOT,packed,bins['packed'],ownership=own)
            assert bins['packed'].read_bytes()==bins['direct'].read_bytes()
            build(ROOT,src,bins['o0'],'-O0',ownership=own)
            build(ROOT,src,bins['c'],'--backend','c',ownership=own)
            run('g++',*CPP,cpp,'-o',bins['cpp'])
            args=[];input_hash=None
            if n!='room':
                raw,out,num,total=inputs(n);inp=d/'input';inp.write_bytes(raw)
                want=f'{total}\n'.encode();args=[inp];input_hash=sha(raw)
                for k,exe in bins.items():
                    p=d/(k+'out');assert run(exe,inp,p)==want and p.read_bytes()==out,(n,k)
            else:
                want=run(bins['cpp'])
                for exe in bins.values():assert run(exe)==want
                src_text=src.read_text();anchor='total+=r*65536+g*256+b;}}!total;^0;}'
                assert src_text.count(anchor)==1
                px=d/'pixels.cicada';px.write_text(src_text.replace(anchor,'total+=r*65536+g*256+b;!r,g,b;}}^0;}'))
                expected=run(bins['cpp'],'--pixels');out=bytes(map(int,expected.split()));num=len(out)//3
                assert num==64000 and sha(out)==ROOM_SHA
                for repo,flags in ((a.baseline,()),(ROOT,()),(ROOT,(OFF,)),(ROOT,('-O0',)),(ROOT,('--backend','c'))):
                    e=d/'pixe';build(repo,px,e,*flags,ownership=own);assert run(e)==expected
            counts=json.loads(run(sys.executable,ROOT/'cicada.py','opt-report',src,'--ownership',own,'-O3'))['counts']
            assert counts.get('direct_fp_loads',0)+counts.get('direct_fp_stores',0)>0
            row=r['workloads'][n]=dict(elements=num,input_sha256=input_hash,output_sha256=sha(out),checksum=want.decode().strip(),
                source_sha256={'cicada':sha(src.read_bytes()),'cpp':sha(cpp.read_bytes())},verified=list(bins),
                direct_fp_load_sites=counts.get('direct_fp_loads',0),direct_fp_store_sites=counts.get('direct_fp_stores',0),
                executable_sha256={k:sha(v.read_bytes()) for k,v in bins.items()},
                parent_and_direct_rx_bytes=[code_size(bins[k].read_bytes()) for k in ('parent','direct')],
                off_matches_parent=True,packed_matches_source=True,timings=[timed(bins,args,want,cpu,a.runs) for cpu in a.cpu])
            print(n,num,[(v['cpu'],v['median_ms'],v['paired_wins']) for v in row['timings']],flush=True)
        for n,src in [('telemetry',ROOT/'benchmarks/affine-bases/telemetry.cicada'),
                      ('chroma',ROOT/'benchmarks/cached-field-spans/chroma.cicada'),
                      ('exposure',ROOT/'benchmarks/branchless-integer-updates/exposure.cicada')]:
            prev,cur=d/'prev',d/'cur';build(a.baseline,src,prev);build(ROOT,src,cur);assert prev.read_bytes()==cur.read_bytes()
            r['unchanged'][n]=sha(prev.read_bytes())
    a.output.write_text(json.dumps(r,indent=2,sort_keys=True)+'\n')
if __name__=='__main__':main()
