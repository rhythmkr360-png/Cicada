#!/usr/bin/env python3
"""Time actual mesh phases in disposable instrumented Linux x64 builds."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import statistics
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REAL = runpy.run_path(str(HERE/'bench_real.py'))
TERRAIN = REAL['TERRAIN']
ORDERS = REAL['ORDERS']
DIAG = runpy.run_path(str(HERE/'diagnose_mesh.py'))
RUN = REAL['command']

# The executable is single-threaded. Clock records are stored in process,
# then printed after the measured regions. No I/O occurs inside a region.
CLOCK = r"""
#include <stdio.h>
#include <time.h>
static struct { long label; long long ns; } records[64];
static unsigned count;
long niral_bench_mesh_mark(long label) {
    struct timespec t;
    if (count >= 64 || clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    records[count].label = label;
    records[count++].ns = (long long)t.tv_sec * 1000000000ll + t.tv_nsec;
    return 0;
}
__attribute__((destructor)) static void dump(void) {
    for (unsigned i = 0; i < count; ++i)
        fprintf(stderr, "MESH_PHASE %ld %lld\n", records[i].label, records[i].ns);
}
"""

# Only this temporary compiler process redirects op 15. The generated source
# is private to the harness and uses op 15 solely for constant marker IDs.
# Production Niral, the rasterizer and their public runtime remain unchanged.
WRAPPER = """
import sys
from runtime_x64 import Runtime
import typed_x64
import niral
# A marker writes only to private timer storage, never a Niral buffer.
typed_x64.SLICE_SAFE_OPS |= {15}
original = Runtime.stream
def instrument(self, op, fd):
    if op != 15:
        return original(self, op, fd)
    self.frame(op)
    self.lib('niral_bench_mesh_mark')
    self.ret()
Runtime.stream = instrument
sys.exit(niral.main())
"""


def mark_source(src, lang):
    if lang == 'niral':
        if 'x15(' in src:
            raise ValueError('source already uses x15; cannot reserve it for markers')
        markers = [
            (' ?x1($2)<48{^2;}', ' x15(1);\n', False),
            (' $13:=0;', ' x15(2);\n', False),
            ('  @7($2,$10,$3,$4,$5,$15,$16);', '  x15(3);\n', False),
            ('  @7($2,$10,$3,$4,$5,$15,$16);', '\n  x15(4);', True),
            ('  $13=$13+1;', '  x15(5);\n', False),
            (' $22:=0;$23:=0;', ' x15(6);\n', False),
            (' ~$22<$11*$7{$23=$23*31+x7($12,$22);$22=$22+8;}', '\n x15(7);', True),
        ]
    else:
        src = ('unsafe extern "C" { fn niral_bench_mesh_mark(label: std::ffi::c_long) -> std::ffi::c_long; }\n'
               'fn mark(n: std::ffi::c_long) { unsafe { niral_bench_mesh_mark(n); } }\n' + src)
        markers = [
            ('    if data.len() < 48', '    mark(1);\n', False),
            ('    for (view, pixels)', '    mark(2);\n', False),
            ('        for (i, p) in projected', '        mark(3);\n', False),
            ('        for tri in 0..nt', '        mark(4);\n', False),
            ('    }\n    Some(output)', '        mark(5);\n', False),
            ('    let mut checksum = 0_i64;', '    mark(6);\n', False),
            ('    for value in &output { checksum = checksum.wrapping_mul(31).wrapping_add(*value); }', '\n    mark(7);', True),
        ]
    for anchor,insertion,after in markers:
        if src.count(anchor)!=1:
            raise ValueError(f'{lang}: cannot find unique phase marker anchor {anchor!r}')
        src=src.replace(anchor,anchor+insertion if after else insertion+anchor,1)
    return src


def duration(stderr, views):
    records = []
    for line in stderr.splitlines():
        m=re.fullmatch(r'MESH_PHASE (\d+) (\d+)',line)
        if not m:
            raise ValueError(f'unexpected profile output: {line}')
        records.append(tuple(map(int,m.groups())))
    if [k for k,_ in records]!=[1,2]+[3,4,5]*views+[6,7]:
        raise ValueError('missing or out-of-order phase markers')
    ns=[t for _,t in records]
    if any(a>b for a,b in zip(ns,ns[1:])):
        raise ValueError('nonmonotonic clock')
    return {
        'validate_allocate':(ns[1]-ns[0])/1e6,
        'projection':sum(ns[i+1]-ns[i] for i in range(2,len(ns)-2,3))/1e6,
        'triangle_pass':sum(ns[i+2]-ns[i+1] for i in range(2,len(ns)-2,3))/1e6,
        'checksum':(ns[-1]-ns[-2])/1e6,
        'measured_span':(ns[-1]-ns[0])/1e6,
    }


def benchmark(inputs, work, runs):
    rustc=shlex.split(os.environ.get('RUSTC','rustc'))
    cc=shlex.split(os.environ.get('CC','gcc'))
    original=ROOT/'benchmarks/terrain'
    clock=work/'clock.c'
    clock.write_text(CLOCK)
    lib=work/'libphaseclock.so'
    RUN([*cc,'-std=c11','-D_POSIX_C_SOURCE=200809L','-O2','-Wall','-Wextra','-Werror',
         '-fPIC','-shared',clock,'-o',lib])
    wrapper=work/'compile_profile.py'
    wrapper.write_text('import sys\nsys.path.insert(0,'+repr(str(ROOT))+')\n'+WRAPPER)
    ns,rs=work/'profile.nr',work/'profile.rs'
    ns.write_text(mark_source((original/'terrain.nr').read_text(),'niral'))
    rs.write_text(mark_source((original/'terrain.rs').read_text(),'rust'))
    exe={lang:work/lang for lang in ('niral','rust')}
    reference=work/'unmodified-rust'
    flags=['--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64','-D','warnings']
    RUN([*rustc,*flags,original/'terrain.rs','-o',reference])
    RUN([sys.executable,wrapper,'build',ns,'-O','3','-o',exe['niral']])
    count_keys=('buffer_slice_cache_loops','buffer_slice_cached_accesses','proved_buffer_range_loops',
                'proved_buffer_range_accesses','register_buffer_bases','shared_buffer_read_groups','shared_buffer_reads')
    reports={}
    for label,cmd in (
        ('original',[sys.executable,ROOT/'niral.py','opt-report',original/'terrain.nr','-O','3']),
        ('instrumented',[sys.executable,wrapper,'opt-report',ns,'-O','3']),
    ):
        raw=json.loads(RUN(cmd))['counts']
        reports[label]={k:raw.get(k,0) for k in count_keys}
    RUN([*rustc,*flags,rs,'-L',str(work),'-l','dylib=phaseclock','-o',exe['rust']])
    env={**os.environ,'LD_PRELOAD':str(lib),'LD_LIBRARY_PATH':str(work)}

    def check_run(lang, input_file, views, output=None):
        cmd=[exe[lang],input_file]+([output] if output is not None else [])
        p=subprocess.run(cmd,text=True,capture_output=True,env=env,check=True,timeout=120)
        return p.stdout.strip(),duration(p.stderr,views)

    results={}
    for key,data in inputs.items():
        src,dst=work/'mesh.bin',work/'frame.bin'
        src.write_bytes(data)
        views=int.from_bytes(data[40:48],'little')
        truth=RUN([reference,src,dst])
        expected=dst.read_bytes()
        if key=='degenerate' and (truth!='0' or any(expected)):
            raise ValueError('no-fill control must render all zeros')
        for lang in exe:
            dst.unlink()
            got,_=check_run(lang,src,views,dst)
            if got!=truth or dst.read_bytes()!=expected:
                raise ValueError('instrumented output differs from unmodified Rust')
        rows={lang:[] for lang in exe}
        for order in ORDERS(list(exe),runs+6):
            for lang in order:
                got,times=check_run(lang,src,views)
                if got!=truth:
                    raise ValueError('timed checksum mismatch')
                rows[lang].append(times)
        measurements={lang:{k:[row[k] for row in times[6:]] for k in times[0]} for lang,times in rows.items()}
        results[key]={'input_sha256':hashlib.sha256(data).hexdigest(),
                      'output_sha256':hashlib.sha256(expected).hexdigest(),
                      'samples_checked_exactly':len(expected)//8,
                      'measurements_ms':measurements,
                      'median_ms':{lang:{k:statistics.median(v) for k,v in times.items()} for lang,times in measurements.items()},
                      'paired_niral_minus_rust_ms':{k:statistics.median(a-b for a,b in zip(v,measurements['rust'][k]))
                                                   for k,v in measurements['niral'].items()}}
    return {'buffer_opt_counts':reports,'gcc':RUN([*cc,'--version']).splitlines()[0],'rustc':RUN([*rustc,'-vV']),
            'logical_cpus':sorted(os.sched_getaffinity(0)),'runs':runs,
            'scope':'Monotonic wall clock inside instrumented renderer processes. File I/O, startup, serialization and diagnostic output excluded. Triangle pass includes validation, setup and fill when applicable.',
            'driver_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'source_sha256':{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (original/'terrain.nr',original/'terrain.rs')},
            'results':results}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs',type=Path)
    p.add_argument('--runs',type=int,default=36)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    if not 4<=args.runs<=100: p.error('runs must be 4..100')
    model=[args.inputs/x for x in ('FlightHelmet.gltf','FlightHelmet.bin')]
    mesh,_,_=REAL['helmet'](*model)
    cases={'helmet':mesh,'degenerate':DIAG['degenerate_faces'](mesh),
           'terrain':TERRAIN['terrain'](960,600,128,20261221)}
    with tempfile.TemporaryDirectory() as work:
        results=benchmark(cases,Path(work),args.runs)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(results,indent=2)+'\n')
    print(json.dumps({k:v['median_ms'] for k,v in results['results'].items()},indent=2))


if __name__=='__main__':
    main()
