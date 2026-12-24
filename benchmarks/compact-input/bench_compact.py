#!/usr/bin/env python3
"""Four interleaved native implementations consume the same decoded RGBA8 image.

Historical x22 and Rust must expand/compact it; x23 and compact Rust do not.
Both languages expose a true serial source-loop mode AND a one-participant map.
"""
import argparse,hashlib,io,json,os,platform,random,shlex,statistics,struct,subprocess,sys,tempfile,time
from pathlib import Path
from PIL import Image,__version__ as pillow
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];OLD=HERE.parent/'parallel-input'
sys.path.insert(0,str(OLD))
from bench_image import DIGEST,SOURCE,hashb,oracle,topology

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--rounds',type=int,default=16);p.add_argument('--order-seed',type=int,default=24521);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if not 3<=a.rounds<=80:raise ValueError('rounds out of range')
    src=a.source.read_bytes()
    if hashb(src)!=DIGEST:raise ValueError('unexpected pinned JPEG digest')
    decode=[]
    for i in range(8):
        t=time.perf_counter_ns()
        with Image.open(io.BytesIO(src)) as im:dim=list(im.size);raw=im.convert('RGBA').tobytes()
        if i:decode.append((time.perf_counter_ns()-t)/1e6)
    n=len(raw)//4;reps=8;want,summary=oracle(raw,reps);assert dim==[1024,574] and n==587776
    allowed=sorted(os.sched_getaffinity(0));top=topology();cores=[]
    for c in allowed:
        if c in top and top[c]!=(None,None) and top[c] not in [top[v] for v in cores]:cores.append(c)
    if len(cores)<8:cores=allowed
    levels=[w for w in [0,1,2,4,8] if w<=len(cores)]
    cases={'niral_x22':OLD/'image.nr','niral_x23':HERE/'image.nr','rust_i64':OLD/'image.rs','rust_u32':HERE/'image.rs'}
    labels=[(l,w) for l in cases for w in levels];rust=shlex.split(os.environ.get('RUSTC','rustc'));cc=shlex.split(os.environ.get('CC','cc'))
    def run(cmd,**kw):return subprocess.run(list(map(str,cmd)),capture_output=True,text=True,check=True,timeout=100,**kw)
    phases=['expand_input','first_map','second_map','steady_per_map','scope_close_before_compact','compact_output','whole_process']
    sha=lambda path:hashb(path.read_bytes())
    report={'dataset':{'url':SOURCE,'jpeg_sha256':DIGEST,'jpeg_bytes':len(src),'pillow':pillow,'decoded_dimensions':dim,'input_bytes_all_implementations':len(raw),'input_sha256':hashb(raw),'expected_output_sha256':hashb(want),'expected_checksums':summary.splitlines(),'pixels':n,'extra_edge_strip_pixels':7,'shared_jpeg_decode_ms_excluded':decode},'method':'All consume and return the identical compact RGBA8 representation. Historical i64 kernels require expanding the entire image and compacting the final output. Seven native markers: tiny direct-mode conversion intervals are marker cost, not conversion. Individual processes receive an affinity mask (not per-thread binding). Wall includes launch, file I/O, allocation, eight maps, final checksum, and shutdown. Parallel scaling is also reported vs the same callback with one participant; ordinary scalar Niral compact loop uses four checked byte loads/stores.','rounds':a.rounds,'warmups':2,'maps_per_process':reps,'order_seed':a.order_seed,'platform':platform.platform(),'rustc':run([*rust,'-vV']).stdout,'worker_levels':levels,'process_affinity':{w:cores[:max(1,w)] for w in levels},'guest_topology':{c:top.get(c) for c in allowed},'phase_columns_ms':phases,'sources_sha256':{str(q.relative_to(ROOT)):sha(q) for q in [*cases.values(),HERE/'bench_compact.py',OLD/'bench_image.py',OLD/'phase_clock.c',ROOT/'parallel_input.py',ROOT/'parallel_pool.py',ROOT/'parallel_runtime.py',ROOT/'parallel_jobs.py',ROOT/'native_x64.py',ROOT/'runtime_x64.py']}}
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);inp=d/'raw';cfg=d/'cfg';out=d/'result';shim=d/'clock.so';bins={}
        for label,path in cases.items():
            dest=d/label;bins[label]=dest
            if label.startswith('niral'):run([sys.executable,ROOT/'niral.py','build',path,'-O','3','-o',dest])
            else:run([*rust,'--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64',path,'-o',dest])
        run([*cc,'-O2','-shared','-fPIC',OLD/'phase_clock.c','-o',shim,'-ldl'])
        report['binaries_sha256']={l:sha(v) for l,v in bins.items()}
        prev=json.loads((OLD/'primary.json').read_text())['binaries_sha256']['niral']
        assert sha(bins['niral_x22'])==prev,'historical x22 Niral executable changed'
        def take(lang,w,expected,expected_buf=None):
            cfg.write_bytes(struct.pack('<3q',w,reps,1));cmd=[bins[lang],inp,cfg]
            if expected_buf is not None:out.unlink(missing_ok=True);cmd.append(out)
            cpus=cores[:max(1,w)];start=time.perf_counter_ns()
            res=run(cmd,env={**os.environ,'LD_PRELOAD':str(shim)},preexec_fn=lambda:os.sched_setaffinity(0,cpus));elapsed=(time.perf_counter_ns()-start)/1e6
            if res.stdout.strip()!=expected or expected_buf is not None and out.read_bytes()!=expected_buf:raise AssertionError((lang,w,res.stdout,expected))
            fields=res.stderr.split();assert fields[:2]==['NIRAL-INPUT','7'] and len(fields)==9,(lang,res.stderr)
            ts=list(map(int,fields[2:]));assert ts==sorted(ts);v=[(y-x)/1e6 for x,y in zip(ts,ts[1:])]
            v[3]/=(reps-2);return v+[elapsed]
        edge=bytes([0,0,0,0,255,255,255,255,255,0,0,1,0,255,0,127,0,0,255,128,1,127,254,253,254,127,1,254]);ew,es=oracle(edge,reps)
        inp.write_bytes(edge)
        for l,w in labels:take(l,w,es,ew)
        inp.write_bytes(raw)
        for l,w in labels:take(l,w,summary,want)
        samples={l:{w:[] for w in levels} for l in cases};rng=random.Random(a.order_seed)
        for i in range(a.rounds+2):
            order=labels.copy();rng.shuffle(order)
            for l,w in order:
                v=take(l,w,summary)
                if i>=2:samples[l][w].append(v)
        med={l:{w:{k:statistics.median(r[j] for r in rows) for j,k in enumerate(phases)} for w,rows in entry.items()} for l,entry in samples.items()}
        def ratios(baseline,rows):return {phases[j]:statistics.median(x[j]/y[j] for x,y in zip(baseline,rows)) for j in [1,2,3,6]}
        report.update(medians_ms=med,paired_improvement_over_previous={w:ratios(samples['niral_x22'][w],samples['niral_x23'][w]) for w in levels},paired_scaling_vs_one_worker={l:{w:ratios(entry[1],rows) for w,rows in entry.items()} for l,entry in samples.items()},samples_ms=samples)
        print({l:{w:[round(v['steady_per_map'],3),round(v['whole_process'],3)] for w,v in entry.items()} for l,entry in med.items()})
    a.output.write_text(json.dumps(report,indent=1)+'\n')
if __name__=='__main__':main()
