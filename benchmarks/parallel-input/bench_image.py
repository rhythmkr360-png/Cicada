#!/usr/bin/env python3
"""Pinned NASA image: checked parallel input, matched serial loops, and native RGBA packing."""
import argparse, hashlib, io, json, os, platform, random, shlex, statistics, struct, subprocess, sys, tempfile, time
from pathlib import Path
from PIL import Image, __version__ as pillow
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path.insert(0,str(HERE.parent/'parallel-chunks'))
from bench_chunks import topology,signed
SOURCE='https://assets.science.nasa.gov/content/dam/science/cds/svs/a030000/a030600/a030614/blue_marble_modis_north_america_print.jpg'
DIGEST='cd67492dc384a2516604b5b0e7432146424025832306b310336e123045900eba'
hashb=lambda data:hashlib.sha256(data).hexdigest()
def packed(raw):
    out=bytearray(len(raw)*2)
    for i in range(4):out[i::8]=raw[i::4]
    return bytes(out)
def pixel(raw,i,strength):
    r,g,b,a=raw[4*i:4*i+4];y=(77*r+150*g+29*b+128)>>8
    return bytes((*(x+((y-x)*strength+128)//256 for x in (r,g,b)),a))
def oracle(raw,reps):
    n=len(raw)//4;seen=0
    for r in range(reps):seen=signed(seen*31+int.from_bytes(pixel(raw,(r*5171+3)%n,(r*61+31)%257),'little'))
    mix=((reps-1)*61+31)%257;out=bytearray(len(raw));total=0
    for i in range(n):
        val=pixel(raw,i,mix);out[i*4:i*4+4]=val;total+=int.from_bytes(val,'little')
    return bytes(out),f'{seen}\n{total}'
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--rounds',type=int,default=16);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if not 3<=a.rounds<=80:raise ValueError('rounds out of range')
    rawsrc=a.source.read_bytes()
    if hashb(rawsrc)!=DIGEST:raise ValueError('unexpected JPEG SHA-256; do not silently benchmark a different source')
    prep={'decode_rgba_ms':[],'python_pack_words_ms':[]}
    for i in range(8):
        t0=time.perf_counter_ns()
        with Image.open(io.BytesIO(rawsrc)) as im:dimensions=list(im.size);raw=im.convert('RGBA').tobytes()
        t1=time.perf_counter_ns();wide=packed(raw);t2=time.perf_counter_ns()
        if i:prep['decode_rgba_ms'].append((t1-t0)/1e6);prep['python_pack_words_ms'].append((t2-t1)/1e6)
    assert dimensions==[1024,574] and len(raw)==4*1024*574
    reps=8;n=len(raw)//4;want,summary=oracle(raw,reps);wanted={'prepacked':packed(want),'rgba8':want}
    allowed=sorted(os.sched_getaffinity(0));top=topology();cores=[]
    for c in allowed:
        if top.get(c,(None,None))!=(None,None) and top[c] not in [top[k] for k in cores]:cores.append(c)
    if len(cores)<8:cores=allowed
    levels=[w for w in (0,1,2,4,8) if w<=len(cores)];labels=[(l,w) for l in ('niral','rust') for w in levels]
    rust=shlex.split(os.environ.get('RUSTC','rustc'));cc=shlex.split(os.environ.get('CC','cc'))
    def run(cmd,**kw):return subprocess.run(list(map(str,cmd)),capture_output=True,text=True,check=True,timeout=100,**kw)
    phases=['pack','cold_map','second_map','steady_per_map','scope_close_before_unpack','unpack','whole_process']
    report={'dataset':{'url':SOURCE,'jpeg_sha256':DIGEST,'jpeg_bytes':len(rawsrc),'dimensions':dimensions,'pixels':n,'rgba8_bytes':len(raw),'rgba8_sha256':hashb(raw),'i64_bytes':len(wide),'packed_sha256':hashb(wide),'pillow':pillow,'expected_final_sha256':{k:hashb(v) for k,v in wanted.items()},'expected_checksums':summary.splitlines()},'shared_preparation':prep,'preparation_notes':'Decode and Python zero-extension are outside every native timing. The separate raw RGBA8 mode measures native packing and compaction including first-touch pages; raw data is not silently treated as i64 cells.',
        'rounds':a.rounds,'warmups':2,'maps_per_process':reps,'scope':'Two comparable input representations. Seven monotonic timestamps in each native process; full checksums verified on every timed invocation. Wall time includes process launch, input reads, allocation, all eight transforms, final checksum and shutdown but excludes validation file output and shared JPEG decode.','platform':platform.platform(),'rustc':run([*rust,'-vV']).stdout,'worker_levels':levels,'process_affinity':{w:cores[:max(1,w)] for w in levels},'guest_topology':{c:top.get(c) for c in allowed},'phase_columns_ms':phases,'source_sha256':{p.name:hashb(p.read_bytes()) for p in [HERE/'image.nr',HERE/'image.rs',HERE/'phase_clock.c',Path(__file__),ROOT/'parallel_input.py',ROOT/'parallel_jobs.py',ROOT/'parallel_pool.py',ROOT/'native_x64.py',ROOT/'runtime_x64.py']},'measurements':{}}
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);nb=d/'image-niral';rb=d/'image-rust';shim=d/'clock.so';inp=d/'input';cfg=d/'cfg';out=d/'out'
        run([sys.executable,ROOT/'niral.py','build',HERE/'image.nr','-O','3','-o',nb])
        run([*rust,'--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64',HERE/'image.rs','-o',rb])
        run([*cc,'-O2','-shared','-fPIC',HERE/'phase_clock.c','-o',shim,'-ldl'])
        report['binaries_sha256']={l:hashb(p.read_bytes()) for l,p in [('niral',nb),('rust',rb)]}
        def take(lang,w,idx,layout,oracle_text,oracle_buf=None,repeat=reps):
            cfg.write_bytes(struct.pack('<3q',w,repeat,idx));cmd=[{'niral':nb,'rust':rb}[lang],inp,cfg]
            if oracle_buf is not None:out.unlink(missing_ok=True);cmd.append(out)
            start=time.perf_counter_ns();res=run(cmd,env={**os.environ,'LD_PRELOAD':str(shim)},preexec_fn=lambda:os.sched_setaffinity(0,cores[:max(1,w)]));wall=(time.perf_counter_ns()-start)/1e6
            if res.stdout.strip()!=oracle_text or oracle_buf is not None and out.read_bytes()!=oracle_buf:raise AssertionError((lang,w,layout,res.stdout,oracle_text))
            a=res.stderr.split();assert a[:2]==['NIRAL-INPUT','7'] and len(a)==9,(lang,res.stderr)
            ts=list(map(int,a[2:]));assert ts==sorted(ts);v=[(y-x)/1e6 for x,y in zip(ts,ts[1:])]
            v[3]/=repeat-2;return v+[wall]
        # Regenerate a strip with all channel/alpha extremes independently of the actual photo.
        edge=bytes([0,0,0,0,255,255,255,255,255,0,0,1,0,255,0,127,0,0,255,128,1,127,254,253,254,127,1,254]);edgeout,edgecheck=oracle(edge,reps)
        for idx,layout in enumerate(('prepacked','rgba8')):
            inp.write_bytes(packed(edge) if idx==0 else edge)
            for lang,w in labels:take(lang,w,idx,layout,edgecheck,packed(edgeout) if idx==0 else edgeout)
            inp.write_bytes(wide if idx==0 else raw)
            for lang,w in labels:take(lang,w,idx,layout,summary,wanted[layout])
            samples={l:{w:[] for w in levels} for l in ('niral','rust')};rng=random.Random(54831+idx)
            for i in range(a.rounds+2):
                order=labels.copy();rng.shuffle(order)
                for lang,w in order:
                    result=take(lang,w,idx,layout,summary)
                    if i>=2:samples[lang][w].append(result)
            med={l:{w:{k:statistics.median(row[j] for row in rows) for j,k in enumerate(phases)} for w,rows in pool.items()} for l,pool in samples.items()}
            ratios={l:{w:{k:statistics.median(x[j]/y[j] for x,y in zip(pool[0],v)) for j,k in [(1,'cold_map'),(3,'steady_per_map'),(6,'whole_process')]} for w,v in pool.items()} for l,pool in samples.items()}
            report['measurements'][layout]={'exact_words_or_pixels_per_mode':n,'edge_fixture_pixels_per_mode':len(edge)//4,'medians_ms':med,'paired_speedup_vs_serial':ratios,'samples_ms':samples}
            print(layout,{l:{w:round(z['steady_per_map'],3) for w,z in v.items()} for l,v in med.items()},flush=True)
    a.output.write_text(json.dumps(report,indent=1)+'\n')
if __name__=='__main__':main()
