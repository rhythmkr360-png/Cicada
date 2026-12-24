#!/usr/bin/env python3
"""Compare native Niral/Rust on real CSV, photo and indexed model inputs."""
from __future__ import annotations

import argparse
import csv
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import platform
import runpy
import shlex
import os
import statistics
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TERRAIN = runpy.run_path(str(HERE.parent / 'terrain/bench_terrain.py'))
ORDERS = runpy.run_path(str(HERE.parent / '3d/bench_scene.py'))['round_orders']
PHOTO_SIZE = (960, 640)
MESH_SIZE = (960, 600)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def photo_oracle(rgba):
    out = bytearray(rgba)
    total = 0
    for i in range(0, len(rgba), 4):
        r, g, b = rgba[i:i+3]
        luma = (77*r + 150*g + 29*b + 128) // 256
        out[i:i+3] = bytes((luma,)*3)
        total += luma
    return bytes(out), str(total)


def catalog_oracle(raw):
    bins = [[0, 0, 0] for _ in range(12)]
    for row in csv.DictReader(io.StringIO(raw.decode('utf-8'), newline='')):
        month = int(row['time'][5:7])
        magnitude = Decimal(row['mag']) * 100
        if not 1 <= month <= 12 or magnitude < 0 or magnitude != int(magnitude):
            raise ValueError('catalog must use valid months and nonnegative hundredths')
        bucket = bins[month-1]
        bucket[0] += 1
        bucket[1] += magnitude >= 600
        bucket[2] += int(magnitude)
    return b''.join(struct.pack('<qqq', *b) for b in bins), str(sum(b[2] for b in bins)), bins


def helmet(gltf_path, bin_path):
    """Load flat indexed meshes from this particular glTF sample, not all glTF."""
    scene = json.loads(gltf_path.read_bytes())
    body = bin_path.read_bytes()
    if len(scene['buffers']) != 1 or scene['buffers'][0]['byteLength'] != len(body):
        raise ValueError('expected Flight Helmet geometry buffer')
    allowed = {'mesh', 'name'}
    if any(set(n) - allowed for n in scene['nodes']):
        raise ValueError('sample changed: this importer only supports identity nodes')
    active = scene['scenes'][scene.get('scene', 0)]['nodes']
    palette = (0x475A5F, 0x857552, 0x60848A, 0x9BACA8, 0x704434, 0xA7BCB9)
    if len(active) != len(palette):
        raise ValueError('sample changed: expected six mesh nodes')

    def accessor(number, ty, code, count_components, fmt):
        a = scene['accessors'][number]
        v = scene['bufferViews'][a['bufferView']]
        if a['componentType'] != code or a['type'] != ty or 'sparse' in a or v.get('buffer', 0) != 0:
            raise ValueError('unexpected sample accessor')
        unit = struct.calcsize('<'+fmt*count_components)
        start = v.get('byteOffset', 0) + a.get('byteOffset', 0)
        stride = v.get('byteStride', unit)
        end = start + stride*(a['count']-1) + unit
        if start < 0 or stride < unit or end > v.get('byteOffset', 0) + v['byteLength'] or end > len(body):
            raise ValueError('unexpected sample buffer bounds')
        return [struct.unpack_from('<'+fmt*count_components, body, start + stride*i) for i in range(a['count'])]

    points, faces = [], []
    for node, color in zip(active, palette):
        for prim in scene['meshes'][scene['nodes'][node]['mesh']]['primitives']:
            if prim.get('mode', 4) != 4:
                raise ValueError('sample changed: expected triangles')
            at = len(points)
            pos = accessor(prim['attributes']['POSITION'], 'VEC3', 5126, 3, 'f')
            ix = [x[0] for x in accessor(prim['indices'], 'SCALAR', 5123, 1, 'H')]
            if len(ix) % 3 or max(ix) >= len(pos):
                raise ValueError('unexpected sample index')
            points.extend(pos)
            faces.extend((at+a, at+b, at+c, color) for a,b,c in zip(ix[::3],ix[1::3],ix[2::3]))
    lo, hi = zip(*((min(axis), max(axis)) for axis in zip(*points)))
    center = [(a+b)/2 for a,b in zip(lo,hi)]
    scale = MESH_SIZE[1]*10 / max(b-a for a,b in zip(lo,hi))
    points = [tuple(round((v-c)*scale) for v,c in zip(p,center)) for p in points]
    return TERRAIN['encode'](*MESH_SIZE, points, faces, TERRAIN['CAMERAS']), len(points), len(faces)


def command(argv, check=True):
    p = subprocess.run(list(map(str,argv)), capture_output=True, text=True, timeout=120)
    if check and p.returncode:
        raise RuntimeError(f'{Path(argv[0]).name} failed ({p.returncode}): {p.stderr.strip()}')
    return p.stdout.strip() if check else p


def compare(name, binary_input, oracle, fixtures, compiler, td, runs, variants):
    src = HERE if name != 'mesh' else HERE.parent / 'terrain'
    stem = name if name != 'mesh' else 'terrain'
    rustc = shlex.split(os.environ.get('RUSTC', 'rustc'))
    cc_flags = ['--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64','-D','warnings']
    exes = {k: td/(name+'-'+k) for k in variants}
    for k, exe in exes.items():
        if k == 'rust':
            command([*rustc,*cc_flags,src/(stem+'.rs'),'-o',exe])
        else:
            command([sys.executable,compiler,'build',src/(stem+'.nr'),'-O','3','-o',exe,
                     *(['--prove-division-ranges'] if k=='niral-proof' else [])])
    inp = td/(name+'.input')
    inp.write_bytes(binary_input)
    for i,(data, expected, summary) in enumerate(fixtures):
        fixture_in = td/(name+f'-fixture-{i}')
        fixture_in.write_bytes(data)
        for k, exe in exes.items():
            dest = td/(name+'-fixture.out')
            dest.unlink(missing_ok=True)
            if summary is None:
                if command([exe,fixture_in,dest],False).returncode != 2:
                    raise ValueError(f'{k}: {name} malformed fixture not rejected')
            elif command([exe,fixture_in,dest]) != summary or dest.read_bytes()!=expected:
                raise ValueError(f'{k}: {name} independent fixture mismatch')
    outputs, totals = {}, {}
    for k,exe in exes.items():
        out = td/(name+'-'+k+'.out')
        totals[k] = command([exe,inp,out])
        outputs[k] = out.read_bytes()
    expected, summary = oracle if oracle is not None else (outputs['rust'],TERRAIN['checksum'](outputs['rust']))
    if any(outputs[k] != expected or totals[k] != summary for k in variants):
        raise ValueError(f'{name}: full output differs')
    for exe in exes.values():
        if command([exe,inp]) != summary:
            raise ValueError('checksum without output file differs')
    times = {k: [] for k in variants}
    for order in ORDERS(list(variants), runs):
        for k in order:
            ts = time.perf_counter_ns()
            v = command([exes[k],inp])
            times[k].append((time.perf_counter_ns()-ts)/1e6)
            if v != summary:
                raise ValueError('timed checksum differs')
    return {
        'input_bytes': len(binary_input), 'input_sha256': sha(binary_input),
        'output_bytes_verified': len(expected), 'output_sha256': sha(expected), 'checksum': summary,
        'fixture_count': len(fixtures), 'exact': True, 'runs': runs,
        'median_ms': {k: statistics.median(v) for k,v in times.items()},
        'niral_over_rust_paired_median': {k: statistics.median(a/b for a,b in zip(times[k], times['rust']))
                                        for k in variants if k != 'rust'},
        'measurements_ms': times,
        'executable_bytes': {k: exe.stat().st_size for k,exe in exes.items()},
        'source_sha256': {ext: sha((src/(stem+ext)).read_bytes()) for ext in ('.nr','.rs')},
    }, expected


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs',type=Path,help='directory with usgs.csv, photo, FlightHelmet.gltf and FlightHelmet.bin')
    p.add_argument('--photo',default='blue-marble.jpg',help='photo filename in the input directory')
    p.add_argument('--runs',default=32,type=int)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    if not 3<=args.runs<=100:
        p.error('runs must be 3..100')
    # Decode/rescale once and pass the same bytes to each compiled executable.
    from PIL import Image, __version__ as pillow_version
    photo_path=args.inputs/args.photo
    with Image.open(photo_path) as source:
        source_size=source.size
        w,h=source.size
        image=source.convert('RGBA')
        if w>PHOTO_SIZE[0] or h>PHOTO_SIZE[1]:
            image.thumbnail(PHOTO_SIZE,Image.Resampling.LANCZOS)
        photo=image.tobytes()
        photo_size=image.size
    cat=(args.inputs/'usgs.csv').read_bytes()
    models=[args.inputs/x for x in ('FlightHelmet.gltf','FlightHelmet.bin')]
    mesh, vertices, triangles=helmet(*models)
    want=photo_oracle(photo)
    csv_out, csv_sum, summary=catalog_oracle(cat)
    tiny_img=bytes([255,0,0,9,0,255,0,17,0,0,255,42,255,255,255,255])
    tiny_csv=b'time,latitude,longitude,depth,mag,place\r\n2023-01-01T00:00Z,0,0,1,6.04,"Place, Country"\r\n2023-12-31T00:00Z,0,0,1,4.5,Town'
    tiny_csv_out,tiny_csv_sum,_=catalog_oracle(tiny_csv)
    shape,want_shape=TERRAIN['fixture']()
    variants=('niral','rust','niral-proof')
    args.output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        td=Path(d)
        cv,_=compare('earthquakes',cat,(csv_out,csv_sum),
                      [(tiny_csv,tiny_csv_out,tiny_csv_sum),(tiny_csv.replace(b'6.04',b'6.004'),None,None)],
                      REPO/'niral.py',td,args.runs,variants)
        gray, photo_render=compare('grayscale',photo,want,[(tiny_img,*photo_oracle(tiny_img)),(b'aaa',None,None)],
                                   REPO/'niral.py',td,args.runs,variants)
        raster, rendered=compare('mesh',mesh,None,[(shape,want_shape,TERRAIN['checksum'](want_shape))],
                                 REPO/'niral.py',td,args.runs,variants)
    if len(rendered) != MESH_SIZE[0]*MESH_SIZE[1]*len(TERRAIN['CAMERAS'])*8:
        raise ValueError('invalid renderer output dimensions')
    raster.update(vertices=vertices,triangles=triangles,viewport=MESH_SIZE,
                  views=len(TERRAIN['CAMERAS']),source_file_sha256={p.name:sha(p.read_bytes()) for p in models},
                  view_coverage=TERRAIN['previews'](args.output,rendered,*MESH_SIZE,len(TERRAIN['CAMERAS'])))
    Image.frombytes('RGBA',photo_size,photo_render).save(args.output/'grayscale-preview.png')
    gray.update(source_dimensions=source_size,dimensions=photo_size,source_filename=photo_path.name,
                source_file_sha256=sha(photo_path.read_bytes()))
    cv.update(rows=sum(b[0] for b in summary),month_buckets=summary)
    payload={
        'platform':platform.platform(), 'pillow':pillow_version,
        'logical_cpus':sorted(os.sched_getaffinity(0)),
        'cpu':next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines()
                    if s.startswith('model name')),platform.processor()),
        'rustc':command([*shlex.split(os.environ.get('RUSTC','rustc')),'-vV']),
        'batch_scope':'single process and input read, native work and checksum; excludes asset extraction, decode, full output writes, and builds',
        'variants':{'niral':'Niral -O3','niral-proof':'Niral -O3 --prove-division-ranges',
                    'rust':'rustc -C opt-level=3 -C codegen-units=1 -C target-cpu=x86-64'},
        'niral_compiler_files_sha256':{p.name:sha(p.read_bytes()) for p in sorted(REPO.glob('*.py')) if not p.name.startswith('bench')},
        'driver_sha256':sha(Path(__file__).read_bytes()),
        'earthquakes':cv,'grayscale':gray,'mesh':raster}
    (args.output/'real-world.json').write_text(json.dumps(payload,indent=2)+'\n')
    print(json.dumps({name:payload[name]['median_ms'] for name in ('earthquakes','grayscale','mesh')},indent=2))


if __name__=='__main__':
    main()
