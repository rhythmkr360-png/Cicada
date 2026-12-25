#!/usr/bin/env python3
"""Verify every result for conditional updates and wide quotient scheduling."""
import argparse
import hashlib
import json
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
PARENT='d182fef384602b077381403fc4964f610c3e73e1'
BRANCH='--no-branchless-integer-updates'
QUOTIENT='--no-scheduled-quotient-trees'
CPP=['-O3','-std=c++17','-march=x86-64','-fno-fast-math','-ffp-contract=off']


def run(*args):
    return subprocess.check_output(list(map(str,args)),timeout=120)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def build(repo,source,exe,*flags,ownership='manual'):
    run(sys.executable,repo/'cicada.py','build',source,'--ownership',ownership,'-O3',*flags,'-o',exe)


def code_size(b):
    table=struct.unpack_from('<Q',b,32)[0]
    width,n=struct.unpack_from('<HH',b,54)
    return sum(struct.unpack_from('<Q',b,table+i*width+32)[0] for i in range(n)
               if struct.unpack_from('<II',b,table+i*width)==(1,5))


def inputs(name):
    if name=='exposure':
        from PIL import Image
        rgb=Image.open(ROOT/'benchmarks/3d/results/scene.png').convert('RGB')
        raw=rgb.tobytes()
        result=bytes(sum(int(v>=128)+4*int(v>=240)+2*int(v<16) for v in pixel)
                     for pixel in zip(raw[0::3],raw[1::3],raw[2::3]))
        return raw,result,len(result),12*sum(result)
    if name=='blend':
        rng=random.Random(3742);raw=bytearray();out=bytearray();total=0
        for _ in range(192000):
            a,b,c,d=(rng.randrange(-1000000000,1000000000) for _ in range(4))
            raw+=struct.pack('<4q',a,b,c,d)
            # Independent signed remainder: Python's % has different signs.
            r=abs(d)%97
            if d<0:r=-r
            v=(a*7-b*3)+(c*5-r)*2
            out+=struct.pack('<q',v);total+=v
        return bytes(raw),bytes(out),len(out)//8,total*12
    # Same fixed-seed, bounded telemetry corpus as benchmarks/affine-bases.
    rng=random.Random(42);raw=bytearray();out=bytearray();total=0
    for _ in range(256*512):
        a,b,h,p,w,g,r,f=(rng.randrange(-500,500),rng.randrange(-500,500),rng.randrange(1000),
                          rng.randrange(8500,10500),rng.randrange(90),rng.randrange(140),
                          rng.randrange(100),rng.randrange(4))
        raw+=struct.pack('<8q',a,b,h,p,w,g,r,f)
        score=(a-b)*3+h+p//10+w*2+g*3+r*5+f+100*(g>110)-25*(f!=0)
        out+=struct.pack('<q',score);total+=score
    return bytes(raw),bytes(out),len(out)//8,total*8


def timed(bins,inp,want,cpu,runs):
    labels=('parent','both','branch_only','quotient_only','cpp')
    rand=random.Random(81053+cpu);times={k:[] for k in labels}
    available=os.sched_getaffinity(0)
    try:
        os.sched_setaffinity(0,{cpu})
        for j in range(4+runs):
            order=list(labels);rand.shuffle(order)
            for k in order:
                t=time.perf_counter_ns();got=run(bins[k],inp);dt=time.perf_counter_ns()-t
                assert got==want,(k,got,want)
                if j>=4:times[k].append(dt/1e6)
    finally:os.sched_setaffinity(0,available)
    ratios=[a/b for a,b in zip(times['parent'],times['both'])]
    return dict(cpu=cpu,runs=runs,median_ms={k:statistics.median(v) for k,v in times.items()},
                median_paired_speedup=statistics.median(ratios),paired_wins=sum(r>1 for r in ratios),raw_ms=times)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline',type=Path,required=True,help='exact public parent checkout')
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--cpu',type=int,action='append',default=[])
    ap.add_argument('--runs',type=int,default=40)
    a=ap.parse_args()
    assert a.runs>0 and all(c in os.sched_getaffinity(0) for c in a.cpu)
    assert run('git','-C',a.baseline,'rev-parse','HEAD').decode().strip()==PARENT
    cpu_name=next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),'unknown')
    record=dict(parent=PARENT,cpp_flags=CPP,cpp_version=run('g++','--version').decode().splitlines()[0],
                machine=cpu_name,platform=platform.platform(),python=sys.version.split()[0],
                method='Whole process including startup, file loading, allocation, 8 or 12 passes and checksum; no timed output-file write. Hot file cache, 4 discarded warmups per binary/core, shuffled within paired rounds. C++ is the matched compiler-optimized implementation, not a tuned upper bound.',
                compiler_sha256={p:sha((ROOT/p).read_bytes()) for p in ('integer_registers.py','native_x64.py','typed_x64.py','niral.py')},
                workloads={},unchanged={})
    with tempfile.TemporaryDirectory() as t:
        d=Path(t)
        sources=[('telemetry',ROOT/'benchmarks/affine-bases/telemetry.cicada'),
                 ('exposure',HERE/'exposure.cicada'),
                 ('blend',HERE/'blend.cicada')]
        for name,src in sources:
            bins={k:d/(name+k) for k in ('parent','off','both','branch_only','quotient_only','packed','o0','c','cpp')}
            build(a.baseline,src,bins['parent']);build(ROOT,src,bins['off'],BRANCH,QUOTIENT);build(ROOT,src,bins['both'])
            build(ROOT,src,bins['branch_only'],QUOTIENT);build(ROOT,src,bins['quotient_only'],BRANCH)
            assert bins['parent'].read_bytes()==bins['off'].read_bytes()!=bins['both'].read_bytes()
            if name=='blend':
                assert bins['parent'].read_bytes()==bins['branch_only'].read_bytes()
                assert bins['quotient_only'].read_bytes()==bins['both'].read_bytes()
            if name=='exposure':
                assert bins['parent'].read_bytes()==bins['quotient_only'].read_bytes()
                assert bins['branch_only'].read_bytes()==bins['both'].read_bytes()
            pack=d/'packed.nb';run(sys.executable,ROOT/'cicada.py','pack',src,'-o',pack)
            build(ROOT,pack,bins['packed']);assert bins['packed'].read_bytes()==bins['both'].read_bytes()
            build(ROOT,src,bins['o0'],'-O0');build(ROOT,src,bins['c'],'--backend','c')
            cpp=src.with_suffix('.cpp');run('g++',*CPP,cpp,'-o',bins['cpp'])
            raw,expected,count,total=inputs(name);inp=d/'input';inp.write_bytes(raw)
            want=f'{total}\n'.encode()
            for k,exe in bins.items():
                dst=d/('out-'+k);assert run(exe,inp,dst)==want and dst.read_bytes()==expected,k
            cnt=json.loads(run(sys.executable,ROOT/'cicada.py','opt-report',src,'-O3'))['counts']
            branch_sites=cnt.get('branchless_integer_updates',0)
            quotient_sites=cnt.get('scheduled_quotient_trees',0)
            assert branch_sites>0 if name!='blend' else branch_sites==0
            assert quotient_sites>0 if name!='exposure' else quotient_sites==0
            row=record['workloads'][name]=dict(elements=count,checksum=total,input_sha256=sha(raw),output_sha256=sha(expected),
                source_sha256={'cicada':sha(src.read_bytes()),'cpp':sha(cpp.read_bytes())},
                verified=list(bins),packed_matches_source=True,off_matches_parent=True,
                branchless_sites=branch_sites,quotient_sites=quotient_sites,
                current_and_parent_rx_bytes=[code_size(bins[k].read_bytes()) for k in ('both','parent')],
                executable_sha256={k:sha(exe.read_bytes()) for k,exe in bins.items()},
                timings=[timed(bins,inp,want,cpu,a.runs) for cpu in a.cpu])
            print(name,count,[(r['cpu'],r['median_ms']) for r in row['timings']],flush=True)
        for name,src,own in [('room',ROOT/'benchmarks/vector-return-helpers/room.cicada','checked'),
                             ('sobel',ROOT/'benchmarks/small-select-loops/sobel.cicada','manual'),
                             ('chroma',ROOT/'benchmarks/cached-field-spans/chroma.cicada','manual')]:
            parent,current=d/'parent',d/'current'
            build(a.baseline,src,parent,ownership=own);build(ROOT,src,current,ownership=own)
            assert parent.read_bytes()==current.read_bytes()
            record['unchanged'][name]=sha(parent.read_bytes())
    a.output.write_text(json.dumps(record,indent=2,sort_keys=True)+'\n')

if __name__=='__main__':main()
