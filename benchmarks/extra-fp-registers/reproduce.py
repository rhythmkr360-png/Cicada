#!/usr/bin/env python3
"""Reproduce exact-binary borrowed-register ablation on two distinct programs."""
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
OFF='--no-extra-fp-registers'


def sha(raw):return hashlib.sha256(raw).hexdigest()


def build(source,out,enabled):
    cmd=[sys.executable,str(CLI),'build',str(source),'--ownership','checked','-O3','-o',str(out)]
    if not enabled:cmd.append(OFF)
    subprocess.run(cmd,check=True,cwd=ROOT)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs',type=int,default=24)
    parser.add_argument('--cpu',type=int,action='append')
    parser.add_argument('--verify-only',action='store_true')
    opts=parser.parse_args()
    if not 1<=opts.runs<=1000:parser.error('runs must be 1..1000')
    sources={'room':HERE/'room-explicit.cicada','coupled':HERE/'coupled.cicada'}
    report={'source_sha256':{k:sha(p.read_bytes()) for k,p in sources.items()},
            'compiler_sha256':{k:sha((ROOT/k).read_bytes()) for k in ('niral.py','native_x64.py','typed_x64.py')},
            'verification':{},'timings':[]}
    with tempfile.TemporaryDirectory() as t:
        tmp=Path(t);paths={}
        for key,source in sources.items():
            paths[key]={}
            for enabled,label in ((False,'old'),(True,'new')):
                exe=tmp/(key+'-'+label);build(source,exe,enabled);paths[key][label]=exe
            old,new=[subprocess.check_output([paths[key][n]]) for n in ('old','new')]
            assert old==new
            report['verification'][key]={'output_sha256':sha(old),'executable_sha256':{n:sha(p.read_bytes()) for n,p in paths[key].items()}}
        # Preserve the exact measured wording while deriving the exhaustive
        # pixel-output driver; only the diagnostic output statement differs.
        pixels=tmp/'room-pixels.cicada'
        raw=sources['room'].read_text();old='total+=r*65536+g*256+b;}}!total;^0;}'
        new='total+=r*65536+g*256+b;!r,g,b;}}^0;}'
        assert raw.count(old)==1;pixels.write_text(raw.replace(old,new))
        pixel_data=[]
        for enabled,label in ((False,'old'),(True,'new')):
            exe=tmp/('pixels-'+label);build(pixels,exe,enabled);pixel_data.append(subprocess.check_output([exe]))
        assert pixel_data[0]==pixel_data[1]
        rgb=bytes(map(int,pixel_data[0].split()))
        assert len(rgb)==320*200*3
        assert sha(rgb)=='0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87'
        report['verification']['room'].update(pixel_source_sha256=sha(pixels.read_bytes()),rgb_sha256=sha(rgb),
                                                pixel_text_sha256=sha(pixel_data[0]),pixels=64000)
        if not opts.verify_only:
            rng=random.Random(684191);cpus=opts.cpu or [min(os.sched_getaffinity(0))]
            for cpu in cpus:
                for key,pp in paths.items():
                    times={n:[] for n in pp}
                    oracle=subprocess.check_output([pp['old']])
                    for round_ in range(3+opts.runs):
                        order=list(pp);rng.shuffle(order)
                        for n in order:
                            start=time.perf_counter_ns()
                            got=subprocess.check_output(['taskset','-c',str(cpu),pp[n]])
                            elapsed=(time.perf_counter_ns()-start)/1e6
                            assert got==oracle
                            if round_>=3:times[n].append(elapsed)
                    med={n:statistics.median(ts) for n,ts in times.items()}
                    report['timings'].append({'cpu':cpu,'workload':key,'rounds':opts.runs,'median_ms':med,
                                              'elapsed_reduction':1-med['new']/med['old'],'samples_ms':times})
    print(json.dumps(report,indent=2,sort_keys=True))


if __name__=='__main__':main()
