#!/usr/bin/env python3
"""Interleaved -O3 ablation; identical programs and inputs; verify full outputs before timing."""
import argparse,hashlib,json,math,os,platform,runpy,shlex,statistics,struct,subprocess,sys,tempfile,time
from pathlib import Path
from PIL import Image
HERE=Path(__file__).resolve().parent;BM=HERE.parent;ROOT=BM.parent
V=runpy.run_path(str(BM/'volume-rays'/'bench_volume.py'));R=runpy.run_path(str(BM/'real-world'/'bench_real.py'));S=runpy.run_path(str(BM/'3d'/'bench_scene.py'))
def sha(b):return hashlib.sha256(b).hexdigest()
def run(*args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,text=True,check=True,timeout=180,env=env)
def grad(w,h,g):
    r=bytearray(w*h)
    for y in range(1,h-1):
        for x in range(1,w-1):
            i=y*w+x;gx=g[i+1]-g[i-1];gy=g[i+w]-g[i-w]
            r[i]=min(255,(gx*gx+gy*gy)//64)
    return bytes(r)
def row_tone(w,h,g):
    out=bytearray()
    for y in range(h):
        row=g[y*w:(y+1)*w]
        # Exact dyadic squares: summing integer squares before scaling is an
        # independent reference for the source's per-pixel floating sums.
        rms=math.sqrt(sum(v*v for v in row)/(65536*w))
        gain=1.0/(0.0625+rms)
        out.extend(min(255,int(v*gain)) for v in row)
    return bytes(out)
def batch(names,op,n,reverse=False):
    ns=list(reversed(names)) if reverse else list(names)
    for keys in S['round_orders'](ns,2):
        for key in keys:op(key)
    rows=[]
    for keys in S['round_orders'](ns,n):rows.append({key:op(key) for key in keys})
    fields=list(rows[0]['new'])
    med={key:{field:statistics.median(row[key][field] for row in rows) for field in fields} for key in names}
    ratios={field:statistics.median(row['new'][field]/row['old'][field] for row in rows) for field in fields}
    return {'median_ms':med,'paired_new_over_old':ratios,'measurements_ms':rows}
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('fixtures',type=Path);ap.add_argument('--baseline',type=Path,help='verify disabled binary against an actual previous checkout');ap.add_argument('--cpu',type=int,required=True)
    ap.add_argument('--study',choices=['bindings','typed-slots','exact-fp-scale','loop-values','buffer-descriptors'],default='bindings',help='select one optimization to isolate; the default reproduces the original study')
    ap.add_argument('--rounds',type=int,default=36);ap.add_argument('--reverse-order',action='store_true');ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
    options={'bindings':'--no-bind-reused-args','typed-slots':'--no-split-typed-slots','exact-fp-scale':'--no-exact-fp-scales','loop-values':'--no-hoist-loop-values','buffer-descriptors':'--no-eager-buffer-descriptors'}
    flag=options[a.study]
    # Pin later changes off when reproducing each historical study.
    fixed=list(options.values())[list(options).index(a.study)+1:] + ['--no-packed-bytes']
    slots=a.study!='bindings'
    if not 4<=a.rounds<=100:ap.error('rounds must be 4..100')
    os.sched_setaffinity(0,{a.cpu})
    prev=a.baseline.resolve() if a.baseline else None
    data={'study':a.study,'rounds':a.rounds,'affinity':sorted(os.sched_getaffinity(0)),'reverse_order':a.reverse_order,'platform':platform.platform(),'method':'Two warmup rounds, balanced interleaving. Outputs checked before timing; every timed result also verified. Volume postfirst=mean of five resident frames after first; CPU programs use identical six seeds and one participant on the same logical CPU. Volume wall includes output I/O; other walls exclude output writing but include process start, input and checksum. No GPU timings.','direct_baseline_comparison':bool(prev),'code':{},'benchmarks':{}}
    prior=json.loads((BM/'real-world'/'mesh-record-project-primary.json').read_text())
    files={name:a.fixtures/name for name in ('FlightHelmet.bin','FlightHelmet.gltf','blue-marble.jpg')}
    data['fixture_sha256']={k:sha(v.read_bytes()) for k,v in files.items()}
    if data['fixture_sha256']['blue-marble.jpg']!='cd67492dc384a2516604b5b0e7432146424025832306b310336e123045900eba':raise ValueError('unexpected NASA source asset')
    for k,v in prior['sha256']['model'].items():
        if data['fixture_sha256'][k]!=v:raise ValueError('unexpected helmet asset')
    with tempfile.TemporaryDirectory(prefix='niral-call-bindings-') as tmp:
        d=Path(tmp);comp=ROOT/'niral.py';rt=d/'ray.nr';rt.write_text(S['source'](True)+S['RUNTIME_MAIN'])
        sets={k:('volume-rays/volume.nr' if k=='volume' else 'bound-inlining/gradient.nr' if k=='gradient' else 'real-world/grayscale.nr' if k=='grayscale' else 'terrain/terrain.nr' if k=='helmet' else rt) for k in ('volume','gradient','grayscale','helmet','rays')}
        if slots:sets['row_tone']='typed-slots/row_tone.nr'
        if a.study in ('loop-values','buffer-descriptors'):sets['byte_search']='loop-values/find-bytes.nr'
        exes={}
        for case,s in sets.items():
            src=BM/s;exe={};recs={}
            for name,flags in [('old',[*fixed,flag]),('new',fixed)]:
                exe[name]=d/(case+name);run(sys.executable,comp,'build',src,'-O','3',*flags,'-o',exe[name])
                r=json.loads(run(sys.executable,comp,'opt-report',src,'-O','3',*flags).stdout);b=exe[name].read_bytes()
                recs[name]={'sha256':sha(b),'bytes':len(b),'value_bound_leaf_calls':r['counts'].get('value_bound_leaf_calls',0),'register_abi_calls':r['counts'].get('register_abi_calls',0)}
                if slots:recs[name]['split_typed_slots']=r['counts'].get('split_typed_slots',0)
                if a.study=='exact-fp-scale':recs[name]['exact_binary64_scales']=r['counts'].get('exact_binary64_scales',0)
                if a.study in ('loop-values','buffer-descriptors'):
                    if a.study=='buffer-descriptors':
                        for v in ('eager_buffer_descriptors','eager_descriptor_accesses','eager_descriptor_lengths'):
                            recs[name][v]=r['counts'].get(v,0)
                    for v in ('hoisted_integer_loop_bounds','hoisted_integer_loop_products'):
                        recs[name][v]=r['counts'].get(v,0)
            if prev:
                base=d/(case+'base');run(sys.executable,prev/'niral.py','build',src,'-O','3','-o',base)
                if base.read_bytes()!=exe['old'].read_bytes():raise ValueError('ablation differs from actual previous compiler: '+case)
            recs['binary_identity']=exe['new'].read_bytes()==exe['old'].read_bytes();recs['source_sha256']=sha(src.read_bytes());data['code'][case]=recs;exes[case]=exe
        cpp=shlex.split(os.environ.get('CXX','c++'));rust=shlex.split(os.environ.get('RUSTC','rustc'));cc=shlex.split(os.environ.get('CC','cc'))
        exes['volume'].update(cpp=d/'cpp',rust=d/'rust')
        run(*cpp,'-std=c++17','-O3','-ffp-contract=off',BM/'volume-rays/volume.cpp','-o',exes['volume']['cpp']);run(*rust,'--edition','2021','-C','opt-level=3',BM/'volume-rays/volume.rs','-o',exes['volume']['rust'])
        if a.study in ('loop-values','buffer-descriptors'):
            exes['gradient'].update(cpp=d/'grad-cpp',rust=d/'grad-rust')
            run(*cpp,'-std=c++17','-O3','-march=x86-64',BM/'loop-values/gradient.cpp','-o',exes['gradient']['cpp'])
            run(*rust,'--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64',BM/'loop-values/gradient.rs','-o',exes['gradient']['rust'])
            data['gradient_references']={k:sha((BM/'loop-values'/('gradient.'+ext)).read_bytes()) for k,ext in [('cpp','cpp'),('rust','rs')]}
        data['cxx_version']=run(*cpp,'--version').stdout.splitlines()[0];data['rustc_version']=run(*rust,'-Vv').stdout.splitlines()[0]
        marker=d/'marker.so';run(*cc,'-O2','-fPIC','-shared',BM/'parallel-input/phase_clock.c','-o',marker,'-ldl');env={**os.environ,'LD_PRELOAD':str(marker)}
        inp=d/'input';out=d/'output';cfg=d/'config';wds=[(i*2654435761)&0xffffffff for i in range(V['N'])];inp.write_bytes(struct.pack('<%dI'%len(wds),*wds))
        seeds=V['SEEDS'];gold={s:V['oracle'](s,wds)[0] for s in seeds}
        def vol(k,ss=seeds):
            cfg.write_bytes(struct.pack('<'+'q'*(len(ss)+1),1,*ss))
            t=time.perf_counter_ns();p=run(exes['volume'][k],inp,cfg,out,env=env);wall=(time.perf_counter_ns()-t)/1e6
            if out.read_bytes()!=gold[ss[-1]]:raise ValueError('volume output differs: '+k)
            c=next(l for l in p.stderr.splitlines() if l.startswith('NIRAL-INPUT ')).split();stamps=list(map(int,c[2:3+len(ss)]))
            if int(c[1])!=len(ss)+1:raise ValueError('wrong number of frame boundaries')
            return {'wall':wall,'postfirst':(stamps[-1]-stamps[1])/(len(ss)-1)/1e6 if len(ss)>1 else 0}
        for s in seeds:
            for k in exes['volume']:vol(k,[s])
        data['benchmarks']['volume']={**batch(exes['volume'],vol,a.rounds,a.reverse_order),'verified_pixels_per_compiler':len(wds)*len(seeds),'oracle_rgba_sha256':{s:sha(b) for s,b in gold.items()}}
        def do_buf(case,b,expected):
            inp.write_bytes(b);total=str(sum(expected)) if case in ('gradient','row_tone') else R['photo_oracle'](b)[1] if case=='grayscale' else R['TERRAIN']['checksum'](expected)
            for k,exe in exes[case].items():
                out.unlink(missing_ok=True);p=run(exe,inp,out)
                if p.stdout.strip()!=str(total) or out.read_bytes()!=expected:raise ValueError(case+' pixel validation mismatch '+k)
            def one(k):
                t=time.perf_counter_ns();p=run(exes[case][k],inp);ms=(time.perf_counter_ns()-t)/1e6
                if p.stdout.strip()!=str(total):raise ValueError(case+' timed checksum mismatch')
                return {'wall':ms}
            data['benchmarks'][case]={**batch(exes[case],one,a.rounds,a.reverse_order),'verified_output_bytes':len(expected),'expected_output_sha256':sha(expected),'input_sha256':sha(b)}
        if a.study in ('loop-values','buffer-descriptors'):
            # Standalone file-indexing workload, not a renderer: find a byte
            # sequence at *all* positions, including unaligned/overlapping ones.
            # 0x3f800000 is the raw little-endian binary32 representation of 1.
            blob=files['FlightHelmet.bin'].read_bytes();pattern=bytes.fromhex('0000803f')
            need=d/'needle';need.write_bytes(pattern);hits=[];next_offset=0
            while (pos:=blob.find(pattern,next_offset))>=0:
                hits.append(pos);next_offset=pos+1
            mask=bytearray(len(blob))
            for pos in hits:mask[pos]=1
            inp.write_bytes(blob);want=f'{len(hits)}\n{sum(hits)}'
            def scan(k,full=False):
                args=[exes['byte_search'][k],inp,need]
                if full:out.unlink(missing_ok=True);args.append(out)
                t=time.perf_counter_ns();p=run(*args);ms=(time.perf_counter_ns()-t)/1e6
                if p.stdout.strip()!=want or full and out.read_bytes()!=mask:
                    raise ValueError('binary pattern matches differ: '+k)
                return {'wall':ms}
            for k in exes['byte_search']:scan(k,True)
            data['benchmarks']['byte_search']={**batch(exes['byte_search'],scan,a.rounds,a.reverse_order),
                'input_sha256':sha(blob),'needle_hex':pattern.hex(),'verified_output_bytes':len(mask),
                'expected_output_sha256':sha(mask),'match_count':len(hits),'offset_sum':sum(hits)}
        im=Image.open(files['blue-marble.jpg']).convert('L');im.thumbnail((1024,1024));w,h=im.size;g=im.tobytes()
        do_buf('gradient',struct.pack('<qq',w,h)+g,grad(w,h,g))
        if slots:do_buf('row_tone',struct.pack('<qq',w,h)+g,row_tone(w,h,g))
        rgba=Image.open(files['blue-marble.jpg']).convert('RGBA');rgba.thumbnail(R['PHOTO_SIZE'],Image.Resampling.LANCZOS);rb=rgba.tobytes();do_buf('grayscale',rb,R['photo_oracle'](rb)[0])
        mesh,nv,nt=R['helmet'](files['FlightHelmet.gltf'],files['FlightHelmet.bin']);inp.write_bytes(mesh)
        rustmesh=d/'rustmesh';run(*rust,'--edition=2021','-C','opt-level=3','-C','codegen-units=1','-C','target-cpu=x86-64',BM/'terrain/terrain.rs','-o',rustmesh)
        run(rustmesh,inp,out);expected=out.read_bytes()
        if sha(expected)!=prior['helmet']['output_sha256']:raise ValueError('Rust helmet mismatch with previous oracle')
        do_buf('helmet',mesh,expected)
        if a.study in ('loop-values','buffer-descriptors'):
            exes['terrain']={**exes['helmet'],'rust':rustmesh}
            tiled=R['TERRAIN']['terrain'](640,400,128,20261221);inp.write_bytes(tiled)
            run(rustmesh,inp,out);do_buf('terrain',tiled,out.read_bytes())
            data['benchmarks']['terrain'].update(grid=128,triangles=32768,views=3,frame=[640,400])
        m=runpy.run_path(str(BM/'real-world/bench_mesh.py'))
        for wide in (False,True):
            mesh,pix,counts=m['pixel_oracle_fixture'](wide);inp.write_bytes(mesh)
            for k,exe in exes['helmet'].items():
                run(exe,inp,out)
                if out.read_bytes()!=pix:raise ValueError('independent edge/depth fixture mismatch')
        data['benchmarks']['helmet'].update(vertices=nv,triangles=nt,brute_small_and_wide_exact=True)
        for k,exe in exes['rays'].items():
            rgb,checksum=S['render']([exe,'640','360','pixels'],640,360)
            if sha(rgb)!=S['REFERENCE_640_360']:raise ValueError('ray pixel mismatch')
        def rays(k):
            t=time.perf_counter_ns();p=run(exes['rays'][k],640,360);ms=(time.perf_counter_ns()-t)/1e6
            if p.stdout.strip()!=str(checksum):raise ValueError('ray checksum mismatch')
            return {'wall':ms}
        data['benchmarks']['rays']={**batch(exes['rays'],rays,a.rounds,a.reverse_order),'verified_pixels':640*360,'rgb24_sha256':sha(rgb)}
    a.output.write_text(json.dumps(data,indent=2)+'\n')
    print({k:(v['median_ms'],v['paired_new_over_old']) for k,v in data['benchmarks'].items()})
if __name__=='__main__':main()
