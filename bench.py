#!/usr/bin/env python3
"""Small reproducible native runtime and storage comparison; no dependencies."""
import gzip
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import shlex

ROOT=Path(__file__).resolve().parent
EX=ROOT/'examples'
CC=shlex.split(os.getenv('CC','cc'))
NR=EX/'benchmark.nr'

def call(args):
    return subprocess.check_output(list(map(str,args)),text=True).strip()

def main():
    with tempfile.TemporaryDirectory() as d:
        d=Path(d)
        suffix='.exe' if os.name=='nt' else ''
        nr=d/('nr'+suffix); c=d/('c'+suffix); rs=d/('rs'+suffix); packed=d/'b.nb'
        call([sys.executable,ROOT/'niral.py','pack',NR,'-o',packed])
        call([sys.executable,ROOT/'niral.py','build',packed,'-O','3','-o',nr])
        call(CC+['-std=c11','-O3',EX/'benchmark.c','-o',c])
        binaries={'niral':nr,'c':c}
        if shutil.which('rustc'):
            call(['rustc','-C','opt-level=3',EX/'benchmark.rs','-o',rs])
            binaries['rust']=rs
        outputs={k:call([p]) for k,p in binaries.items()}
        if len(set(outputs.values()))!=1:
            raise RuntimeError('benchmark outputs do not match: '+str(outputs))
        runs={k:[] for k in binaries}
        for i in range(7):
            # Alternate order to reduce warm-up bias.
            seq=list(binaries.items())
            if i%2: seq.reverse()
            for k,p in seq:
                start=time.perf_counter()
                result=call([p])
                runs[k].append(time.perf_counter()-start)
                if result!=outputs[k]: raise RuntimeError('output changed')
        med={k:round(statistics.median(v)*1000,2) for k,v in runs.items()}
        sizes={}
        for k,p in {'niral_text':NR,'niral_binary_ast':packed,'c_source':EX/'benchmark.c','rust_source':EX/'benchmark.rs'}.items():
            data=p.read_bytes()
            sizes[k]={'bytes':len(data),'gzip_bytes':len(gzip.compress(data,mtime=0))}
        print(json.dumps({'platform':platform.platform(),'c_compiler':call(CC+['--version']).splitlines()[0],
                          'rust_compiler':call(['rustc','--version']) if 'rust' in binaries else None,
                          'steps':40000000,'same_output':outputs['niral'],'runs_per_language':7,
                          'median_runtime_ms':med,'source_storage':sizes,
                          'native_executable_bytes':{k:p.stat().st_size for k,p in binaries.items()},
                          'note':'Single scalar workload. Includes process startup, excludes compilation. No claim about other programs or LLM tokens.'},indent=2))

if __name__=='__main__':
    main()
