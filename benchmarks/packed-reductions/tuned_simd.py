#!/usr/bin/env python3
"""Fairness control: compare compiler-generated SSE2 reductions with the same hand-written SSE2 in C++ and Rust."""
import argparse,json,os,runpy,shlex,statistics,struct,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;BM=HERE.parent;ROOT=BM.parent
B=runpy.run_path(str(HERE/'bench.py'));V=B['V'];run=B['run'];sha=B['sha']
def refs():
    c,r=runpy.run_path(str(BM/'polynomial-loops/tuned_controls.py'))['recurrence_refs']()
    i=c.index('    for(int j=0;j<48;j++){');j=c.index('    int k=grain%5;',i)
    c='#include <emmintrin.h>\n'+c[:i]+'''    const __m128d zero=_mm_setzero_pd(), scale=_mm_set_pd(32.,16.);
    __m128d state=_mm_set_pd(p[1],p[0]), delta=_mm_set_pd(db,da);
    const __m128d dd=_mm_set_pd(ddb,dda); __m128i sum=_mm_setzero_si128();
    for(int n=0;n<48;n++){
        __m128i t=_mm_cvttpd_epi32(_mm_mul_pd(_mm_max_pd(state,zero),scale));
        sum=_mm_add_epi64(sum,_mm_unpacklo_epi32(t,_mm_setzero_si128()));
        state=_mm_add_pd(state,delta);delta=_mm_add_pd(delta,dd);
    }
    int64_t totals[2];_mm_storeu_si128(reinterpret_cast<__m128i*>(totals),sum);
    warm=int(totals[0]);cool=int(totals[1]);
'''+c[j:]
    i=r.index('    for _ in 0..48{');j=r.index('    let k=',i)
    r='use std::arch::x86_64::*;\n'+r[:i]+'''    unsafe {
        let zero=_mm_setzero_pd();let scale=_mm_set_pd(32.,16.);
        let mut state=_mm_set_pd(b,a);let mut delta=_mm_set_pd(db,da);
        let dd=_mm_set_pd(ddb,dda);let mut sum=_mm_setzero_si128();
        for _ in 0..48 {
            let t=_mm_cvttpd_epi32(_mm_mul_pd(_mm_max_pd(state,zero),scale));
            sum=_mm_add_epi64(sum,_mm_unpacklo_epi32(t,_mm_setzero_si128()));
            state=_mm_add_pd(state,delta);delta=_mm_add_pd(delta,dd);
        }
        let mut totals=[0i64;2];_mm_storeu_si128(totals.as_mut_ptr().cast(),sum);
        warm=totals[0] as i32;cool=totals[1] as i32;
    }
'''+r[j:];return c,r
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cpus',type=int,nargs='+',required=True);p.add_argument('--rounds',type=int,default=24);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.rounds<6 or a.rounds%6:p.error('select a positive multiple of 6')
    allowed=os.sched_getaffinity(0)
    if any(cpu not in allowed for cpu in a.cpus):p.error('requested CPU not available')
    data={'note':'Manually recurrent plus explicitly SSE2-vectorized C++ and Rust. Same two 64-bit sums as Niral. Manual implementations assume masked floating exceptions; Niral dynamically retains the scalar version if any exception is unmasked. Niral source unchanged. Same renderer, six oracle frames, single worker. Mean of five post-first frames per timed process. Three contenders rotate through all positions/directions, plus two warmups. Demonstrates that all implementations can use the same packed algorithm.','rounds':a.rounds,'runs':{}}
    with tempfile.TemporaryDirectory(prefix='niral-packed-control-') as td:
        d=Path(td);c,r=refs();(d/'vector.cpp').write_text(c);(d/'vector.rs').write_text(r);data['simd_source_sha256']={'cpp':sha(c.encode()),'rust':sha(r.encode())}
        cases=['niral_auto','cpp_manual','rust_manual']
        run(sys.executable,ROOT/'niral.py','build',BM/'volume-rays/volume.nr','-O3','-o',d/cases[0])
        run(*shlex.split(os.environ.get('CXX','c++')),'-O3','-std=c++17','-march=x86-64','-ffp-contract=off',d/'vector.cpp','-o',d/cases[1])
        run(*shlex.split(os.environ.get('RUSTC','rustc')),'--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1',d/'vector.rs','-o',d/cases[2])
        run(*shlex.split(os.environ.get('CC','cc')),'-O2','-shared','-fPIC',BM/'parallel-input/phase_clock.c','-o',d/'clock.so','-ldl')
        env={**os.environ,'LD_PRELOAD':str(d/'clock.so')};ws=[i*2654435761&0xffffffff for i in range(V['N'])]
        (d/'in').write_bytes(struct.pack('<%dI'%len(ws),*ws));seeds=V['SEEDS'];gold={s:V['oracle'](s,ws)[0] for s in seeds}
        def one(k,s,n):
            pr=run(d/k,d/'in',d/'cfg',d/'out',env=env);l=next(x for x in pr.stderr.splitlines() if x.startswith('NIRAL-INPUT ')).split();ticks=list(map(int,l[2:3+n]))
            if int(l[1])!=n+1 or (d/'out').read_bytes()!=gold[s]:raise ValueError(('result mismatch',k,s))
            return (ticks[-1]-ticks[1])/(n-1)/1e6 if n>1 else None
        for s in seeds:
            (d/'cfg').write_bytes(struct.pack('<2q',1,s))
            for k in cases:one(k,s,1)
        (d/'cfg').write_bytes(struct.pack('<7q',1,*seeds));data['integer_reference_sha256']={s:sha(b) for s,b in gold.items()}
        for no,cpu in enumerate(a.cpus):
            os.sched_setaffinity(0,{cpu});rows=[]
            for i in range(-2,a.rounds):
                j=i%3;order=cases[j:]+cases[:j]
                if (i//3+no)%2:order.reverse()
                row={k:one(k,seeds[-1],6) for k in order}
                if i>=0:rows.append(row)
            med={k:statistics.median(x[k] for x in rows) for k in cases}
            data['runs'][cpu]={'median_ms_per_frame':med,'paired_raw':rows};print(cpu,med,flush=True)
    a.output.write_text(json.dumps(data,indent=1)+'\n')
if __name__=='__main__':main()
