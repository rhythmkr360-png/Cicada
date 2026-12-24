#!/usr/bin/env python3
"""Compare an actual bounded volume shader against independent geometry and native CPU implementations."""
import argparse,hashlib,json,os,platform,random,shlex,shutil,statistics,struct,subprocess,sys,tempfile,time,zlib
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
W,H=256,144;N=W*H
SEEDS=(0,5,-7,12,-(1<<63),(1<<63)-1)
def sha(v):return hashlib.sha256(v).hexdigest()
def run(*args,env=None):return subprocess.run(list(map(str,args)),env=env,check=True,capture_output=True,text=True,timeout=180)
def oracle(seed,words):
    """Integer-only independent geometry in 1/1024 world units (not Niral/GLSL floats)."""
    data=bytearray(N*4);hits=[0]*4;tangent=[0,0]
    shift=((abs(seed)%17)*(1 if seed>=0 else -1))*32
    for i,v in enumerate(words):
        y,x=divmod(i,W);px=(x-128)*16;py=(y-72)*16;warm=cool=0
        for j in range(-24,24):
            z=j*64;rx=px+j*8;ry=py-j*4
            # R1^2=49/64, R2^2=9/16. Ellipsoid anisotropy includes 3/4 and 5/4 axes.
            a=(49<<14)-((rx-384-shift)**2+(ry+128)**2+(z+128)**2)
            b=(9<<16)-(((rx+640+shift)*3//4)**2+((ry-256)*5//4)**2+(z-256)**2)
            if a>0:warm+=a>>16
            elif not a:tangent[0]+=1
            if b>0:cool+=b>>15
            elif not b:tangent[1]+=1
        hits[int(warm>0)+2*int(cool>0)]+=1
        k=v%5
        data[i*4:i*4+4]=bytes((min(255,10+k+warm+cool//8),min(255,14+k+warm//2+cool//2),min(255,25+k+warm//7+cool*2),255))
    return bytes(data),{'background_warm_cool_overlap':hits,'exact_surface_samples':tangent}
def png(raw):
    def chunk(kind,v):return struct.pack('>I',len(v))+kind+v+struct.pack('>I',zlib.crc32(kind+v))
    rows=b''.join(b'\0'+raw[i:i+W*4] for i in range(0,len(raw),W*4))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',W,H,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(rows,9))+chunk(b'IEND',b'')
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--allow-software',action='store_true');ap.add_argument('--device',type=int)
    ap.add_argument('--rounds',type=int,default=7);ap.add_argument('--order-seed',type=int,default=8017);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--preview',type=Path)
    a=ap.parse_args()
    if not 1<=a.rounds<=100:ap.error('rounds must be 1..100')
    if sys.byteorder!='little' or not sys.platform.startswith('linux'):ap.error('Linux little endian required')
    cores=sorted(os.sched_getaffinity(0));one=cores[0];chosen=[];seen=set()
    for c in cores:
        top=Path(f'/sys/devices/system/cpu/cpu{c}/topology')
        try:pair=((top/'physical_package_id').read_text().strip(),(top/'core_id').read_text().strip())
        except OSError:pair=(0,c)
        if pair not in seen:chosen.append(c);seen.add(pair)
    many=chosen[:8] or [one];manylabel=f'niral_cpu_{len(many)}'
    cc=shlex.split(os.environ.get('CC','cc'));cpp=shlex.split(os.environ.get('CXX','c++'));rs=shlex.split(os.environ.get('RUSTC','rustc'))
    results={'image_dimensions':[W,H],'samples_per_ray':48,'pixel_count':N,'sample_positions_per_frame':N*48,'seeds':SEEDS,'rounds':a.rounds,'order_seed':a.order_seed,'warmup':'one complete interleaved untimed pass, then each six-frame process excludes its first frame from steady-state rate','platform':platform.platform(),
             'cpu_single_affinity':[one],'cpu_parallel_and_runner_affinity':many,'cxx_version':run(*cpp,'--version').stdout.splitlines()[0],'rustc_version':run(*rs,'-Vv').stdout,'shader_tools':{},'oracle':{},'timings':[],
             'method':'One worker for language comparisons, same core, six runtime seeds, same binary64 math and compact u32 data. Five post-first frames timed between markers on CPU; Vulkan measures record, submit and fence wait. No display/swapchain or GPU timestamps. Whole program includes I/O, startup and output. Vulkan runner explicitly reports adapter and uses at most the separate multicore affinity. No cross-backend GPU speed claim.'}
    words=[i*2654435761&0xffffffff for i in range(N)];raw=struct.pack('<%dI'%N,*words);results['input_sha256']=sha(raw)
    gold={}
    with tempfile.TemporaryDirectory(prefix='nr-volume-') as tmp:
        d=Path(tmp);src=HERE/'volume.nr';inp=d/'input';cfg=d/'cfg';out=d/'out';cpu=d/'native';vkn=d/'vk';cxx=d/'cpp';rust=d/'rust';shim=d/'marker.so';spv=d/'k.spv'
        run(sys.executable,ROOT/'niral.py','build',src,'-O','3','-o',cpu);run(sys.executable,ROOT/'gpu'/'build_runner.py',src,2,'-o',vkn)
        run(sys.executable,ROOT/'niral.py','gpu-kernel',src,2,'-o',spv);run('spirv-val','--target-env','vulkan1.1',spv)
        run(*cpp,'-O3','-std=c++17','-ffp-contract=off',HERE/'volume.cpp','-o',cxx)
        run(*rs,'--edition','2021','-C','opt-level=3',HERE/'volume.rs','-o',rust)
        run(*cc,'-O2','-fPIC','-shared',ROOT/'benchmarks'/'parallel-input'/'phase_clock.c','-o',shim,'-ldl')
        inp.write_bytes(raw);results['spirv_sha256']=sha(spv.read_bytes());results['sources_sha256']={p.name:sha(p.read_bytes()) for p in (src,HERE/'volume.cpp',HERE/'volume.rs',Path(__file__))}
        for t in ('glslangValidator','spirv-val'):results['shader_tools'][t]=run(t,'--version').stdout.splitlines()[0]
        results['devices']=json.loads(run(vkn,'--list').stdout);args=(['--allow-software'] if a.allow_software else [])+(['--device',a.device] if a.device is not None else [])
        cases={'niral_cpu_1':(cpu,1,[one]),'cpp_cpu_1':(cxx,1,[one]),'rust_cpu_1':(rust,1,[one]),'niral_vulkan':(vkn,0,many)}
        if len(many)>1:cases[manylabel]=(cpu,len(many),many)
        env={**os.environ,'LD_PRELOAD':str(shim)}
        def execute(name,seeds):
            exe,workers,aff=cases[name];out.unlink(missing_ok=True);meta=None
            if workers:
                cfg.write_bytes(struct.pack('<'+'q'*(len(seeds)+1),workers,*seeds));cmd=[exe,inp,cfg,out];e=env
            else:cmd=[exe,*args,inp,out,N,*seeds];e=None
            t=time.perf_counter_ns();p=run('taskset','-c',','.join(map(str,aff)),*cmd,env=e);wall=(time.perf_counter_ns()-t)/1e6
            if workers:
                line=next(l for l in p.stderr.splitlines() if l.startswith('NIRAL-INPUT ')).split()
                if int(line[1])!=len(seeds)+1:raise ValueError('missing CPU frame marker')
                stamps=list(map(int,line[2:3+len(seeds)]));ms=[(b-a)/1e6 for a,b in zip(stamps,stamps[1:])]
            else:
                meta=json.loads(p.stdout);ms=meta['record_submit_wait_ms']
                if not meta['shader_float64_enabled'] or (not a.allow_software and not meta['hardware_class']):raise ValueError('wrong Vulkan feature or adapter')
            if out.read_bytes()!=gold[seeds[-1]]:raise ValueError(f'{name} frame differs for seed {seeds[-1]}')
            return {'whole_process_ms':wall,'frame_ms':ms,**({'vulkan':meta} if meta else {})}
        for seed in SEEDS:
            gold[seed],coverage=oracle(seed,words)
            for case in cases:execute(case,[seed])
            results['oracle'][str(seed)]={'rgba_sha256':sha(gold[seed]),'checked_pixels_per_implementation':N,**coverage}
        if a.preview:a.preview.write_bytes(png(gold[SEEDS[-1]]))
        rng=random.Random(a.order_seed)
        for rnd in range(a.rounds+1):
            names=list(cases);rng.shuffle(names);r={}
            for name in names:r[name]=execute(name,SEEDS)
            if rnd:results['timings'].append(r)
        if inp.read_bytes()!=raw:raise ValueError('input mutated')
        results['medians']={}
        for name in cases:
            rows=[r[name] for r in results['timings']];means=[statistics.mean(r['frame_ms'][1:]) for r in rows]
            ms=statistics.median(means)
            results['medians'][name]={'median_postfirst_frame_ms':ms,'equivalent_offscreen_frames_per_s':1000/ms,'first_frame_ms':statistics.median(r['frame_ms'][0] for r in rows),'six_frame_process_ms':statistics.median(r['whole_process_ms'] for r in rows)}
        results['verified_cases']=list(cases);results['input_unchanged']=True
        a.output.write_text(json.dumps(results,indent=2)+'\n');print(json.dumps(results['medians'],indent=2))
if __name__=='__main__':main()
