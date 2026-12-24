#!/usr/bin/env python3
"""Show both existing hand-tabled and hand-written recurrence baselines."""
import argparse,json,os,runpy,shlex,statistics,struct,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent;BM=HERE.parent;ROOT=BM.parent
B=runpy.run_path(str(HERE/'bench.py'));T=runpy.run_path(str(BM/'induction-tables/compare_tables.py'))
V=B['V'];run=B['run'];sha=B['sha']
def recurrence_refs():
    cpp=(BM/'volume-rays/volume.cpp').read_text().replace('#include <algorithm>','#include <algorithm>\n#include <array>')
    begin=cpp.index('    for(int j=0;j<48;j++){');end=cpp.index('    int k=grain%5;',begin)
    body=cpp[begin:end];a=body.index('        double z=');b=body.index('        if(a>0)')
    cpp=cpp[:begin]+'''    auto sample=[&](int j){
'''+body[a:b]+'''        return std::array<double,2>{a,b};
    };
    auto p=sample(0),q=sample(1),r=sample(2);
    double da=q[0]-p[0],db=q[1]-p[1],dda=(r[0]-q[0])-da,ddb=(r[1]-q[1])-db;
    for(int j=0;j<48;j++){
        if(p[0]>0)warm+=int(p[0]*16.0);
        if(p[1]>0)cool+=int(p[1]*32.0);
        p[0]+=da;da+=dda;p[1]+=db;db+=ddb;
    }
'''+cpp[end:]
    rust=(BM/'volume-rays/volume.rs').read_text()
    begin=rust.index('    for j in 0..48{');end=rust.index('    let k=',begin)
    body=rust[begin:end];a=body.index('        let z=');b=body.index('        if a>')
    rust=rust[:begin]+'''    let sample=|j:i32|{
'''+body[a:b]+'''        (a,b)
    };
    let(mut a,mut b)=sample(0);let(qa,qb)=sample(1);let(ra,rb)=sample(2);
    let(mut da,mut db)=(qa-a,qb-b);let(dda,ddb)=((ra-qa)-da,(rb-qb)-db);
    for _ in 0..48{
        if a>0.{warm+=(a*16.) as i32;} if b>0.{cool+=(b*32.) as i32;}
        a+=da;da+=dda;b+=db;db+=ddb;
    }
'''+rust[end:]
    return cpp,rust
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cpus',type=int,nargs='+',required=True);p.add_argument('--rounds',type=int,default=30);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.rounds<10 or a.rounds%10:p.error('use a positive multiple of 10')
    allowed=os.sched_getaffinity(0)
    if any(cpu not in allowed for cpu in a.cpus):p.error('requested CPU not available')
    data={'note':'Same scalar renderer/inputs and integer oracle at six runtime seeds. Ordinary Niral source vs manual tables (the previous engineering control) and newly authored explicit quadratic forward differences in both other languages. All five rotate all positions and both orders; two warmup rounds. Five post-first resident frames per measurement; one worker, one pinned logical CPU. Not physical GPU or display FPS.','rounds':a.rounds,'runs':{},'source_sha256':{}}
    with tempfile.TemporaryDirectory(prefix='niral-polynomial-tuned-') as td:
        d=Path(td);cases=['niral_auto','cpp_table','rust_table','cpp_recurrence','rust_recurrence']
        run(sys.executable,ROOT/'niral.py','build',BM/'volume-rays/volume.nr','-O3','-o',d/cases[0])
        for variant,(c,r) in [('table',T['refs']()),('recurrence',recurrence_refs())]:
            for lang,src,suffix,compiler,flags in [('cpp',c,'cpp',os.environ.get('CXX','c++'),['-O3','-std=c++17','-march=x86-64','-ffp-contract=off']),('rust',r,'rs',os.environ.get('RUSTC','rustc'),['--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1'])]:
                k=lang+'_'+variant;file=d/(k+'.'+suffix);file.write_text(src);data['source_sha256'][k]=sha(src.encode())
                run(*shlex.split(compiler),*flags,file,'-o',d/k)
        run(*shlex.split(os.environ.get('CC','cc')),'-O2','-shared','-fPIC',BM/'parallel-input/phase_clock.c','-o',d/'clock.so','-ldl')
        env={**os.environ,'LD_PRELOAD':str(d/'clock.so')};ws=[i*2654435761&0xffffffff for i in range(V['N'])]
        (d/'in').write_bytes(struct.pack('<%dI'%len(ws),*ws));seeds=V['SEEDS'];gold={s:V['oracle'](s,ws)[0] for s in seeds}
        def one(k,s,n):
            pr=run(d/k,d/'in',d/'cfg',d/'out',env=env);l=next(x for x in pr.stderr.splitlines() if x.startswith('NIRAL-INPUT ')).split();t=list(map(int,l[2:3+n]))
            if int(l[1])!=n+1 or (d/'out').read_bytes()!=gold[s]:raise ValueError(('result mismatch',k,s))
            return (t[-1]-t[1])/(n-1)/1e6 if n>1 else None
        for s in seeds:
            (d/'cfg').write_bytes(struct.pack('<2q',1,s))
            for k in cases:one(k,s,1)
        (d/'cfg').write_bytes(struct.pack('<7q',1,*seeds));data['frame_sha256']={s:sha(b) for s,b in gold.items()}
        for idx,cpu in enumerate(a.cpus):
            os.sched_setaffinity(0,{cpu});rows=[]
            for i in range(-2,a.rounds):
                j=i%5;order=cases[j:]+cases[:j]
                if (i//5+idx)%2:order.reverse()
                row={k:one(k,seeds[-1],6) for k in order}
                if i>=0:rows.append(row)
            med={k:statistics.median(r[k] for r in rows) for k in cases}
            data['runs'][cpu]={'median_ms_per_frame':med,'paired_raw':rows};print(cpu,med,flush=True)
    a.output.write_text(json.dumps(data,indent=1)+'\n')
if __name__=='__main__':main()
