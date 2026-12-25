#!/usr/bin/env python3
"""Exact-scene ray math comparisons; source changes, not compiler changes."""
import argparse,json,os,platform,random,runpy,statistics,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
V=runpy.run_path(str(ROOT/'benchmarks/direct-fp-memory/verify.py'))
run,build,sha,code_size,CPP=[V[k] for k in ('run','build','sha','code_size','CPP')]
C=['-O3','-std=c17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
BASE='5e8aafcf9983c189be3fd3f7797dd95be49fd48e'
RGB_SHA='0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87'
CHECK=b'814910394356\n'
ANCHOR='total+=r*65536+g*256+b;}}!total;^0;}'

def timed(bins,cpu,rounds):
    saved=os.sched_getaffinity(0);rng=random.Random(1225+cpu)
    times={k:[] for k in bins}
    try:
        os.sched_setaffinity(0,{cpu})
        for i in range(rounds+4):
            seq=list(times);rng.shuffle(seq)
            for k in seq:
                t=time.perf_counter_ns();got=run(bins[k]);dt=(time.perf_counter_ns()-t)/1e6
                assert got==CHECK
                if i>=4:times[k].append(dt)
    finally:os.sched_setaffinity(0,saved)
    return {'cpu':cpu,'median_ms':{k:statistics.median(v) for k,v in times.items()},'raw_ms':times,
        'paired_speedup':{k:statistics.median(a/b for a,b in zip(times[k.split(':')[0]+':original'],v)) for k,v in times.items() if ':' in k},
        'paired_wins':{k:sum(a>b for a,b in zip(times[k.split(':')[0]+':original'],v)) for k,v in times.items() if ':' in k}}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--cpu',type=int,action='append',default=[]);p.add_argument('--rounds',type=int,default=40)
    a=p.parse_args();assert a.rounds>0 and all(c in os.sched_getaffinity(0) for c in a.cpu)
    root=ROOT/'benchmarks'
    report={'tested_compiler_parent':BASE,'platform':platform.platform(),
            'compiler_hashes':{n:sha((ROOT/n).read_bytes()) for n in ('native_x64.py','typed_x64.py','niral.py')},
            'gcc':run('gcc','--version').decode().splitlines()[0],'g++':run('g++','--version').decode().splitlines()[0],
            'cpu':next(x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),
            'gcc_flags':C+['-lm'],'g++_flags':CPP,'rgb_sha256':RGB_SHA,'rgb_components':192000,
            'checksum':int(CHECK),'method':'Same 320x200 room, two spheres, four lights and four maximum bounces. RGB oracle is the original optimized C++ output, frozen SHA256. Every variant verifies all 64,000 pixels, all three channels. Four warmups before randomized paired rounds, whole process without output-file work. C const scene values mirror Cicada immutable scene. Math variants explicitly change FP expressions, are not compiler optimization and need not preserve arbitrary floating inputs.',
            'sources':{},'timings':[]}
    with tempfile.TemporaryDirectory() as path:
        d=Path(path);bins={}
        cpp=root/'reflective-room/room.cpp';ref=d/'cpp';run('g++',*CPP,cpp,'-o',ref)
        expected=run(ref,'--pixels');rgb=bytes(map(int,expected.split()))
        assert len(rgb)==192000 and sha(rgb)==RGB_SHA and run(ref)==CHECK
        bins['C++ original']=ref
        report['sources']['C++ original']=sha(cpp.read_bytes())
        for label in ('original','prepared','prepared-distance','direct-shadow-axis'):
            src=root/'vector-return-helpers/room.cicada' if label=='original' else HERE/(label+'.cicada')
            native=d/(label+'-native');build(ROOT,src,native,ownership='checked');bins['Cicada:'+label]=native
            pack=d/'packed.nb';other=d/'packed'
            run(sys.executable,ROOT/'cicada.py','pack',src,'--ownership','checked','-o',pack)
            build(ROOT,pack,other,ownership='checked');assert native.read_bytes()==other.read_bytes()
            assert run(native)==CHECK
            text=src.read_text();assert text.count(ANCHOR)==1
            pixel=d/'pixels.cicada';pixel.write_text(text.replace(ANCHOR,'total+=r*65536+g*256+b;!r,g,b;}}^0;}'))
            e=d/'pixels'
            for flags in ((),('-O0',),('--backend','c')):
                build(ROOT,pixel,e,*flags,ownership='checked')
                assert run(e)==expected,(label,flags)
            c=HERE/(label+'.c');ce=d/(label+'-c');run('gcc',*C,c,'-lm','-o',ce)
            assert run(ce)==CHECK and run(ce,'--pixels')==expected,label
            bins['C:'+label]=ce
            report['sources'][label]={'Cicada':sha(src.read_bytes()),'C':sha(c.read_bytes()),
                'Cicada_native_sha256':sha(native.read_bytes()),'C_sha256':sha(ce.read_bytes()),
                'Cicada_rx_bytes':code_size(native.read_bytes()),
                'verified':['source','packed identical native code','native O0 all pixels','native O3 all pixels','C backend all pixels','standalone C all pixels']}
            print(label,'exact 192000 RGB components')
        for cpu in a.cpu:
            t=timed(bins,cpu,a.rounds);report['timings'].append(t);print(cpu,t['median_ms'],t['paired_wins'],flush=True)
    a.output.write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
if __name__=='__main__':main()
