#!/usr/bin/env python3
"""Compare an actual mesh with a same-size no-fill diagnostic control."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shlex
import struct
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REAL = runpy.run_path(str(HERE/'bench_real.py'))
TERRAIN = REAL['TERRAIN']


def degenerate_faces(mesh):
    """Keep each face's first vertex and color; collapse the other two indices."""
    _,_,_,nv,nt,_ = struct.unpack_from('<6q',mesh)
    out = bytearray(mesh)
    start = 48+24*nv
    for at in range(start,start+32*nt,32):
        index = struct.unpack_from('<q',out,at)[0]
        struct.pack_into('<qq',out,at+8,index,index)
    return bytes(out)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs',type=Path,help='directory with FlightHelmet.gltf and FlightHelmet.bin')
    p.add_argument('--runs',type=int,default=36)
    p.add_argument('--output',required=True,type=Path)
    args = p.parse_args()
    if not 3<=args.runs<=100: p.error('runs must be 3..100')
    gltf,buff = [args.inputs/n for n in ('FlightHelmet.gltf','FlightHelmet.bin')]
    whole,nv,nt = REAL['helmet'](gltf,buff)
    control = degenerate_faces(whole)
    _,w,h,_,_,views = struct.unpack_from('<6q',whole)
    blank = bytes(w*h*views*8)
    fixture,expected = TERRAIN['fixture']()
    common = [(fixture,expected,TERRAIN['checksum'](expected))]
    with tempfile.TemporaryDirectory() as td:
        d=Path(td)
        desc={}
        for name,data,oracle in [('full',whole,None),('degenerate',control,(blank,'0'))]:
            desc[name],_ = REAL['compare']('mesh',data,oracle,common,ROOT/'niral.py',
                                          d,args.runs,('niral','rust'))
    payload = {
        'platform':platform.platform(),'logical_cpus':sorted(os.sched_getaffinity(0)),
        'cpu':next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines()
                    if s.startswith('model name')),platform.processor()),
        'rustc':REAL['command']([*shlex.split(os.environ.get('RUSTC','rustc')),'-vV']),
        'vertex_count':nv,'triangle_count_for_each_view':nt,'views':views,
        'model_sha256':{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (gltf,buff)},
        'driver_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'scope':'Whole-process control, not an isolated or directly subtractable phase timer. The degenerate mesh keeps input sizes, projection, index checks and checksum work; vertex locality, rasterizer branches and pixels written differ.',
        **desc}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(payload,indent=2)+'\n')
    print(json.dumps({k:v['median_ms'] for k,v in desc.items()},indent=2))


if __name__=='__main__':
    main()
