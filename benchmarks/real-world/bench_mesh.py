#!/usr/bin/env python3
"""Paired raster benchmark with compiler-only and source-only controls."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import random
import runpy
import shlex
import os
import statistics
import struct
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REAL = runpy.run_path(str(HERE/'bench_real.py'))
TERRAIN, RUN, ORDERS = (REAL[k] for k in ('TERRAIN','command','ORDERS'))
REPO = HERE.parents[1]


def checksum(data):
    return TERRAIN['checksum'](data)


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pixel_oracle_fixture(wide=False):
    """Brute-force sample centers without a bounding box or edge stepping."""
    rng = random.Random(172)
    w,h = (96,40) if wide else (16,13)
    spread_x,spread_y=(840,350) if wide else (240,210)
    pts = [(rng.randint(-spread_x,spread_x),rng.randint(-spread_y,spread_y),rng.randint(-100,100)) for _ in range(81)]
    # One tiny front-facing triangle around view 0 pixel (8,6), followed by
    # the same-depth face in reverse winding. The first color must win.
    i = len(pts)
    pts.extend([(4,-1,0),(12,-1,0),(8,-8,0)])
    tri = [(i,i+1,i+2,0x335599),(i+2,i+1,i,0xFFFFFF)]
    tri.extend((*rng.sample(range(i),3),rng.randrange(1<<24)) for _ in range(34))
    if wide:
        # Long shallow triangles with centers exactly on a common edge.
        # Include width 31/32/33 in view zero and both windings.
        for width in (31,32,33,95):
            j=len(pts);left=-8*w+8;right=left+16*(width-1)
            pts.extend([(left,8,0),(right,8,0),(right,-40,0),(left,-40,0)])
            tri.extend([(j,j+1,j+2,0x113355),(j+3,j+2,j,0x775533)])
    tri.extend([(0,0,1,42),(2,2,2,55)])
    cameras = ((256,0),(217,136),(183,-179))

    def div(a,b):
        return a//b if a>=0 else -((-a)//b)

    def edge(a,b,p):
        return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])

    def covered(e,a,b):
        return e>0 or (e==0 and (b[1]<a[1] or (b[1]==a[1] and b[0]>a[0])))

    fully_rendered=[]
    counts={'color_writes':0,'same_depth':0,'degenerate':0,'opposite_winding':0}
    for cos,sin in cameras:
        projected=[]
        for x,y,z in pts:
            xx,zz=div(x*cos-z*sin,256),div(x*sin+z*cos,256)
            projected.append((w*8+xx,h*8+div(3*zz,5)-y,65536+2*zz-y))
        frame = [0]*(w*h)
        for i,j,k,c in tri:
            a,b,d=projected[i],projected[j],projected[k]
            area=edge(a,b,d)
            if area==0:
                counts['degenerate']+=1
                continue
            if area<0:
                counts['opposite_winding']+=1
                b,d=d,b
                area=-area
            for y in range(h):
                for x in range(w):
                    center=(16*x+8,16*y+8)
                    p,q,r=edge(b,d,center),edge(d,a,center),edge(a,b,center)
                    if not (covered(p,b,d) and covered(q,d,a) and covered(r,a,b)):
                        continue
                    dep=(p*a[2]+q*b[2]+r*d[2])//area
                    old=frame[y*w+x]
                    if old and dep==old>>24:
                        counts['same_depth']+=1
                    if old==0 or dep<old>>24:
                        frame[y*w+x]=(dep<<24)|c
                        counts['color_writes']+=1
        fully_rendered.extend(frame)
    assert all(counts.values())
    return TERRAIN['encode'](w,h,pts,tri,cameras),TERRAIN['words'](*fully_rendered),counts


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs',type=Path,help='directory with FlightHelmet.gltf and FlightHelmet.bin')
    p.add_argument('--reference-root',required=True,type=Path,help='checkout of the previous compiler and rasterizer')
    p.add_argument('--runs',type=int,default=36)
    p.add_argument('--compiler-only',action='store_true',help='require identical renderer sources and benchmark one Rust build')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--prove-indexed-records',action='store_true',help='enable the experimental affine record proof on the candidate compiler only')
    a=p.parse_args()
    if not 3<=a.runs<=100: p.error('runs must be 3..100')
    base=a.reference_root.resolve()
    old=base/'benchmarks/terrain'
    new=REPO/'benchmarks/terrain'
    rustc=shlex.split(os.environ.get('RUSTC','rustc'))
    old_compiler,new_compiler=base/'niral.py',REPO/'niral.py'
    old_n,new_n=old/'terrain.nr',new/'terrain.nr'
    old_r,new_r=old/'terrain.rs',new/'terrain.rs'
    with tempfile.TemporaryDirectory() as work:
        td=Path(work)
        variants={
          'niral_previous':(old_compiler,old_n),
          'niral_compiler_only':(new_compiler,old_n),
          'niral_raster_only':(old_compiler,new_n),
          'niral_both':(new_compiler,new_n),
          'rust_previous':(None,old_r),
          'rust_new':(None,new_r),
        }
        if a.compiler_only:
            if old_n.read_bytes()!=new_n.read_bytes() or old_r.read_bytes()!=new_r.read_bytes():
                p.error('--compiler-only requires identical rasterizer sources')
            for key in ('niral_compiler_only','niral_raster_only','rust_previous'):
                del variants[key]
        for name,(compiler,source) in variants.items():
            dest=td/name
            if compiler:
                flags=['--prove-indexed-records'] if a.prove_indexed_records and compiler==new_compiler else []
                RUN([sys.executable,compiler,'build',source,'-O','3','-o',dest,*flags])
            else:
                RUN([*rustc,'--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64',source,'-o',dest])
        model_paths=[a.inputs/x for x in ('FlightHelmet.gltf','FlightHelmet.bin')]
        mesh,nv,nt=REAL['helmet'](*model_paths)
        terrain=TERRAIN['terrain'](960,600,128,20261221)
        inputs={'helmet':mesh,'terrain':terrain}
        fi,tiny=TERRAIN['fixture']()
        brute,brute_pixels,counts=pixel_oracle_fixture()
        wide,wide_pixels,wide_counts=pixel_oracle_fixture(wide=True)
        results={}
        for name,(data,expected) in {'reviewed_4x4':(fi,tiny),'brute_force_small':(brute,brute_pixels),'brute_force_wide':(wide,wide_pixels),
                                     **{k:(v,None) for k,v in inputs.items()}}.items():
            src,dest=td/'input.bin',td/'output.bin'
            src.write_bytes(data)
            if expected is None:
                RUN([td/('rust_new' if a.compiler_only else 'rust_previous'),src,dest])
                expected=dest.read_bytes()
                if len(expected)!=960*600*3*8:
                    raise ValueError('unexpected render dimensions')
            wanted=checksum(expected)
            for label in variants:
                dest.unlink(missing_ok=True)
                if RUN([td/label,src,dest])!=wanted or dest.read_bytes()!=expected:
                    raise ValueError(f'{name}: pixel/depth mismatch in {label}')
            if name not in inputs:
                results[name]={'samples_verified':len(expected)//8,'exact':True}
                continue
            for label in variants:
                if RUN([td/label,src])!=wanted: raise ValueError('warm-up mismatch')
            times={k:[] for k in variants}
            for order in ORDERS(list(variants),a.runs):
                for label in order:
                    start=time.perf_counter_ns()
                    observed=RUN([td/label,src])
                    times[label].append((time.perf_counter_ns()-start)/1e6)
                    if observed!=wanted: raise ValueError('timed checksum mismatch')
            previous=times['niral_previous']
            results[name]={
              'source_bytes':len(data), 'input_sha256':hashlib.sha256(data).hexdigest(),
              'samples_verified':len(expected)//8,'output_sha256':hashlib.sha256(expected).hexdigest(),
              'checksum':wanted,'exact':True,'median_ms':{k:statistics.median(v) for k,v in times.items()},
              'paired_over_previous_niral':{k:statistics.median(x/y for x,y in zip(v,previous)) for k,v in times.items()},
              'paired_both_over_new_rust':statistics.median(x/y for x,y in zip(times['niral_both'],times['rust_new'])),
              'measurements_ms':times
            }
    results['brute_force_small']['oracle_coverage']=counts
    results['brute_force_wide']['oracle_coverage']=wide_counts
    output={'candidate_flags':['--prove-indexed-records'] if a.prove_indexed_records else [],'platform':platform.platform(),'logical_cpus':sorted(os.sched_getaffinity(0)),
            'cpu':next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines()
                        if s.startswith('model name')),platform.processor()),
            'rustc':RUN([*rustc,'-vV']),'runs':a.runs,
            'scope':'Includes process start, file read, projection, rasterization and checksum; excludes validation output writes and builds.',
            'mesh_vertices':nv,'mesh_triangles':nt,
            'sha256':{'driver':hash_file(Path(__file__)),
                      'model':{p.name:hash_file(p) for p in model_paths},
                      'variants':{k:hash_file(v[1]) for k,v in variants.items()},
                      'previous_compiler':{p.name:hash_file(p) for p in sorted(base.glob('*.py'))},
                      'candidate_compiler':{p.name:hash_file(p) for p in sorted(REPO.glob('*.py'))}},
            **results}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(output,indent=2)+'\n')
    print(json.dumps({name:results[name]['median_ms'] for name in inputs},indent=2))


if __name__=='__main__':
    main()
