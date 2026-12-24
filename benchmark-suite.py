#!/usr/bin/env python3
"""Reproducible current-vs-baseline-vs-C benchmark suite.

Runtime includes process startup; compile time is excluded.
--baseline points to an extracted Niral v0.5 directory (optional).
"""
import argparse
import json
import os
import platform
from pathlib import Path
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import niral
import native_x64

ROOT=Path(__file__).resolve().parent
EX=ROOT/'examples'
CC=shlex.split(os.getenv('CC','cc'))
def run(cmd):return subprocess.check_output(list(map(str,cmd)),text=True).strip()
def main():
    p=argparse.ArgumentParser();p.add_argument('--baseline',type=Path);p.add_argument('--runs',type=int,default=7)
    args=p.parse_args()
    if args.runs<3: p.error('use at least 3 runs')
    if args.baseline and not (args.baseline/'niral.py').exists():p.error('baseline folder must contain niral.py')
    cases=[('modular recurrence','benchmark'),('paired floating-point recurrence','benchmark-simd'),('function-call recurrence','benchmark-inline')]
    report={'platform':platform.platform(),'c_compiler':run(CC+['--version']).splitlines()[0] if shutil.which(CC[0]) else None,'runs_per_case':args.runs,'cases':[]}
    suff='.exe' if os.name=='nt' else ''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d)
        for label,name in cases:
            path=EX/(name+'.nr'); fs,_=niral.load(path)
            binaries={};counts={}
            options=[('niral_v06_O3',ROOT/'niral.py','3'),('niral_v06_O0',ROOT/'niral.py','0')]
            if args.baseline:options.append(('niral_v05_O3',args.baseline/'niral.py','3'))
            for key,cli,level in options:
                exe=d/(key+suff);run([sys.executable,cli,'build',path,'-O',level,'-o',exe]);binaries[key]=exe
            if report['c_compiler']:
                exe=d/('gcc'+suff);run(CC+['-std=c11','-O3',EX/(name+'.c'),'-o',exe]);binaries['c_O3']=exe
            if name=='benchmark' and shutil.which('rustc'):
                exe=d/('rust'+suff);run(['rustc','-C','opt-level=3',EX/'benchmark.rs','-o',exe]);binaries['rust_O3']=exe
            outputs={k:run([p]) for k,p in binaries.items()}
            if len(set(outputs.values()))!=1: raise RuntimeError(f'{label}: mismatched outputs {outputs}')
            times={k:[] for k in binaries}
            for i in range(args.runs):
                keys=list(binaries)
                keys=keys[i%len(keys):]+keys[:i%len(keys)]
                if i%2:keys.reverse()
                for k in keys:
                    start=time.perf_counter();result=run([binaries[k]]);elapsed=(time.perf_counter()-start)*1000
                    if result!=outputs[k]:raise RuntimeError('inconsistent result')
                    times[k].append(elapsed)
            native_x64.generate(fs,opt='3',report=counts)
            report['cases'].append({'workload':label,'iterations':40000000,'output':next(iter(outputs.values())),
                'median_ms':{k:round(statistics.median(v),2) for k,v in times.items()},
                'range_ms':{k:[round(min(v),2),round(max(v),2)] for k,v in times.items()},
                'executable_bytes':{k:p.stat().st_size for k,p in binaries.items()},'optimizer_counts':counts})
    report['note']='Scalar and paired-loop microbenchmarks only; same outputs checked. Runtime includes process startup, excludes compilation. No claim of general C or Rust superiority.'
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
