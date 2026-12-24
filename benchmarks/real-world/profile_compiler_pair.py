#!/usr/bin/env python3
"""Time identical marked Niral renderers built by the previous and current compilers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import statistics
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PHASE = runpy.run_path(str(HERE / 'profile_mesh.py'))
REAL, TERRAIN, RUN, ORDERS = (PHASE[k] for k in ('REAL','TERRAIN','RUN','ORDERS'))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs',type=Path)
    p.add_argument('--reference-root',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--runs',type=int,default=36)
    p.add_argument('--prove-indexed-records',action='store_true',help='enable the experimental affine record proof on the candidate compiler only')
    a=p.parse_args()
    if not 3<=a.runs<=100:p.error('runs must be 3..100')
    base=a.reference_root.resolve()
    nr=Path('benchmarks/terrain/terrain.nr'); rs=Path('benchmarks/terrain/terrain.rs')
    for src in (nr,rs):
        if (base/src).read_bytes()!=(ROOT/src).read_bytes():
            raise ValueError('needs identical renderer sources')
    models=[a.inputs/k for k in ('FlightHelmet.gltf','FlightHelmet.bin')]
    mesh,_,_=REAL['helmet'](*models)
    terrain=TERRAIN['terrain'](960,600,128,20261221)
    cc=shlex.split(os.environ.get('CC','gcc')); rust=shlex.split(os.environ.get('RUSTC','rustc'))
    sha=lambda b:hashlib.sha256(b).hexdigest()
    output={'candidate_flags':['--prove-indexed-records'] if a.prove_indexed_records else [],'runs':a.runs,'warmups':6,'affinity':sorted(os.sched_getaffinity(0)),
        'scope':'Paired in-process monotonic wall-clock times on marked builds. Not directly comparable to uninstrumented end-to-end timings.',
        'source_sha256':{q.name:sha((ROOT/q).read_bytes()) for q in (nr,rs)},
        'driver_sha256':sha(Path(__file__).read_bytes()),'rustc':RUN([*rust,'-vV']),
        'results':{}}
    with tempfile.TemporaryDirectory() as d:
        td=Path(d); clock=td/'clock.c'; lib=td/'libclock.so'; src=td/'marked.nr'
        clock.write_text(PHASE['CLOCK'])
        RUN([*cc,'-std=c11','-D_POSIX_C_SOURCE=200809L','-O2','-fPIC','-shared',clock,'-o',lib])
        env={**os.environ,'LD_PRELOAD':str(lib),'LD_LIBRARY_PATH':str(td)}
        src.write_text(PHASE['mark_source']((ROOT/nr).read_text(),'niral'))
        exes={}; wrapper=td/'compile.py'
        for key,tree in [('previous',base),('candidate',ROOT)]:
            exe=td/key
            wrapper.write_text('import sys\nsys.path.insert(0,'+repr(str(tree))+')\n'+PHASE['WRAPPER'])
            flags=['--prove-indexed-records'] if a.prove_indexed_records and key=='candidate' else []
            RUN([sys.executable,wrapper,'build',src,'-O','3','-o',exe,*flags])
            exes[key]=exe
        ref=td/'rust'
        RUN([*rust,'--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64',ROOT/rs,'-o',ref])
        for name,data in [('helmet',mesh),('terrain',terrain)]:
            inp=td/'mesh.bin'; frame=td/'frame'; inp.write_bytes(data)
            checksum=RUN([ref,inp,frame]); expected=frame.read_bytes()
            def sample(key,verify=False):
                if verify:frame.unlink(missing_ok=True)
                cmd=[exes[key],inp]+([frame] if verify else [])
                proc=subprocess.run(cmd,env=env,text=True,capture_output=True,check=True,timeout=120)
                if proc.stdout.strip()!=checksum or verify and frame.read_bytes()!=expected:
                    raise ValueError('marked renderer differs from reference')
                return PHASE['duration'](proc.stderr,3)
            for key in exes:sample(key,True)
            records={key:[] for key in exes}
            for order in ORDERS(list(exes),6+a.runs):
                for key in order:records[key].append(sample(key))
            phases={}
            for phase in records['candidate'][0]:
                times={key:[row[phase] for row in runs[6:]] for key,runs in records.items()}
                pairs=list(zip(times['candidate'],times['previous']))
                phases[phase]={'median_ms':{k:statistics.median(v) for k,v in times.items()},
                    'paired_candidate_over_previous':statistics.median(c/o for c,o in pairs),
                    'paired_candidate_minus_previous_ms':statistics.median(c-o for c,o in pairs),
                    'measurements_ms':times}
            output['results'][name]={'samples_verified':len(expected)//8,
                'output_sha256':sha(expected),'phases':phases}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(output,indent=2)+'\n')
    for name,v in output['results'].items():
        print(name,{k:[round(y,3) for y in q['median_ms'].values()] for k,q in v['phases'].items()})

if __name__=='__main__':main()
