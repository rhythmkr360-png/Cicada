#!/usr/bin/env python3
"""Compare exact outputs and (optionally) paired native elapsed times."""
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

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
BASELINE='07de1350cc5617516778fe378d64102d3b3c24de'
RECORDS=ROOT/'benchmarks/fresh-buffer-stores'

def run(*cmd):
    return subprocess.run(list(map(str,cmd)),capture_output=True,check=True,timeout=120).stdout

def sha(v):return hashlib.sha256(v).hexdigest()
def executable_segments(f):
    # ELF64 little-endian x86-64: sum executable PT_LOAD file sizes, not
    # page alignment or data segments. Includes code + RX headers/constants.
    b=f.read_bytes();assert b[:6]==b'\x7fELF\x02\x01'
    at=struct.unpack_from('<Q',b,32)[0];stride,n=struct.unpack_from('<HH',b,54)
    total=0
    for j in range(n):
        typ,flags,_,_,_,filesz,_,_=struct.unpack_from('<IIQQQQQQ',b,at+j*stride)
        if typ==1 and flags&1:total+=filesz
    return total
def compiler(repo,src,out,*flags):
    common=('build',src,'--ownership','checked','-O3','-o',out)
    run(sys.executable,repo/'cicada.py',*common,*flags)
    return json.loads(run(sys.executable,repo/'cicada.py','opt-report',src,'--ownership','checked','-O3',*flags))['counts']
def cpp(src,out):
    run('g++','-O3','-std=c++17','-march=x86-64','-fno-fast-math','-ffp-contract=off',src,'-o',out)

def expected_records():
    valid=[k for k in range(60000) if k%7!=0]
    fields=(len(valid),sum(k%2048*.125-48 for k in valid),sum(k%101*.5 for k in valid),
            sum(k*17+3 for k in valid),sum(valid))
    return ''.join(f'{v:.17g}\n' if isinstance(v,float) else f'{v}\n' for v in fields).encode()

def time_(bins,want,cpu,rounds):
    def invoke(k,timed=False):
        cmd=['taskset','-c',str(cpu),str(bins[k])]
        start=time.perf_counter_ns();res=run(*cmd);elapsed=(time.perf_counter_ns()-start)/1e6
        assert res==want,(k,res)
        return elapsed
    for _ in range(3):
        for k in bins:invoke(k)
    rows=[];rng=random.Random(cpu)
    for _ in range(rounds):
        keys=list(bins);rng.shuffle(keys);rows.append({k:invoke(k,True) for k in keys})
    return dict(cpu=cpu,rounds=rounds,rows_ms=rows,
                median_ms={k:statistics.median(row[k] for row in rows) for k in bins},
                paired_parent_over_candidate=statistics.median(row['parent']/row['candidate'] for row in rows),
                candidate_wins=sum(row['candidate']<row['parent'] for row in rows))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True,help='exact checkout of '+BASELINE)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--cpus',nargs='+',type=int,default=[])
    p.add_argument('--rounds',type=int,default=32)
    p.add_argument('--candidate-option',action='append',default=[],help='optional compiler ablation flag')
    a=p.parse_args();parent=a.baseline.resolve()
    if (parent/'.git').exists():
        if run('git','-C',parent,'rev-parse','HEAD').decode().strip()!=BASELINE:
            raise SystemExit('baseline must be '+BASELINE)
    if a.rounds<1 or any(cpu not in os.sched_getaffinity(0) for cpu in a.cpus):
        raise SystemExit('choose positive rounds and available CPU IDs')
    names=['niral.py','native_x64.py','typed_x64.py','runtime_x64.py','fresh_buffer_stores.py','fixed_buffer_regions.py']
    receipt=dict(baseline=BASELINE,cpp_version=run('g++','--version').decode().splitlines()[0],
                 candidate_options=a.candidate_option,
                 compiler_sha256={k:sha((ROOT/k).read_bytes()) for k in names},
                 note='Compiled elapsed time includes process startup/handle runtime. C++ record code uses real calloc/free but not Cicada checked handle table.',
                 workloads={})
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        for kind,src,ref in (
            ('room',ROOT/'benchmarks/extra-fp-registers/room-explicit.cicada',ROOT/'benchmarks/reflective-room/room.cpp'),
            ('records',RECORDS/'records.cicada',RECORDS/'records.cpp'),
        ):
            w=d/kind;w.mkdir();bins={k:w/k for k in ('parent','candidate','cpp')}
            old=compiler(parent,src,bins['parent']);new=compiler(ROOT,src,bins['candidate'],*a.candidate_option)
            cpp(ref,bins['cpp'])
            value=dict(source_sha256=sha(src.read_bytes()),cpp_sha256=sha(ref.read_bytes()),
                       binary_sha256={k:sha(f.read_bytes()) for k,f in bins.items()},
                       binary_bytes={k:f.stat().st_size for k,f in bins.items()},
                       executable_segment_bytes={k:executable_segments(f) for k,f in bins.items()},
                       counts={k:new.get(k,0) for k in ('fixed_buffer_regions','fixed_buffer_region_accesses','fixed_buffer_region_nodes')})
            assert not old.get('fixed_buffer_regions') and value['counts']['fixed_buffer_region_accesses']>=3
            if kind=='room':
                text=src.read_text();tail='total+=r*65536+g*256+b;}}!total;^0;}'
                assert text.count(tail)==1
                pix=w/'pixels.cicada';pix.write_text(text.replace(tail,'total+=r*65536+g*256+b;!r,g,b;}}^0;}'))
                for k,repo,flags in (('parent',parent,[]),('candidate',ROOT,a.candidate_option)):
                    compiler(repo,pix,w/(k+'-pixels'),*flags)
                imgs=[run(w/'parent-pixels'),run(w/'candidate-pixels'),run(bins['cpp'],'--pixels')]
                assert imgs[0]==imgs[1]==imgs[2]
                rgb=bytes(map(int,imgs[0].split()));assert len(rgb)==64000*3
                checksum=sum((rgb[i]<<16)+(rgb[i+1]<<8)+rgb[i+2] for i in range(0,len(rgb),3))
                want=f'{checksum}\n'.encode();value.update(pixels=64000,rgb_sha256=sha(rgb))
            else:want=expected_records()
            for f in bins.values():assert run(f)==want
            value.update(exact_output=want.decode(),timings=[time_(bins,want,cpu,a.rounds) for cpu in a.cpus])
            receipt['workloads'][kind]=value
            print(kind,'exact:',value['counts'],[(v['cpu'],v['median_ms']) for v in value['timings']],flush=True)
    a.output.write_text(json.dumps(receipt,indent=2,sort_keys=True)+'\n')

if __name__=='__main__':main()
