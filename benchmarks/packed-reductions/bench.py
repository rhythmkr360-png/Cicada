#!/usr/bin/env python3
"""Verify two-lane SSE2 reduction lowering on a volume and RGB exposure integrals."""
import json,os,platform,runpy,shlex,statistics,struct,sys,tempfile,time
from pathlib import Path
from PIL import Image
HERE=Path(__file__).resolve().parent;BM=HERE.parent;ROOT=BM.parent
H=runpy.run_path(str(BM/'float-inline-scheduling/bench.py'))
V=H['V'];run,sha,balanced=H['run'],H['sha'],H['balanced'];LANGS=H['LANGS']
def photo_oracle(rgb,w,h):
    # Direct integer interpolation at left-aligned subpixel positions, independent of both
    # incremental streams and SIMD. Each output pair is little-endian i64.
    o=bytearray(16*(w-1)*h);k=0
    for y in range(h):
        for x in range(w-1):
            i=3*(y*w+x);r0,r1,b0,b1=rgb[i],rgb[i+3],rgb[i+2],rgb[i+5]
            red=sum(max(0,((32-j)*r0+j*r1-32*160)*8)//32 for j in range(32))
            blue=sum(max(0,(32*96-((32-j)*b0+j*b1))*4)//32 for j in range(32))
            struct.pack_into('<qq',o,k,red,blue);k+=16
    return bytes(o)
def main():
    a=H['options']();os.sched_setaffinity(0,{a.cpu});old=a.baseline.resolve();fixture=a.fixture.resolve()
    if sha(fixture.read_bytes())!=H['FIXTURE']:raise ValueError('unexpected source JPEG')
    cpp=shlex.split(os.environ.get('CXX','c++'));rs=shlex.split(os.environ.get('RUSTC','rustc'));cc=shlex.split(os.environ.get('CC','cc'))
    cflags=['-O3','-std=c++17','-march=x86-64','-ffp-contract=off']
    rflags=['--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1']
    details={'baseline_commit':'3225d1df8a26aecd09590b03e28b3bf2cae15ced','platform':platform.platform(),'affinity':sorted(os.sched_getaffinity(0)),
             'rounds':a.rounds,'reverse_order':a.reverse_order,'versions':[run(*cpp,'--version').stdout.splitlines()[0],run(*rs,'-V').stdout.strip()],
             'method':'Two warmup rounds then position- and direction-balanced paired rounds on one logical CPU/one worker. Volume compute is the mean of five resident frames after the first. Photo compute is a full image-filter pass. Wall time includes startup, file input and output. Every timed result is fully compared. C++/Rust use identical source algorithms; ordinary scalar formulas, no manual SIMD.',
             'fixture_sha256':H['FIXTURE'],'benchmarks':{}}
    with tempfile.TemporaryDirectory(prefix='niral-positive-pairs-') as name:
        d=Path(name);inp=d/'in';cfg=d/'config';out=d/'out';shim=d/'clock.so'
        run(*cc,'-O2','-fPIC','-shared',BM/'parallel-input/phase_clock.c','-o',shim,'-ldl');env={**os.environ,'LD_PRELOAD':str(shim)}
        for case,src in [('volume',BM/'volume-rays/volume.nr'),('exposure',HERE/'exposure.nr')]:
            ex={k:d/(case+k) for k in LANGS}
            disabled=d/(case+'off');off='--no-packed-reductions'
            for co,extra,f in [(old,[],ex['previous']),(ROOT,[off],disabled),(ROOT,[],ex['scheduled'])]:
                run(sys.executable,co/'niral.py','build',src,'-O3',*extra,'-o',f)
            if disabled.read_bytes()!=ex['previous'].read_bytes():raise ValueError('ablation baseline mismatch')
            run(*cpp,*cflags,src.with_suffix('.cpp'),'-o',ex['cpp']);run(*rs,*rflags,src.with_suffix('.rs'),'-o',ex['rust'])
            stats=json.loads(run(sys.executable,ROOT/'niral.py','opt-report',src,'-O3').stdout)['counts']
            r={'source_sha256':{suffix:sha(src.with_suffix(suffix).read_bytes()) for suffix in ('.nr','.cpp','.rs')},
               'binary_sha256':{k:sha(file.read_bytes()) for k,file in ex.items()},'old_new_exe_bytes':[ex[k].stat().st_size for k in ('previous','scheduled')],
               'ablation_matches_prior':True,'compiler_counts':{k:v for k,v in stats.items() if 'reduction' in k and k.startswith('packed_')}}
            if not r['compiler_counts'].get('packed_positive_reduction_loops'):raise ValueError('fixture did not exercise pass')
            asm={}
            for k,suf,args in [('cpp','.cpp',cpp+[*cflags,'-S']),('rust','.rs',rs+[*rflags,'--emit','asm'])]:
                asmfile=d/(case+k+'.s');run(*args,src.with_suffix(suf),'-o',asmfile)
                import re
                text=asmfile.read_text(); names=('cvtsi2sd','cvtdq2pd','mulsd','mulpd','addpd')
                asm[k]={o:len(re.findall(r'^\s*'+o+r'[ql]?\s',text,re.M)) for o in names}
            r['whole_reference_assembly_opcode_counts_not_dynamic']=asm
            def one(k,gold,framecount=0):
                args=[ex[k],inp,cfg,out] if framecount else [ex[k],inp,out]
                start=time.perf_counter_ns();p=run(*args,env=env);stop=time.perf_counter_ns()
                words=next(ln for ln in p.stderr.splitlines() if ln.startswith('NIRAL-INPUT ')).split()
                n=int(words[1]);ticks=list(map(int,words[2:n+2]))
                if n!=(framecount+1 if framecount else 2):raise ValueError('bad marker count')
                if out.read_bytes()!=gold:raise ValueError(('output differs',case,k))
                compute=(ticks[-1]-ticks[1])/(framecount-1)/1e6 if framecount>1 else (ticks[-1]-ticks[0])/1e6
                return {'compute_ms':compute,'wall_ms':(stop-start)/1e6}
            if case=='volume':
                wds=[i*2654435761&0xffffffff for i in range(V['N'])];inp.write_bytes(struct.pack('<%dI'%len(wds),*wds))
                seeds=V['SEEDS'];oracle={s:V['oracle'](s,wds)[0] for s in seeds}
                for s,gold in oracle.items():
                    cfg.write_bytes(struct.pack('<2q',1,s))
                    for k in LANGS:one(k,gold,1)
                cfg.write_bytes(struct.pack('<7q',1,*seeds))
                r.update(frame=[V['W'],V['H']],samples_per_ray=48,verified_pixels_per_compiler=len(wds)*len(seeds),
                         integer_frame_oracle_sha256={s:sha(f) for s,f in oracle.items()})
                fn=lambda k:one(k,oracle[seeds[-1]],len(seeds))
            else:
                im=Image.open(fixture).convert('RGB');im.thumbnail((384,384));w,h=im.size;b=im.tobytes()
                inp.write_bytes(struct.pack('<qq',w,h)+b);gold=photo_oracle(b,w,h)
                for k in LANGS:one(k,gold)
                r.update(dimensions=[w,h],subsamples_per_rgb_segment=32,verified_output_bytes_per_compiler=len(gold),
                         independent_integer_reference_sha256=sha(gold))
                fn=lambda k:one(k,gold)
            r['input_sha256']=sha(inp.read_bytes());r.update(balanced(fn,a.rounds,a.reverse_order))
            print(case,r['summary']['compute_ms'],flush=True);details['benchmarks'][case]=r
    a.output.write_text(json.dumps(details,indent=1)+'\n')
if __name__=='__main__':main()
