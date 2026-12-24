#!/usr/bin/env python3
"""Paired old/new two-lane binary64 loop timing. No compilation or conversion in kernel time."""
import argparse,array,json,os,platform,runpy,shlex,struct,subprocess,sys,tempfile,time
from pathlib import Path
from PIL import Image
HERE=Path(__file__).resolve().parent;BM=HERE.parent;ROOT=BM.parent
B=runpy.run_path(str(BM/'bound-inlining/bench_bindings.py'));sha=B['sha'];batch=B['batch']
def run(*v,env=None):
    return subprocess.run([str(a) for a in v],capture_output=True,text=True,check=True,timeout=60,env=env)
def ds(values):
    a=array.array('d',values)
    if sys.byteorder!='little':a.byteswap()
    return a.tobytes()

def fixture(case,fd):
    if case=='uv':
        # Read the actual glTF TEXCOORD_0 accessors, not material images.
        data=(fd/'FlightHelmet.bin').read_bytes()
        g=json.loads((fd/'FlightHelmet.gltf').read_text())
        pairs=[]
        for mesh in g['meshes']:
            for prim in mesh['primitives']:
                a=g['accessors'][prim['attributes']['TEXCOORD_0']]
                view=g['bufferViews'][a['bufferView']]
                assert a['type']=='VEC2' and a['componentType']==5126 and view['buffer']==0
                offset=view.get('byteOffset',0)+a.get('byteOffset',0);stride=view.get('byteStride',8)
                pairs.extend(struct.unpack_from('<ff',data,offset+j*stride) for j in range(a['count']))
        dx,dy=0.125,0.4375
        inp=ds(s for pair in pairs for s in pair)
        # Dyadic coefficients and binary32 UV values; independent affine formula.
        want=ds(s for u,v in pairs for s in ((3*u-v)/8+dx,(u+3*v)/8+dy))
        return inp,want,ds([dx,dy]),len(pairs)
    im=Image.open(fd/'blue-marble.jpg').convert('L')
    lut=[(i/255/12.92 if i/255<=0.04045 else ((i/255+0.055)/1.055)**2.4) for i in range(256)]
    gray=im.tobytes();knee=0.25
    curve=[v*(1+knee)/(v+knee) for v in lut]
    return ds(lut[i] for i in gray),ds(curve[i] for i in gray),ds([knee,0]),len(gray)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('fixtures',type=Path);ap.add_argument('--baseline',type=Path,required=True)
    ap.add_argument('--cpu',type=int,required=True);ap.add_argument('--rounds',type=int,default=48)
    ap.add_argument('--reverse-order',action='store_true');ap.add_argument('--output',type=Path,required=True)
    a=ap.parse_args()
    if not 4<=a.rounds<=100:ap.error('rounds must be 4..100')
    os.sched_setaffinity(0,{a.cpu});fd=a.fixtures.resolve()
    digests={p:sha((fd/p).read_bytes()) for p in ['FlightHelmet.gltf','FlightHelmet.bin','blue-marble.jpg']}
    assert list(digests.values())==['c9c16c8b85749f62f38ec6069700e5388c6894d8e566f51a35cc270255402cd3','9e623a27f837e1cc995d1380da5fd3becf4d29586fefba882fc0ba76b49f94bf','cd67492dc384a2516604b5b0e7432146424025832306b310336e123045900eba']
    cxx=shlex.split(os.environ.get('CXX','c++'));rust=shlex.split(os.environ.get('RUSTC','rustc'));cc=shlex.split(os.environ.get('CC','cc'))
    optc=['-std=c++17','-O3','-march=x86-64','-ffp-contract=off'];optr=['--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1']
    result=dict(platform=platform.platform(),cpu=a.cpu,affinity=sorted(os.sched_getaffinity(0)),rounds=a.rounds,
                processor=next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),None),
                source_fixtures=digests,cxx=run(*cxx,'--version').stdout.splitlines()[0],rustc=run(*rust,'-Vv').stdout,
                flags={'cpp':optc,'rust':optr},baseline_commit='7b657549f767c6729c1ed146962c498114581ea0',reverse_order=a.reverse_order,
                method='One transform per fresh process. Monotonic markers measure native kernel only; wall also includes process, I/O and writing full output. Each output read back and verified outside timings. Source asset preparation/decoding is outside both. Two warmups and balanced interleaving, one pinned logical CPU.',
                benchmarks={})
    with tempfile.TemporaryDirectory(prefix='niral-packed-f64-') as tmp:
        d=Path(tmp);inp=d/'in';cfg=d/'cfg';out=d/'out';so=d/'marker.so'
        run(*cc,'-fPIC','-shared','-O2',BM/'parallel-input/phase_clock.c','-ldl','-o',so)
        env={**os.environ,'LD_PRELOAD':str(so)}
        for case in ['uv','tone']:
            data,want,params,n=fixture(case,fd);inp.write_bytes(data);cfg.write_bytes(params)
            nr=HERE/(case+'.nr')
            ex={k:d/k for k in ('old','new','cpp','rust')}
            run(sys.executable,a.baseline/'niral.py','build',nr,'-O3','-o',ex['old'])
            run(sys.executable,ROOT/'niral.py','build',nr,'-O3','--no-packed-doubles','-o',d/'ablate')
            if (d/'ablate').read_bytes()!=ex['old'].read_bytes():raise AssertionError('ablation differs from prior compiler')
            run(sys.executable,ROOT/'niral.py','build',nr,'-O3','-o',ex['new'])
            run(*cxx,*optc,*(['-DUV'] if case=='uv' else []),HERE/'reference.cpp','-o',ex['cpp'])
            run(*rust,*optr,*(['--cfg','uv'] if case=='uv' else []),HERE/'reference.rs','-o',ex['rust'])
            counts=json.loads(run(sys.executable,ROOT/'niral.py','opt-report',nr).stdout)['counts']
            if counts.get('packed_f64_record_loops',0)!=1:raise AssertionError(counts)
            def measure(k):
                out.unlink(missing_ok=True);t=time.perf_counter_ns();r=run(ex[k],inp,cfg,out,env=env);wall=(time.perf_counter_ns()-t)/1e6
                if r.stdout or out.read_bytes()!=want:raise AssertionError((k,case,'output'))
                line=next(s for s in r.stderr.splitlines() if s.startswith('NIRAL-INPUT ')).split()
                if int(line[1])!=2:raise AssertionError((k,case,'marker count',line))
                return dict(kernel=(int(line[3])-int(line[2]))/1e6,wall=wall)
            b=batch(ex,measure,a.rounds,a.reverse_order)
            b.update(records=n,input_bytes=len(data),output_bytes=len(want),input_sha256=sha(data),
                     output_sha256=sha(want),params_hex=params.hex(),binary_sha256={k:sha(v.read_bytes()) for k,v in ex.items()},niral_sha256=sha(nr.read_bytes()),
                     ablation_equal_to_actual_parent=True)
            result['benchmarks'][case]=b
            print(case,b['median_ms'],b['paired_new_over_old'],flush=True)
    a.output.write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':main()
