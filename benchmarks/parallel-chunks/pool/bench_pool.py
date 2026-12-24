#!/usr/bin/env python3
"""Compare independent-process cold and in-process repeated x21 voxel generation.
Usage: bench_pool.py --baseline /path/to/eae88d0/checkout --output result.json
"""
import argparse,hashlib,json,os,platform,random,shlex,statistics,struct,subprocess,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;CHUNKS=HERE.parent;ROOT=CHUNKS.parents[1]
sys.path.insert(0,str(CHUNKS))
from bench_chunks import oracle,topology
sha=lambda b:hashlib.sha256(b).hexdigest()
def instrumented():
    text=(CHUNKS/'chunks.nr').read_text()
    for a,b in [('$7:=0;$8:=0;', '$7:=0;$8:=0;$12:=x0(0);x12($12);'),
                ('$7=$7+1;}', '$7=$7+1;?$7==1||$7==2{x12($12);}}x12($12);')]:
        assert text.count(a)==1;text=text.replace(a,b)
    return text
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',required=True,type=Path);p.add_argument('--rounds',default=12,type=int);p.add_argument('--output',required=True,type=Path);p.add_argument('--pilot',action='store_true');a=p.parse_args()
    assert a.baseline.is_dir() and 3<=a.rounds<=80
    ccs=shlex.split(os.environ.get('CC','cc'));rust=shlex.split(os.environ.get('RUSTC','rustc'))
    allowed=sorted(os.sched_getaffinity(0));top=topology();cores=[]
    for c in allowed:
        val=top.get(c,(None,None))
        if val!=(None,None) and val not in [top[k] for k in cores]:cores.append(c)
    if len(cores)<8:cores=allowed
    levels=[w for w in (1,2,4,8) if w<=len(cores)]
    names=['niral_scoped','niral_pool','rust_scoped','rust_pool'];labels=[(n,w) for n in names for w in levels]
    run=lambda cmd,**kw:subprocess.run(list(map(str,cmd)),check=True,capture_output=True,text=True,timeout=90,**kw)
    srcs=[HERE/'bench_pool.py',HERE/'phase_clock.c',HERE/'voxel_pool.rs',CHUNKS/'chunks.nr',CHUNKS/'chunks.rs',ROOT/'parallel_pool.py',ROOT/'parallel_runtime.py',a.baseline/'parallel_runtime.py']
    report={'baseline_commit':'eae88d009215e7f4e392e3845fdae0181f3afd9f','rounds':a.rounds,'warmups':2,'method':'seeded interleaved invocations of all 16 variants. CLOCK_MONOTONIC inside each process (four identical markers); wall includes startup and checksum, no validation file write. Cold/scoped use static splits; both pools claim dynamic disjoint tiles for >=1024 cells per participant. No per-thread pinning.','units':'milliseconds: cold=first map, provision=second map, steady_per_map=(total remaining maps)/(reps-2), whole=process wall time. For timed calls each iteration updates a reproducible sampled-cell recurrence; final full-frame checksum checked.','platform':platform.platform(),'rust':run([*rust,'-vV']).stdout,'affinity_masks':{w:cores[:w] for w in levels},'topology':{c:top.get(c) for c in allowed},'files':{('baseline/' if i==len(srcs)-1 else '')+s.name:sha(s.read_bytes()) for i,s in enumerate(srcs)},'cases':{}}
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);nr=d/'instrumented.nr';nr.write_text(instrumented());report['instrumented_nr_sha256']=sha(nr.read_bytes())
        cfg=d/'cfg';buf=d/'buf';old=d/'before';new=d/'after';rb=d/'rust';shim=d/'clock.so'
        for comp,exe in [(a.baseline,old),(ROOT,new)]:run([sys.executable,comp/'niral.py','build',nr,'-O','3','-o',exe])
        run([*rust,'--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64',HERE/'voxel_pool.rs','-o',rb])
        run([*ccs,'-O2','-shared','-fPIC',HERE/'phase_clock.c','-o',shim,'-ldl'])
        report['binaries']={tag:sha(p.read_bytes()) for tag,p in [('niral_prior',old),('niral_current',new),('rust_reference',rb)]}
        cases=[('tiny',64,130),('one_chunk',4096,34),('world_128_chunks',128*4096,5 if a.pilot else 6)]
        for cname,n,reps in cases:
            seed=731;expected,wanted,counts=oracle(n,reps,seed)
            def take(name,w,verify=False):
                cfg.write_bytes(struct.pack('<4q',n,seed,w,reps))
                cmd=([{'niral_scoped':old,'niral_pool':new}[name]] if name.startswith('niral') else [rb,name.split('_')[-1]])+[cfg]
                if verify:buf.unlink(missing_ok=True);cmd.append(buf)
                # Constrain each measured child; leave the timing parent unpinned.
                # Set child affinity before exec without counting taskset/shim startup.
                begin=time.perf_counter_ns()
                t=run(cmd,env={**os.environ,'LD_PRELOAD':str(shim)},preexec_fn=lambda:os.sched_setaffinity(0,cores[:w]))
                elapsed=(time.perf_counter_ns()-begin)/1e6
                if t.stdout.strip()!=wanted or verify and buf.read_bytes()!=expected:raise AssertionError((cname,name,w,t.stdout,wanted))
                ts=t.stderr.split()
                assert len(ts)==6 and ts[:2]==['NIRAL-PHASE','4'],t.stderr
                v=list(map(int,ts[2:]));assert v==sorted(v)
                return [(v[1]-v[0])/1e6,(v[2]-v[1])/1e6,(v[3]-v[2])/1e6/(reps-2),elapsed]
            for name,w in labels:take(name,w,True)
            measurements={name:{w:[] for w in levels} for name in names};rnd=random.Random(771019)
            for i in range(a.rounds+2):
                order=labels.copy();rnd.shuffle(order)
                for name,w in order:
                    row=take(name,w)
                    if i>=2:measurements[name][w].append(row)
            keys=['cold','provision','steady_per_map','whole']
            summary={name:{w:{k:statistics.median(row[j] for row in rows) for j,k in enumerate(keys)} for w,rows in groups.items()} for name,groups in measurements.items()}
            ratios={lang:{w:{k:statistics.median(row[j]/new[j] for row,new in zip(measurements[lang+'_scoped'][w],measurements[lang+'_pool'][w])) for j,k in enumerate(keys)} for w in levels} for lang in ('niral','rust')}
            report['cases'][cname]={'cells':n,'maps_per_process':reps,'seed':seed,'exact_words_compared_per_mode':n,'expected_final_sha256':sha(expected),'expected_checksums':wanted.splitlines(),**counts,'summary_ms':summary,'paired_scoped_over_pool':ratios,'measurement_order':keys,'measurements_ms':measurements}
            print(cname,[(lang,{'steady_us':round(summary[lang][levels[-1]]['steady_per_map']*1000,2),'cold_ms':round(summary[lang][levels[-1]]['cold'],4)}) for lang in names],flush=True)
    a.output.write_text(json.dumps(report,indent=1)+'\n')
if __name__=='__main__':main()
