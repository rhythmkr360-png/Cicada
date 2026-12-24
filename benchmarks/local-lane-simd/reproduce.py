#!/usr/bin/env python3
"""Matched spring recurrence: previous scalar native, packed SSE2, and C++."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
CLI=ROOT/'cicada.py'
CICADA=HERE/'springs.cicada'
CPP=HERE/'springs.cpp'
OFF='--no-local-lane-simd'
CPP_FLAGS=['-O3','-fno-fast-math','-ffp-contract=off']


def sha(data):return hashlib.sha256(data).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runs',type=int,default=48)
    p.add_argument('--cpu',type=int,action='append')
    p.add_argument('--verify-only',action='store_true')
    p.add_argument('--no-cpp',action='store_true',help='omit optional C++ comparator')
    a=p.parse_args()
    if not 1<=a.runs<=1000:p.error('runs must be 1..1000')
    report={'source_sha256':{x.name:sha(x.read_bytes()) for x in (CICADA,CPP)},
            'compiler_sha256':{name:sha((ROOT/name).read_bytes()) for name in ('niral.py','native_x64.py','typed_x64.py','local_lane_simd.py')},
            'timings':[]}
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);paths={name:d/name for name in ('old','new')}
        for name,exe in paths.items():
            args=[sys.executable,str(CLI),'build',str(CICADA),'-O3','--ownership','checked','-o',str(exe)]
            if name=='old':args.append(OFF)
            subprocess.run(args,check=True,cwd=ROOT)
        if not a.no_cpp:
            paths['cpp']=d/'cpp'
            subprocess.run(['g++',*CPP_FLAGS,CPP,'-o',paths['cpp']],check=True)
            report['cpp_version']=subprocess.check_output(['g++','--version'],text=True).splitlines()[0]
            report['cpp_flags']=CPP_FLAGS
        outputs={k:subprocess.check_output([exe]) for k,exe in paths.items()}
        expected=outputs['old']
        assert all(data==expected for data in outputs.values())
        assert len(expected.splitlines())==8
        report['verification']={'exact_outputs':True,'output_sha256':sha(expected),
                                'output_lines':expected.decode().splitlines(),
                                'executable_sha256':{k:sha(exe.read_bytes()) for k,exe in paths.items()}}
        counters=json.loads(subprocess.check_output([sys.executable,str(CLI),'opt-report',CICADA,'-O3','--ownership','checked']))['counts']
        assert counters.get('local_lane_simd_loops')==1
        report['verification']['packed_scalar_pairs_per_iteration']=counters['local_lane_simd_operations']
        if not a.verify_only:
            rng=random.Random(381084);cpus=a.cpu or [min(os.sched_getaffinity(0))]
            for cpu in cpus:
                samples={k:[] for k in paths}
                for i in range(3+a.runs):
                    keys=list(paths);rng.shuffle(keys)
                    for name in keys:
                        t0=time.perf_counter_ns()
                        data=subprocess.check_output(['taskset','-c',str(cpu),paths[name]])
                        elapsed=(time.perf_counter_ns()-t0)/1e6
                        assert data==expected
                        if i>=3:samples[name].append(elapsed)
                medians={k:statistics.median(v) for k,v in samples.items()}
                report['timings'].append({'cpu':cpu,'rounds':a.runs,'median_ms':medians,
                                          'elapsed_reduction':1-medians['new']/medians['old'],'samples_ms':samples})
    print(json.dumps(report,indent=2,sort_keys=True))


if __name__=='__main__':main()
