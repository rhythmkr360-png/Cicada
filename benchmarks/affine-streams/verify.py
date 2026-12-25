#!/usr/bin/env python3
"""Reproduce the GCC-guided pointer-induction comparison on unmodified programs."""
import argparse,json,os,platform,random,runpy,statistics,subprocess,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
S=ROOT/'benchmarks/direct-fp-memory'
V=runpy.run_path(str(S/'verify.py'))
run,build,sha,code_size,inputs,CPP=[V[k] for k in ('run','build','sha','code_size','inputs','CPP')]
BASE='46055c3f979af8af6720e7be94fd1b97d14de799'
OFF='--no-affine-streams'

def timed(bins,data,want,cpu,rounds):
    saved=os.sched_getaffinity(0);rng=random.Random(20261225+cpu)
    times={k:[] for k in ('previous','streams','g++','g++ no vectorization')}
    try:
        os.sched_setaffinity(0,{cpu})
        for i in range(rounds+4):
            seq=list(times);rng.shuffle(seq)
            for k in seq:
                begin=time.perf_counter_ns();got=run(bins[k],data);ms=(time.perf_counter_ns()-begin)/1e6
                assert got==want
                if i>=4:times[k].append(ms)
    finally:os.sched_setaffinity(0,saved)
    ratios=[a/b for a,b in zip(times['previous'],times['streams'])]
    return {'cpu':cpu,'paired_median_speedup':statistics.median(ratios),'paired_wins':sum(x>1 for x in ratios),
            'median_ms':{k:statistics.median(v) for k,v in times.items()},'milliseconds':times}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--cpu',action='append',default=[],type=int)
    p.add_argument('--rounds',default=40,type=int);p.add_argument('--dump-assembly',type=Path)
    a=p.parse_args();assert a.rounds>0 and all(x in os.sched_getaffinity(0) for x in a.cpu)
    assert run('git','-C',a.baseline,'rev-parse','HEAD').decode().strip()==BASE
    gver=run('g++','--version').decode().splitlines()[0]
    cpu=next(x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name'))
    r=dict(parent=BASE,compiler_sha256={x:sha((ROOT/x).read_bytes()) for x in ('affine_streams.py','typed_x64.py','native_x64.py','niral.py')},
           cpp_flags=CPP,cpp_no_vectorization_extra_flags=['-fno-tree-vectorize'],compiler=gver,platform=platform.platform(),cpu=cpu,
           method='Unchanged parent benchmark sources/inputs and independent full-output oracles. Whole process: startup, input, allocation, eight traversals and checksum. No output-file write when timed. Four warmups, randomized paired order, CPU affinity; each millisecond sample retained.',
           workloads={},unchanged={})
    if a.dump_assembly:a.dump_assembly.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as path:
        d=Path(path)
        for n in ('diffusion','particle'):
            src=S/(n+'.cicada');cpp=S/(n+'.cpp');data=d/'input';out=d/'out'
            bins={k:d/k.replace(' ','-') for k in ('previous','off','streams','packed','O0','C','g++','g++ no vectorization')}
            build(a.baseline,src,bins['previous']);build(ROOT,src,bins['off'],OFF);build(ROOT,src,bins['streams'])
            run(sys.executable,ROOT/'cicada.py','pack',src,'-o',d/'packed.nb')
            build(ROOT,d/'packed.nb',bins['packed']);build(ROOT,src,bins['O0'],'-O0')
            build(ROOT,src,bins['C'],'--backend','c')
            assert bins['off'].read_bytes()==bins['previous'].read_bytes() and bins['packed'].read_bytes()==bins['streams'].read_bytes()
            run('g++',*CPP,cpp,'-o',bins['g++']);run('g++',*CPP,'-fno-tree-vectorize',cpp,'-o',bins['g++ no vectorization'])
            raw,answer,num,total=inputs(n);data.write_bytes(raw);want=f'{total}\n'.encode()
            for k,b in bins.items():
                out.unlink(missing_ok=True)
                assert run(b,data,out)==want and out.read_bytes()==answer,(n,k)
            stats=json.loads(run(sys.executable,ROOT/'cicada.py','opt-report',src,'-O3'))['counts']
            assert stats['affine_stream_loops']==1
            if a.dump_assembly:
                asm=a.dump_assembly
                run('g++',*CPP,'-S','-fverbose-asm','-fopt-info-vec-all='+str(asm/(n+'-gcc-vector.txt')),cpp,'-o',asm/(n+'-gcc.s'))
                for k in ('previous','streams'):
                    (asm/(n+'-'+k+'.s')).write_bytes(run('objdump','-D','-b','binary','-m','i386:x86-64',bins[k]))
            v=r['workloads'][n]=dict(source_sha256={'cicada':sha(src.read_bytes()),'cpp':sha(cpp.read_bytes())},
                                    input_sha256=sha(raw),output_sha256=sha(answer),checked_values=num,checksum=total,
                                    executable_sha256={k:sha(b.read_bytes()) for k,b in bins.items()},
                                    rx_bytes={k:code_size(bins[k].read_bytes()) for k in ('previous','streams')},
                                    fast_pointer_count=stats['affine_stream_pointers'],fast_memory_sites=stats['affine_stream_accesses'],
                                    off_matches_previous=True,packed_matches_source=True,
                                    timed=[timed(bins,data,want,cpu,a.rounds) for cpu in a.cpu])
            print(n,num,[(t['cpu'],t['median_ms'],t['paired_wins']) for t in v['timed']],flush=True)
        for name,rel,own in [('room','vector-return-helpers/room','checked'),('Sobel','small-select-loops/sobel','manual'),
                            ('telemetry','affine-bases/telemetry','manual'),('exposure','branchless-integer-updates/exposure','manual'),
                            ('chroma','cached-field-spans/chroma','manual')]:
            s=ROOT/'benchmarks'/(rel+'.cicada')
            for root,key in [(ROOT,'a'),(a.baseline,'b')]:build(root,s,d/key,ownership=own)
            assert (d/'a').read_bytes()==(d/'b').read_bytes(),name
            r['unchanged'][name]=sha((d/'a').read_bytes())
    a.output.write_text(json.dumps(r,sort_keys=True,indent=2)+'\n')
if __name__=='__main__':main()
