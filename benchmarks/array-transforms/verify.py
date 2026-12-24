#!/usr/bin/env python3
"""Matched ranking/catalog edits and optional fresh-process sort comparison."""
import argparse
import json
import os
import random
import runpy
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
import ai_context as ac
scalar=runpy.run_path(str(ROOT/'benchmarks/scalar-queries/verify.py'))
arrays=runpy.run_path(str(ROOT/'benchmarks/array-queries/verify.py'))
build=scalar['build'];run=scalar['run'];sha=scalar['sha'];prompt_counts=arrays['prompt_counts'];driver=arrays['driver']
OLD_SORT=""":names
@1:ordered(v:I)I{
 n:=l(v);a:I=map j in n:v[j];
 ?n>1{
  b:=I(n);width:=1;
  ~width<n{
   start:=0;
   ~start<n{
    mid:=min of start+width,n;end:=min of mid+width,n;
    left:=start;right:=mid;k:=start;
    ~left<mid&&right<end{
     x:=a[left];y:=a[right];
     ?x<=y{b[k]=x;left+=1;}:{b[k]=y;right+=1;}k+=1;
    }
    ~left<mid{b[k]=a[left];left+=1;k+=1;}
    ~right<end{b[k]=a[right];right+=1;k+=1;}
    start=end;
   }
   temp:=a;a=b;b=temp;
   w:=min of width+width,n;width=w;
  }
  f(b);
 }
 ^a;
}
"""
NEW_SORT=""":names
@1:ordered(v:I)I=sort of v
"""
OLD_UNIQUE="""@2:distinct(v:I)I{
 a:=ordered(v);k:=0;
 for j in l(a){x:=a[j];?k==0||x!=a[k-1]{a[k]=x;k+=1;}}
 result:I=map j in k:a[j];f(a);^result;
}
"""
NEW_UNIQUE=""":names
@2:distinct(v:I)I=unique of v
"""
RANK_OLD=OLD_SORT+"""@3:report(v:I)i{
 scale:=2;using a:=ordered(v);
 using descending:I=map j in l(a):a[l(a)-1-j];
 using gaps:I=map j in l(a):(a[j]-descending[j])*scale;
 !l(a);for j in l(a){!a[j],descending[j],gaps[j];}
 ^0;
}
"""
RANK_NEW=NEW_SORT+"""@3:report(v:I)i{
 scale:=2;using a:=ordered(v);using descending:I=reverse of a;
 using gaps:I=zip x,y in a,descending:(x-y)*scale;
 !l(a);for j in l(a){!a[j],descending[j],gaps[j];}
 ^0;
}
"""
RANK_PY="""def report(v):
    scale=2
    a=sorted(v)
    descending=a[::-1]
    gaps=[(x-y)*scale for x,y in zip(a,descending)]
    print(len(a))
    for x,y,g in zip(a,descending,gaps): print(x,y,g,sep="\\n")
"""
RANK_RS="""fn report(v:&[i64]){
    let scale=2;
    let mut a=v.to_vec();a.sort();
    let descending:Vec<_>=a.iter().rev().copied().collect();
    let gaps=a.iter().zip(&descending).map(|(x,y)|(x-y)*scale);
    println!("{}",a.len());
    for ((x,y),g) in a.iter().zip(&descending).zip(gaps){println!("{}\\n{}\\n{}",x,y,g);}
}
"""
CAT_OLD=OLD_SORT+OLD_UNIQUE+"""@3:report(v:I)i{
 cut:=2;using ids:=distinct(v);
 using shown:I=filter j in l(ids):ids[j]>=cut:ids[j];
 using desc:I=map j in l(shown):shown[l(shown)-1-j];
 !l(ids),l(desc);for j in l(ids){!ids[j];}for j in l(desc){!desc[j];}
 ^0;
}
"""
CAT_NEW=NEW_UNIQUE+"""@3:report(v:I)i{
 cut:=2;using ids:=distinct(v);
 using shown:I=filter j in l(ids):ids[j]>=cut:ids[j];
 using desc:I=reverse of shown;
 !l(ids),l(desc);for j in l(ids){!ids[j];}for j in l(desc){!desc[j];}
 ^0;
}
"""
CAT_PY="""def report(v):
    cut=2
    ids=sorted(set(v))
    desc=[x for x in reversed(ids) if x>=cut]
    print(len(ids),len(desc),sep="\\n")
    for x in ids: print(x)
    for x in desc: print(x)
"""
CAT_RS="""fn report(v:&[i64]){
    let cut=2;
    let mut ids=v.to_vec();ids.sort();ids.dedup();
    let desc:Vec<_>=ids.iter().rev().copied().filter(|&x|x>=cut).collect();
    println!("{}\\n{}",ids.len(),desc.len());
    for x in ids{println!("{}",x);}
    for x in desc{println!("{}",x);}
}
"""
def samples():
    fixed=[[],[3],[4,4],[0,0,0],[-6,-5,4,4],list(range(12)),list(range(11,-1,-1)),[7]*32]
    rng=random.Random(20261224)
    return fixed+[[rng.randrange(-50,51) for _ in range(n)] for n in range(1,43)]
def oracle(kind,param,v):
    if kind=='rank':
        a=sorted(v);b=a[::-1]
        return [len(a),*[z for x,y in zip(a,b) for z in (x,y,(x-y)*param)],*v]
    ids=sorted(set(v));desc=[x for x in reversed(ids) if x>=param]
    return [len(ids),len(desc),*ids,*desc,*v]
def study(kind,task,thresholds,variants):
    data=samples();out={'task':task,'cases':len(data),'versions':{}}
    for name,lang,src,pair in variants:
        assert src.count(pair[0])==1,(name,pair)
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/('report.cicada' if lang=='Cicada' else 'report.py' if lang=='Python' else 'report.rs')
            p.write_text(src);ctx=ac.Context(nr,[p],'checked') if lang=='Cicada' else None
            metrics=prompt_counts(p,src,lang,task,pair,ctx)
            changed=src.replace(*pair)
            if ctx:
                target=ctx.packet('slice',ctx.targets(['report']),'interface')['targets'][0]['sha256']
                run(sys.executable,ROOT/'cicada.py','patch',p,'report','--ownership','checked','--expect-context',ctx.snapshot_sha,
                    '--expect',target,'--replace',json.dumps(pair,separators=(',',':')))
                assert p.read_text()==changed
            else:p.write_text(changed)
            result={'source':src,'counts':metrics,'exact_edit':pair,'evidence':{}}
            for stage,code,param in zip(('before','after'),(src,changed),thresholds):
                want=''.join(f'{x}\n' for v in data for x in oracle(kind,param,v)).encode()
                full=code+driver(data,lang)
                if lang=='Cicada':value=build(d,full,want,'023s')
                else:
                    p.write_text(full)
                    if lang=='Python':got=run(sys.executable,p)
                    else:
                        exe=d/'app';run('rustc','--edition=2021','-C','opt-level=3',p,'-o',exe);got=run(exe)
                    if got!=want:raise ValueError((name,stage,'oracle mismatch'))
                    value={'values':len(want.splitlines()),'output':sha(want)}
                result['evidence'][stage]=value
            out['versions'][name]=result
        print(kind,name,'verified',flush=True)
    return out

def timing(cpus,rounds,n=32768):
    # Same generator and result check; explicit/new Cicada are both stable
    # bottom-up mergesort with two buffers and owner swaps. Python and Rust
    # built-in stable sorts use different algorithms. Fresh full process
    # measurements include generation, allocation, sorting, checksum and I/O.
    ci=f'''@0()i{{using v:I=scan seed=123,j in {n}:(seed*1664525+1013904223)%4294967296;
 using a:=ordered(v);checksum:i=sum j in l(a):(j+1)*a[j];!a[0],a[l(a)-1],checksum;^0;}}'''
    py=f"""v=[]
seed=123
for j in range({n}):
    seed=(seed*1664525+1013904223)%4294967296
    v.append(seed)
a=sorted(v)
print(a[0],a[-1],sum((j+1)*x for j,x in enumerate(a)),sep="\\n")
"""
    rs=f"""fn main(){{
 let mut seed=123i64;let mut v=Vec::with_capacity({n});
 for _ in 0..{n}{{seed=(seed*1664525+1013904223)%4294967296;v.push(seed);}}
 let mut a=v.clone();a.sort();
 let checksum:i64=a.iter().enumerate().map(|(j,x)|(j as i64+1)*x).sum();
 println!("{{}}\\n{{}}\\n{{}}",a[0],a[a.len()-1],checksum);
}}"""
    seed=123;v=[]
    for _ in range(n):seed=(seed*1664525+1013904223)%4294967296;v.append(seed)
    a=sorted(v);want=f'{a[0]}\n{a[-1]}\n{sum((j+1)*x for j,x in enumerate(a))}\n'.encode()
    out={'n':n,'output_sha256':sha(want),'rounds':rounds,
         'method':'Fresh process wall time including deterministic generation, allocation, sorting, checksum and output. Explicit/new Cicada use stable bottom-up mergesort. Rust/Python use standard stable sorts (different algorithms). Every execution checks the independent oracle; medians, paired randomized rounds. Not a compiler-only speed claim.','cpus':{}}
    rng=random.Random(65101)
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);commands={}
        for key,src in (('explicit',OLD_SORT+ci),('queries',NEW_SORT+ci)):
            p=d/(key+'.cicada');p.write_text(src);exe=d/key
            run(sys.executable,ROOT/'cicada.py','build',p,'--ownership','checked','-O3','-o',exe);commands[key]=[str(exe)]
        p=d/'sort.py';p.write_text(py);commands['python']=[sys.executable,str(p)]
        p=d/'sort.rs';p.write_text(rs);exe=d/'sort-rust';run('rustc','--edition=2021','-C','opt-level=3',p,'-o',exe);commands['rust']=[str(exe)]
        for cpu in cpus:
            times={k:[] for k in commands}
            for command in commands.values():
                assert run('taskset','-c',cpu,*command)==want
            for _ in range(rounds):
                order=list(commands);rng.shuffle(order)
                for k in order:
                    start=time.perf_counter_ns();got=run('taskset','-c',cpu,*commands[k]);end=time.perf_counter_ns()
                    if got!=want:raise ValueError('timing oracle mismatch')
                    times[k].append((end-start)/1e6)
            out['cpus'][str(cpu)]={'milliseconds':times,'medians':{k:statistics.median(v) for k,v in times.items()}}
    return out
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True,type=Path)
    p.add_argument('--timing-only',action='store_true');p.add_argument('--cpus',nargs='+',type=int,default=[5,8]);p.add_argument('--rounds',type=int,default=16);args=p.parse_args()
    if args.timing_only:
        out=json.loads(args.output.read_text());out['timing']=timing(args.cpus,args.rounds)
    else:
        out={'method':'Measured raw source and actual snapshot-bound whole/focused/slice compiler prompts plus a successful scripted unique fragment replacement. Plain prompts no grammar cards. Oracles include unchanged input. Compiler grammar is the one under test; no AI calls/billing.'}
        out['rank']=study('rank','Raise mirrored rank gap scaling from 2 to 3; preserve sorted and reversed values.',(2,3),[
            ('explicit','Cicada',RANK_OLD,['scale:=2','scale:=3']),('queries','Cicada',RANK_NEW,['scale:=2','scale:=3']),
            ('python','Python',RANK_PY,['scale=2','scale=3']),('rust','Rust',RANK_RS,['scale=2','scale=3'])])
        out['catalog']=study('catalog','Raise display minimum unique ID from 2 to 4, keep full ID list.',(2,4),[
            ('explicit','Cicada',CAT_OLD,['cut:=2','cut:=4']),('queries','Cicada',CAT_NEW,['cut:=2','cut:=4']),
            ('python','Python',CAT_PY,['cut=2','cut=4']),('rust','Rust',CAT_RS,['cut=2','cut=4'])])
    args.output.write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__':main()

