#!/usr/bin/env python3
"""Paired actual old/ablation/new and unannotated C++/Rust on real byte buffers."""
import argparse, json, os, platform, runpy, shlex, subprocess, sys, tempfile, time
from pathlib import Path
from PIL import Image

HERE=Path(__file__).resolve().parent; BM=HERE.parent; ROOT=BM.parent
B=runpy.run_path(str(BM/'bound-inlining/bench_bindings.py')); sha=B['sha'];batch=B['batch']
OFF='--no-packed-bytes'


def run(*args):
    return subprocess.run(list(map(str,args)),capture_output=True,text=True,check=True,timeout=120)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('fixtures',type=Path)
    ap.add_argument('--baseline',type=Path,required=True)
    ap.add_argument('--cpu',type=int,required=True)
    ap.add_argument('--rounds',type=int,default=48);ap.add_argument('--reverse-order',action='store_true')
    ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
    if not 4<=a.rounds<=100:ap.error('rounds must be 4..100')
    os.sched_setaffinity(0,{a.cpu})
    srcs={'grayscale':BM/'real-world/grayscale.nr','byte_class':HERE/'byte-class.nr'}
    images={'grayscale':BM/'real-world/grayscale.rs','byte_class':HERE/'byte-class.rs'}
    cxx=shlex.split(os.environ.get('CXX','c++'));rustc=shlex.split(os.environ.get('RUSTC','rustc'))
    meta={'platform':platform.platform(),'architecture':platform.machine(),
        'processor':next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),None),
        'rounds':a.rounds,'affinity':sorted(os.sched_getaffinity(0)),'reverse_order':a.reverse_order,
        'method':'Two warmup rounds; balanced rotation; one pinned logical CPU. End-to-end wall ms include process start, file read, native processing and printing/checking a total, not output file writes or image decoding. Every timed stdout checked. File output checked separately.',
        'cxx':run(*cxx,'--version').stdout.splitlines()[0], 'rustc':run(*rustc,'-Vv').stdout,
        'compile_options':{'cpp':['-std=c++17','-O3','-march=x86-64'],'rust':['--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64']},
        'benchmarks':{}}
    files=[a.fixtures/'blue-marble.jpg',a.fixtures/'FlightHelmet.bin']
    expected=['cd67492dc384a2516604b5b0e7432146424025832306b310336e123045900eba','9e623a27f837e1cc995d1380da5fd3becf4d29586fefba882fc0ba76b49f94bf']
    meta['fixtures']={p.name:sha(p.read_bytes()) for p in files}
    if list(meta['fixtures'].values())!=expected:raise ValueError('unexpected fixture')
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp);out=d/'out'
        im=Image.open(files[0]).convert('RGBA');im.thumbnail(B['R']['PHOTO_SIZE'],Image.Resampling.LANCZOS)
        photo=d/'rgba.bin';photo.write_bytes(im.tobytes());want_rgb,gray_sum=B['R']['photo_oracle'](photo.read_bytes())
        for case,source in srcs.items():
            exe={k:d/k for k in ['old','new','cpp','rust']}
            run(sys.executable,ROOT/'niral.py','build',source,'-O3',OFF,'-o',exe['old'])
            run(sys.executable,a.baseline/'niral.py','build',source,'-O3','-o',d/'previous')
            if (d/'previous').read_bytes()!=exe['old'].read_bytes():raise AssertionError('not a genuine ablation')
            run(sys.executable,ROOT/'niral.py','build',source,'-O3','-o',exe['new'])
            run(*cxx,*meta['compile_options']['cpp'],*(['-DCOUNT_BYTES'] if case=='byte_class' else []),
                HERE/'reference.cpp','-o',exe['cpp'])
            run(*rustc,*meta['compile_options']['rust'],images[case],'-o',exe['rust'])
            stats=json.loads(run(sys.executable,ROOT/'niral.py','opt-report',source).stdout)['counts']
            if stats.get('packed_byte_record_loops')!=1:raise AssertionError('expected one packed loop')
            inp=photo if case=='grayscale' else files[1]
            want=gray_sum if case=='grayscale' else str(inp.read_bytes().count(b'\0'))
            for k,p in exe.items():
                out.unlink(missing_ok=True)
                rr=run(p,inp,*([out] if case=='grayscale' else []))
                if rr.stdout.strip()!=want or case=='grayscale' and out.read_bytes()!=want_rgb:raise AssertionError(k)
            def measure(k):
                t=time.perf_counter_ns();r=run(exe[k],inp);ms=(time.perf_counter_ns()-t)/1e6
                if r.stdout.strip()!=want:raise AssertionError((k,case))
                return {'wall':ms}
            result=batch(exe,measure,a.rounds,a.reverse_order)
            result.update(niral_source_sha256=sha(source.read_bytes()),
                reference_source_sha256={'cpp':sha((HERE/'reference.cpp').read_bytes()),'rust':sha(images[case].read_bytes())},
                niral_sha256={k:sha(exe[k].read_bytes()) for k in ('old','new')},
                old_verified_against_actual_previous_compiler=True,
                packed_lanes=next(n for n in (4,8,16) if stats.get(f'packed_record_lanes_{n}')),
                input_sha256=sha(inp.read_bytes()), input_bytes=inp.stat().st_size,
                expected_stdout=want+'\n')
            if case=='grayscale':result.update(dimensions=list(im.size),pixels=im.width*im.height,
                verified_output_bytes=len(want_rgb),expected_output_sha256=sha(want_rgb))
            meta['benchmarks'][case]=result
    a.output.write_text(json.dumps(meta,indent=2)+'\n')
    print({case:(b['median_ms'],b['paired_new_over_old']) for case,b in meta['benchmarks'].items()})

if __name__=='__main__':main()
