#!/usr/bin/env python3
"""Fairness control: explicitly precompute the same four depth terms in C++ and Rust."""
import argparse,json,os,runpy,shlex,statistics,struct,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;BM=HERE.parent;ROOT=BM.parent
B=runpy.run_path(str(HERE/'bench.py'));V=B['V'];run=B['run'];sha=B['sha']
def sub(s,a,b):
    if s.count(a)!=1:raise ValueError('volume source no longer has expected expression: '+a)
    return s.replace(a,b)
def refs():
    c=(BM/'volume-rays/volume.cpp').read_text()
    c=sub(c,'static double norm(double a,double b,double c){return a*a+b*b+c*c;}','''#include <array>
struct Sample {double tx,ty,a,b;};
constexpr std::array<Sample,48> make_samples(){
 std::array<Sample,48> out{};
 for(int j=0;j<48;j++){double z=(j-24)/16.0;out[j]={z*0.125,z*0.0625,(z+0.125)*(z+0.125),(z-0.25)*(z-0.25)};}
 return out;
}
static constexpr auto tab=make_samples();
static double norm2(double a,double b,double z2){return a*a+b*b+z2;}''')
    c=sub(c,'double z=(j-24)/16.0,x=sx+z*0.125,y=sy-z*0.0625;','const auto& s=tab[j];double x=sx+s.tx,y=sy-s.ty;')
    c=sub(c,'norm(x-0.375-shift,y+0.125,z+0.125)','norm2(x-0.375-shift,y+0.125,s.a)')
    c=sub(c,'norm((x+0.625+shift)*0.75,(y-0.25)*1.25,z-0.25)','norm2((x+0.625+shift)*0.75,(y-0.25)*1.25,s.b)')
    r=(BM/'volume-rays/volume.rs').read_text()
    r=sub(r,'fn norm(a:f64,b:f64,c:f64)->f64{a*a+b*b+c*c}', '''const fn samples()->[[f64;4];48]{
 let mut out=[[0.;4];48];let mut j=0;
 while j<48{let z=(j as i32-24) as f64/16.;out[j]=[z*0.125,z*0.0625,(z+0.125)*(z+0.125),(z-0.25)*(z-0.25)];j+=1;}out
}
static TAB:[[f64;4];48]=samples();
fn norm2(a:f64,b:f64,z2:f64)->f64{a*a+b*b+z2}''')
    r=sub(r,'for j in 0..48{','for s in TAB.iter(){')
    r=sub(r,'let z=(j-24) as f64/16.0;let x=sx+z*0.125;let y=sy-z*0.0625;','let x=sx+s[0];let y=sy-s[1];')
    r=sub(r,'norm(x-0.375-shift,y+0.125,z+0.125)','norm2(x-0.375-shift,y+0.125,s[2])')
    r=sub(r,'norm((x+0.625+shift)*0.75,(y-0.25)*1.25,z-0.25)','norm2((x+0.625+shift)*0.75,(y-0.25)*1.25,s[3])')
    return c,r
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cpus',type=int,nargs='+',required=True);p.add_argument('--rounds',type=int,default=24);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.rounds<6 or a.rounds%6:p.error('select a positive multiple of 6')
    allowed=os.sched_getaffinity(0)
    if any(cpu not in allowed for cpu in a.cpus):p.error('requested CPU not available')
    data={'note':'Manually tabled C++ and Rust: only the four induction-only values were changed to handcrafted compile-time tables. Niral source unchanged. Same renderer, six oracle frames, single worker. Median of five post-first frames per timed process. Three contenders rotate through all positions/directions, plus two warmups. Demonstrates that table lookup is not a language-exclusive capability.','rounds':a.rounds,'runs':{}}
    with tempfile.TemporaryDirectory(prefix='niral-table-control-') as td:
        d=Path(td);c,r=refs();(d/'table.cpp').write_text(c);(d/'table.rs').write_text(r);data['tabled_source_sha256']={'cpp':sha(c.encode()),'rust':sha(r.encode())}
        cases=['niral_auto','cpp_manual','rust_manual']
        run(sys.executable,ROOT/'niral.py','build',BM/'volume-rays/volume.nr','-O3','-o',d/cases[0])
        run(*shlex.split(os.environ.get('CXX','c++')),'-O3','-std=c++17','-march=x86-64','-ffp-contract=off',d/'table.cpp','-o',d/cases[1])
        run(*shlex.split(os.environ.get('RUSTC','rustc')),'--edition=2021','-C','opt-level=3','-C','target-cpu=x86-64','-C','codegen-units=1',d/'table.rs','-o',d/cases[2])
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
