#!/usr/bin/env python3
"""Exactly verify voxel face masks, then interleave Niral/Rust serial and scoped jobs."""
import argparse, functools, hashlib, json, os, platform, random, shlex, statistics, struct, subprocess, sys, tempfile, time
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
MASK=(1<<64)-1
def signed(x):
    x &= MASK
    return x-(1<<64) if x>=1<<63 else x
@functools.lru_cache(maxsize=200000)
def height(x,z,seed):
    gx,tx=divmod(x,8);gz,tz=divmod(z,8)
    def at(a,b):
        v=(a*127+b*311+seed*17)%65521
        return (v*v*59+v*31+7)%251
    # Weighted sum of all four independent lattice corners.
    u=sum(at(gx+i,gz+j)*wx*wz for i,wx in enumerate((8-tx,tx)) for j,wz in enumerate((8-tz,tz)))
    return 3+(u//64)*23//251
def oracle_cell(i,seed):
    c,l=divmod(i,4096);lz,plane=divmod(l,256);ly,lx=divmod(plane,16)
    cz,tile=divmod(c,16);cy,cx=divmod(tile,8)
    x,y,z=32+16*cx+lx,16*cy+ly,32+16*cz+lz
    def solid(x,y,z):return y>=0 and y<=height(x,z,seed)
    if not solid(x,y,z):return 0
    return 64+sum(1<<bit for bit,(dx,dy,dz) in enumerate(((-1,0,0),(1,0,0),(0,-1,0),(0,1,0),(0,0,-1),(0,0,1))) if not solid(x+dx,y+dy,z+dz))
def oracle(n,reps,seed):
    frame=bytearray(n*8);digest=seen=occupied=faces=0
    for r in range(reps):seen=signed(seen*31+oracle_cell(r%n,seed+r))
    for i in range(n):
        val=oracle_cell(i,seed+reps-1);struct.pack_into('<q',frame,i*8,val)
        digest=signed(digest*31+val);occupied+=bool(val&64);faces+=(val&63).bit_count()
    return bytes(frame),f'{seen}\n{digest}',{'occupied_voxels':occupied,'exposed_unit_faces':faces}
def topology():
    system={}
    for row in Path('/proc/cpuinfo').read_text().split('\n\n'):
        cpu=dict(x.split(':',1) for x in row.splitlines() if ':' in x)
        cpu={k.strip():v.strip() for k,v in cpu.items()}
        if 'processor' in cpu:system[int(cpu['processor'])]=(cpu.get('physical id'),cpu.get('core id'))
    return system
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--rounds',type=int,default=16);a.add_argument('--output',required=True,type=Path);a=a.parse_args()
    if not 3<=a.rounds<=80:raise ValueError('rounds must be 3..80')
    allowed=sorted(os.sched_getaffinity(0));top=topology();cores=[]
    for c in allowed:
        if top.get(c,(None,None)) not in [top.get(k) for k in cores] and top.get(c,(None,None))!=(None,None):cores.append(c)
    if len(cores)<8:cores=allowed
    levels=[w for w in (0,1,2,4,8) if w<=len(cores)]
    labels=[(l,w) for l in ('niral','rust') for w in levels]
    sha=lambda data:hashlib.sha256(data).hexdigest()
    rust=shlex.split(os.environ.get('RUSTC','rustc'))
    def run(c):return subprocess.run(list(map(str,c)),text=True,capture_output=True,check=True,timeout=120).stdout.strip()
    report={'scope':'Whole process including input, output buffer allocation, generation + exposure checks, and final checksum; excludes writing validation images. Tiny map repeats amortize process launch.', 'rounds':a.rounds,'warmups':2,'ordering':'seeded permutations of all variants in every round, same-round ratios','platform':platform.platform(),'glibc':platform.libc_ver(),'rustc':run([*rust,'-vV']),'worker_levels':levels,'affinity_masks':{w:cores[:max(1,w)] for w in levels}, 'host_visible_cpu_core_ids':{c:top.get(c) for c in allowed},'root_affinity':allowed,'hashes':{p.name:sha(p.read_bytes()) for p in (HERE/'chunks.nr',HERE/'chunks.rs',Path(__file__),ROOT/'parallel_runtime.py',ROOT/'parallel_jobs.py')},'cases':{}}
    with tempfile.TemporaryDirectory() as td:
        t=Path(td); nb=t/'niral';rb=t/'rust'; cfg=t/'control';out=t/'out'
        run([sys.executable,ROOT/'niral.py','build',HERE/'chunks.nr','-O','3','-o',nb]);run([*rust,'--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64',HERE/'chunks.rs','-o',rb])
        for name,n,reps in [('tiny',64,64),('chunks',128*4096,1)]:
            seed=731;expected,wanted,counts=oracle(n,reps,seed)
            def take(lang,w,verify=False):
                cfg.write_bytes(struct.pack('<4q',n,seed,w,reps))
                os.sched_setaffinity(0,cores[:max(1,w)])
                if verify:out.unlink(missing_ok=True)
                cmd=[nb if lang=='niral' else rb,cfg]+([out] if verify else [])
                start=time.perf_counter_ns();check=run(cmd);elapsed=(time.perf_counter_ns()-start)/1e6
                if check!=wanted or verify and out.read_bytes()!=expected:raise ValueError(f'{name} {lang} {w}: oracle mismatch')
                return elapsed
            try:
                for l,w in labels:take(l,w,True)
                samples={l:{w:[] for w in levels} for l in ('niral','rust')}
                rnd=random.Random(3708816)
                for i in range(2+a.rounds):
                    order=labels.copy();rnd.shuffle(order)
                    for l,w in order:
                        v=take(l,w)
                        if i>=2:samples[l][w].append(v)
            finally:os.sched_setaffinity(0,allowed)
            summary={}
            for l,groups in samples.items():
                summary[l]={}
                for w,values in groups.items():
                    summary[l][w]={'median_ms':statistics.median(values),'median_us_per_map':statistics.median(values)*1000/reps,
                        'paired_speedup_over_serial':statistics.median(a/b for a,b in zip(groups[0],values)),
                        'paired_speedup_over_one_worker':statistics.median(a/b for a,b in zip(groups[1],values))}
            report['cases'][name]={'cells':n,'repetitions_per_process':reps,'seed':seed,'exact_words_per_mode':n,'output_sha256':sha(expected),'checksums':wanted.splitlines(),**counts,'summary':summary,'measurements_ms':samples}
            print(name,json.dumps(summary),flush=True)
    a.output.write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':main()
