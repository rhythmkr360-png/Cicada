#!/usr/bin/env python3
"""Meter source-only ablation: rolling, chains and scalar min without core changes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
import tiktoken
from measure import m,HERE,PARENT

def pieces(s):
    starts=(':names\n','@1:sample','@2:tariff','@7:demand','@8:trends','@10:shift','limit:=750;')
    offsets=[s.index(k) for k in starts]+[len(s)]
    return [s[a:b] for a,b in zip(offsets,offsets[1:])]

def variants():
    base=pieces((HERE/'meter-baseline.nr').read_text())
    new=pieces((HERE/'meter.nr').read_text())
    assert all(base[j]==new[j] for j in (0,4,6))
    masks={'baseline':(), 'rolling_only':(3,), 'chains_only':(1,2),'min_only':(5,),
           'chains_min':(1,2,5),'all':(1,2,3,5)}
    return {k:''.join(new[j] if j in mask else base[j] for j in range(len(base))) for k,mask in masks.items()}

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path)
    p.add_argument('--cpus',nargs='+',type=int,default=[5,8]);p.add_argument('--rounds',type=int,default=24);a=p.parse_args()
    allowed=set(os.sched_getaffinity(0))
    if not set(a.cpus)<=allowed or a.rounds<24 or a.rounds%12:raise ValueError('Use permitted CPUs; rounds >=24 and divisible by 12')
    enc=[tiktoken.get_encoding(k) for k in ('o200k_base','cl100k_base')]
    variants_=variants()
    result={'parent':PARENT,'method':'Six source-only variants of exact meter, checked full oracle at 750/700; source and packed images identical within each variant. Fresh -O3 processes, balanced rotation and reversal over each 12-round block, same full verified stdout, CPU pinned. Startup/compute/allocation/output included, compile excluded. No other-language timing.',
             'cpus':a.cpus,'rounds':a.rounds,'variants':{},'samples':{},'summary':{}}
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);cmds={}
        for name,src in variants_.items():
            path=d/(name+'.nr');evidence={}
            for threshold in (750,700):
                path.write_text(src.replace('limit:=750;','limit:='+str(threshold)+';'))
                evidence[str(threshold)]=m.native(d,path,m.oracle.output(threshold))
            path.write_text(src);out=d/name
            m.cli(d,'build',path,'--ownership','checked','-O3','-o',out);cmds[name]=out
            result['variants'][name]={'source_sha256':m.sha(src),'tokens':{e.name:len(e.encode_ordinary(src)) for e in enc},'oracle':evidence}
        want=m.oracle.output(750)
        try:
            for cpu in a.cpus:
                os.sched_setaffinity(0,{cpu})
                keys=list(cmds);samples={k:[] for k in keys}
                def once(k):
                    start=time.perf_counter_ns();p=subprocess.run([cmds[k]],capture_output=True,cwd=d);ns=time.perf_counter_ns()-start
                    if p.returncode or p.stdout!=want:raise ValueError('timing oracle mismatch '+k)
                    return ns
                for k in keys:
                    once(k);once(k)
                for j in range(a.rounds):
                    order=keys[j%6:]+keys[:j%6]
                    if (j//6)%2:order.reverse()
                    for k in order:samples[k].append(once(k))
                stats={}
                for k,ns in samples.items():
                    ms=[v/1e6 for v in ns];q=statistics.quantiles(ms,n=4,method='inclusive')
                    stats[k]={'median_ms':statistics.median(ms),'q1_ms':q[0],'q3_ms':q[2],
                              'paired_baseline_over_variant':statistics.median(x/y for x,y in zip(samples['baseline'],ns)),
                              'faster_pairs':sum(y<x for x,y in zip(samples['baseline'],ns))}
                result['samples'][str(cpu)]=samples;result['summary'][str(cpu)]=stats
        finally:os.sched_setaffinity(0,allowed)
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    for k,v in result['variants'].items():print(k,v['tokens'],[(c,s[k]['median_ms'],s[k]['faster_pairs']) for c,s in result['summary'].items()])

if __name__=='__main__':main()
