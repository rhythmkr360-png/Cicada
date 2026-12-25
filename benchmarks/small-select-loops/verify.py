#!/usr/bin/env python3
"""Exact room and Sobel validation; optional pinned, interleaved CPU timing."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import statistics
import struct
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BASE='7f449844d854e0dd4ef4909551db5ab3c7e0db65'
OFF='--no-small-select-loops'
CPP=['-O3','-std=c++17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
ROOM_HASH='0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87'


def run(*args):
    return subprocess.check_output(list(map(str,args)),timeout=120)


def digest(b):
    return hashlib.sha256(b).hexdigest()


def build(repo,source,out,*flags,ownership="checked"):
    run(sys.executable,repo/'cicada.py','build',source,'--ownership',ownership,'-O3',*flags,'-o',out)


def text_size(path):
    # Actual executable segment size, not page-rounded image size.
    b=path.read_bytes()
    off=struct.unpack_from('<Q',b,32)[0];width,n=struct.unpack_from('<HH',b,54)
    return sum(struct.unpack_from('<Q',b,off+i*width+32)[0] for i in range(n)
               if struct.unpack_from('<II',b,off+i*width)==(1,5))


def time_bins(bins,args,want,cpu,reps):
    orderer=random.Random(8431+cpu)
    samples={n:[] for n in bins}
    saved=os.sched_getaffinity(0)
    try:
        os.sched_setaffinity(0,{cpu})
        for j in range(reps+4):
            order=list(bins);orderer.shuffle(order)
            for n in order:
                t=time.perf_counter_ns();got=run(bins[n],*args);ns=time.perf_counter_ns()-t
                assert got==want,(n,got,want)
                if j>=4:samples[n].append(ns/1e6)
    finally:os.sched_setaffinity(0,saved)
    med={k:statistics.median(v) for k,v in samples.items()}
    paired=[a/b for a,b in zip(samples['previous'],samples['specialized'])]
    return dict(cpu=cpu,runs=reps,median_ms=med,samples_ms=samples,
                median_paired_speedup=statistics.median(paired))


def sobel(raw,w=640,h=360):
    out=bytearray()
    for y in range(1,h-1):
        for x in range(1,w-1):
            j=y*w+x
            gx=raw[j-w+1]+2*raw[j+1]+raw[j+w+1]-raw[j-w-1]-2*raw[j-1]-raw[j+w-1]
            gy=raw[j+w-1]+2*raw[j+w]+raw[j+w+1]-raw[j-w-1]-2*raw[j-w]-raw[j-w+1]
            out.append(min(255,abs(gx)+abs(gy)))
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--baseline',type=Path,help='optional checkout of pinned parent; compare executable bytes')
    p.add_argument('--cpu',type=int,action='append',default=[])
    p.add_argument('--runs',type=int,default=32)
    a=p.parse_args();assert a.runs>0 and all(i in os.sched_getaffinity(0) for i in a.cpu)
    if a.baseline and (a.baseline/'.git').exists():
        assert run('git','-C',a.baseline,'rev-parse','HEAD').decode().strip()==BASE
    receipt=dict(baseline=BASE,cpp_flags=CPP,cpp_version=run('g++','--version').decode().splitlines()[0],
                 compiler_sha256={p:digest((ROOT/p).read_bytes()) for p in ['small_select_loops.py','native_x64.py','niral.py']},
                 workloads={})
    sources={'room':(ROOT/'benchmarks/vector-return-helpers/room.cicada',ROOT/'benchmarks/reflective-room/room.cpp'),
             'sobel':(HERE/'sobel.cicada',HERE/'sobel.cpp')}
    with tempfile.TemporaryDirectory() as t:
        d=Path(t)
        for name,(src,cpp) in sources.items():
            bins={k:d/(name+'-'+k) for k in ['previous','specialized','cpp']}
            args=[];ownership='checked' if name=='room' else 'manual'
            build(ROOT,src,bins['previous'],OFF,ownership=ownership);build(ROOT,src,bins['specialized'],ownership=ownership)
            if a.baseline:
                parent=d/'from-parent';build(a.baseline,src,parent,ownership=ownership)
                assert parent.read_bytes()==bins['previous'].read_bytes()
            run('g++',*CPP,cpp,'-o',bins['cpp'])
            counts=json.loads(run(sys.executable,ROOT/'cicada.py','opt-report',src,'-O3','--ownership',ownership))['counts']
            assert counts['specialized_small_loops']==1
            if name=='room':
                orig=src.read_text();anchor='total+=r*65536+g*256+b;}}!total;^0;}'
                assert orig.count(anchor)==1
                pix=d/'pixels.cicada';pix.write_text(orig.replace(anchor,'total+=r*65536+g*256+b;!r,g,b;}}^0;}'))
                expected=run(bins['cpp'],'--pixels')
                for flags in [(),(OFF,)]:
                    exe=d/'pixels';build(ROOT,pix,exe,*flags);assert run(exe)==expected
                raw=bytes(map(int,expected.split()));elements=len(raw)//3
                assert elements==64000 and digest(raw)==ROOM_HASH
                input_sha=None
            else:
                from PIL import Image
                im=Image.open(ROOT/'benchmarks/3d/results/scene.png').convert('L');assert im.size==(640,360)
                inp=d/'gray';image=im.tobytes();inp.write_bytes(image);args=[inp];input_sha=digest(image)
                raw=sobel(image);elements=len(raw)
                for n,exe in bins.items():
                    out=d/(n+'.raw');run(exe,inp,out);assert out.read_bytes()==raw
            want=run(bins['cpp'],*args)
            for exe in bins.values():assert run(exe,*args)==want
            # Time only optimized binaries; keep slower/reference builds distinct.
            for cli_flags in [('-O0',),('--backend','c')]:
                ref=d/'ref';build(ROOT,src,ref,*cli_flags,ownership=ownership);assert run(ref,*args)==want
            packed=d/'packed.nb';run(sys.executable,ROOT/'cicada.py','pack',src,'--ownership',ownership,'-o',packed)
            pb=d/'packed-exe';build(ROOT,packed,pb,ownership=ownership);assert pb.read_bytes()==bins['specialized'].read_bytes()
            row=dict(elements=elements,full_output_sha256=digest(raw),checksum=want.decode().strip(),input_sha256=input_sha,
                     source_sha256={'cicada':digest(src.read_bytes()),'cpp':digest(cpp.read_bytes())},
                     executable_sha256={k:digest(v.read_bytes()) for k,v in bins.items()},
                     executable_segment_bytes={k:text_size(v) for k,v in bins.items() if k!='cpp'},
                     baseline_bytes_verified=bool(a.baseline),packed_bytes_verified=True,o0_and_c_checksums_verified=True,
                     specialized_conditions=counts['specialized_index_conditions'],
                     timings=[time_bins(bins,args,want,cpu,a.runs) for cpu in a.cpu])
            receipt['workloads'][name]=row
            print(name,elements,digest(raw),[(v['cpu'],v['median_ms']) for v in row['timings']],flush=True)
    a.output.write_text(json.dumps(receipt,indent=2,sort_keys=True)+'\n')


if __name__=='__main__':main()
