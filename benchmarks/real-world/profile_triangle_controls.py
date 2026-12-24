#!/usr/bin/env python3
"""Paired full-render and early-stop controls on the same actual triangle order."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import statistics
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PROFILE = runpy.run_path(str(HERE/'profile_mesh.py'))
REAL, RUN, ORDERS, TERRAIN = (PROFILE[k] for k in ('REAL','RUN','ORDERS','TERRAIN'))


def replace_once(src, old, new):
    if src.count(old) != 1:
        raise ValueError(f'control anchor missing or ambiguous: {old}')
    return src.replace(old, new, 1)


def control_source(src, lang, mode):
    if mode == 'full':
        return src
    # Keep actual view order and triangle index/colour checks. A single
    # diagnostic sum is stored after all triangle passes, not per fragment.
    # Retain the projection so its cost/cache setup is not intentionally
    # deleted from the validation-only control.
    if lang == 'niral':
        src = replace_once(src, ' $13:=0;', ' $25:=0;\n $13:=0;')
        call = '   @5($12,$13*$11,$3,$4,$10,$18,$19,$20,$21);'
        if mode == 'validate':
            src = replace_once(src, call, '   $25=$25+$18+$19+$20+$21;')
        elif mode == 'setup':
            pos = src.index(' # Many scanned meshes')
            end = src.index('\n}\n\n# @6', pos)
            src = src[:pos] + ' ^$21+$23+$24+$25+$26+$32+$33+$34+$41+$35+$36+$37+$38+$39+$40+$8;'+src[end:]
            src = replace_once(src, call, '   $25=$25+@5($12,$13*$11,$3,$4,$10,$18,$19,$20,$21);')
        src = replace_once(src, ' x4($10);x4($2);', ' x8($12,0,$25);\n x4($10);x4($2);')
    else:
        src = '#![allow(dead_code)]\n'+src
        src = replace_once(src,'    for (view, pixels)', '    let mut total = 0_i64;\n    for (view, pixels)')
        call = '            raster(pixels, w, h, projected[a as usize], projected[b as usize], projected[c as usize], color);'
        if mode == 'validate':
            src = replace_once(src, '        for tri in 0..nt', '        std::hint::black_box(&projected);\n        for tri in 0..nt')
            src = replace_once(src, call, '            total = total.wrapping_add(a+b+c+color);')
            src = replace_once(src,'for (view, pixels)','for (view, _pixels)')
        elif mode == 'setup':
            src = replace_once(src,'fn raster(out: &mut [i64]', 'fn raster(_out: &mut [i64]')
            src = replace_once(src,'color: i64) {\n    let mut area', 'color: i64) -> i64 {\n    let mut area')
            src = replace_once(src,'if area == 0 { return; }','if area == 0 { return 0; }')
            src = replace_once(src,'if x0 > x1 || y0 > y1 { return; }','if x0 > x1 || y0 > y1 { return 0; }')
            src = replace_once(src,'let mut depth_row =','let depth_row =')
            start = src.index('    if x0 == x1 && y0 == y1')
            end = src.index('\n}\n\nfn render', start)
            src = src[:start] + '    area+x0+y0+x1+y1+r0+r1+r2+depth_row+dy0+dy1+dy2+dx0+dx1+dx2+color'+src[end:]
            src = replace_once(src,call,'            total = total.wrapping_add(raster(pixels, w, h, projected[a as usize], projected[b as usize], projected[c as usize], color));')
        src = replace_once(src, '    Some(output)', '    output[0] = total;\n    Some(output)')
    return src


def reference_sum(data, mode):
    """Independent scalar oracle for the diagnostic sum, not a render."""
    magic,w,h,nv,nt,nc=struct.unpack_from('<6q',data)
    verts=list(struct.iter_unpack('<3q',data[48:48+24*nv]))
    face_offset=48+24*nv
    faces=list(struct.iter_unpack('<4q',data[face_offset:face_offset+32*nt]))
    cameras=list(struct.iter_unpack('<2q',data[face_offset+32*nt:]))
    if mode=='validate':
        return sum(sum(f) for f in faces)*nc
    def div(n,d):
        return n//d if n>=0 else -((-n)//d)
    total=0
    def edge(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    for co,si in cameras:
        points=[]
        for x,y,z in verts:
            rx=div(x*co-z*si,256);rz=div(x*si+z*co,256)
            points.append((w*8+rx,h*8+div(3*rz,5)-y,65536+2*rz-y))
        for i,j,k,color in faces:
            a,b,c=points[i],points[j],points[k]
            area=edge(a,b,c)
            if not area: continue
            if area<0: b,c=c,b;area=-area
            x0=max(0,div(min(a[0],b[0],c[0])+7,16))
            y0=max(0,div(min(a[1],b[1],c[1])+7,16))
            x1=min(w-1,div(max(a[0],b[0],c[0])-8,16))
            y1=min(h-1,div(max(a[1],b[1],c[1])-8,16))
            if x0>x1 or y0>y1: continue
            sample=(x0*16+8,y0*16+8)
            edges=[(b,c),(c,a),(a,b)]
            raw=[edge(p,q,sample) for p,q in edges]
            depth=sum(n*v[2] for n,v in zip(raw,(a,b,c)))
            biased=[n-int(not(q[1]<p[1] or (q[1]==p[1] and q[0]>p[0]))) for n,(p,q) in zip(raw,edges)]
            total+=area+x0+y0+x1+y1+sum(biased)+depth+color
            total+=sum(p[1]-q[1]+q[0]-p[0] for p,q in edges)
    return ((total+(1<<63))%(1<<64))-(1<<63)


def benchmark(inputs, work, runs, small_expected):
    rustc=shlex.split(os.environ.get('RUSTC','rustc'))
    cc=shlex.split(os.environ.get('CC','gcc'))
    compiler=ROOT/'niral.py'
    original=ROOT/'benchmarks/terrain'
    clock=work/'clock.c';clock.write_text(PROFILE['CLOCK'])
    lib=work/'libphaseclock.so'
    RUN([*cc,'-std=c11','-D_POSIX_C_SOURCE=200809L','-O2','-Wall','-Wextra','-Werror','-fPIC','-shared',clock,'-o',lib])
    wrapper=work/'compile_profile.py'
    wrapper.write_text('import sys\nsys.path.insert(0,'+repr(str(ROOT))+')\n'+PROFILE['WRAPPER'])
    flags=['--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64','-D','warnings']
    exes={};counts={}
    modes=('validate','setup','full')
    for mode in modes:
        for lang,ext in (('niral','nr'),('rust','rs')):
            plain=(original/f'terrain.{ext}').read_text()
            # Mark original first, then alter control source. Reapply
            # Rust crate attribute before the marker's extern declaration.
            instrumented=PROFILE['mark_source'](plain,lang)
            source=work/f'{mode}.{ext}';source.write_text(control_source(instrumented,lang,mode))
            label=f'{mode}/{lang}'
            exe=work/f'{mode}-{lang}';exes[label]=exe
            if lang=='niral':
                RUN([sys.executable,wrapper,'build',source,'-O','3','-o',exe])
                counts[label]=json.loads(RUN([sys.executable,wrapper,'opt-report',source,'-O','3']))['counts']
            else:
                RUN([*rustc,*flags,source,'-L',str(work),'-l','dylib=phaseclock','-o',exe])
    ref=work/'unmodified-rust';RUN([*rustc,*flags,original/'terrain.rs','-o',ref])
    env={**os.environ,'LD_PRELOAD':str(lib),'LD_LIBRARY_PATH':str(work)}

    def execute(label, src, views, dst=None):
        p=subprocess.run([exes[label],src]+([dst] if dst else []),capture_output=True,text=True,env=env,check=True,timeout=120)
        return p.stdout.strip(), PROFILE['duration'](p.stderr,views)

    # Each control must still reject malformed records; changing the
    # diagnostic output does not relax input validation.
    sample=inputs['small']
    nv=struct.unpack_from('<q',sample,24)[0];face_offset=48+24*nv
    bad=work/'bad.bin'
    for field,value in ((0,-1),(1,nv),(2,1<<62),(3,-1),(3,1<<24)):
        corrupt=bytearray(sample);struct.pack_into('<q',corrupt,face_offset+8*field,value)
        bad.write_bytes(corrupt)
        for label,exe in exes.items():
            result=subprocess.run([exe,bad],capture_output=True,env=env,timeout=5)
            if result.returncode!=2:
                raise ValueError(f'{label} accepted invalid triangle data')

    results={}
    for key,data in inputs.items():
        src=work/'mesh.bin';src.write_bytes(data)
        _,w,h,_,_,views=struct.unpack_from('<6q',data)
        dst=work/'frame.bin'
        truth=RUN([ref,src,dst])
        full=dst.read_bytes()
        if key=="small" and full!=small_expected:
            raise ValueError("full control differs from independent pixel oracle")
        expected={}
        for mode in modes:
            if mode=='full':
                expected[mode]=full
            else:
                # Only sample zero contains the diagnostic digest.
                expected[mode]=struct.pack('<q',reference_sum(data,mode))+bytes(8*(w*h*views-1))
        checks={}
        for label in exes:
            mode=label.split('/')[0]
            output, times=execute(label,src,views,dst)
            if dst.read_bytes()!=expected[mode]:
                raise ValueError(f'{key}: {label} exact diagnostic/output differs')
            if mode=='full' and output!=truth:
                raise ValueError(f'{key}: full checksum mismatch')
            if mode in checks and checks[mode]!=output:
                raise ValueError(f'{key}: checksum mismatch {label}')
            checks[mode]=output
        rows={label:[] for label in exes}
        for order in ORDERS(list(exes),runs+6):
            for label in order:
                output,times=execute(label,src,views)
                if output!=checks[label.split('/')[0]]:
                    raise ValueError('timed checksum mismatch')
                rows[label].append(times)
        reports={label:{k:[x[k] for x in rows[label][6:]] for k in rows[label][0]} for label in exes}
        results[key]={'input_sha256':hashlib.sha256(data).hexdigest(),
                      'result_sha256':{mode:hashlib.sha256(v).hexdigest() for mode,v in expected.items()},
                      'diagnostic_sums':{m:struct.unpack_from('<q',v)[0] for m,v in expected.items() if m!='full'},
                      'exact_samples':len(full)//8,
                      'measurements_ms':reports,
                      'median_ms':{k:{m:statistics.median(v) for m,v in t.items()} for k,t in reports.items()},
                      'paired_triangle_gap_ms':{mode:statistics.median(n-r for n,r in zip(
                          reports[f'{mode}/niral']['triangle_pass'],reports[f'{mode}/rust']['triangle_pass'])) for mode in modes}}
    return {'runs':runs,'logical_cpus':sorted(os.sched_getaffinity(0)),
            'compiler_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in ROOT.glob('*.py')},
            'source_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in original.glob('terrain.*')},
            'driver_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'rustc':RUN([*rustc,'-vV']),'gcc':RUN([*cc,'--version']).splitlines()[0],
            'malformed_checks_per_binary':5,'counts':counts,'results':results}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs',type=Path);p.add_argument('--runs',type=int,default=32);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if not 4<=a.runs<=100:p.error('runs must be 4..100')
    mesh,_,_=REAL['helmet'](*(a.inputs/x for x in ('FlightHelmet.gltf','FlightHelmet.bin')))
    small,small_expected,_=runpy.run_path(str(HERE/'bench_mesh.py'))['pixel_oracle_fixture']()
    cases={'small':small,'helmet':mesh,'terrain':TERRAIN['terrain'](960,600,128,20261221)}
    with tempfile.TemporaryDirectory() as d: report=benchmark(cases,Path(d),a.runs,small_expected)
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:{x:y['triangle_pass'] for x,y in v['median_ms'].items()} for k,v in report['results'].items()},indent=2))


if __name__=='__main__':main()
