#!/usr/bin/env python3
"""Verify each NASA image pass on the selected Vulkan device. Hardware-only by default."""
import argparse,hashlib,json,os,platform,shlex,statistics,struct,subprocess,sys,tempfile,time
from pathlib import Path
from PIL import Image,__version__ as pillow
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];SOURCE=HERE.parent/'compact-input'/'image.nr'
sys.path.insert(0,str(HERE.parent/'parallel-input'));from bench_image import DIGEST,SOURCE as URL,oracle,pixel
sys.path.insert(0,str(ROOT/'gpu'));from build_runner import build
def sha(data):return hashlib.sha256(data).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('jpeg',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--allow-software',action='store_true');p.add_argument('--device',type=int);p.add_argument('--rounds',type=int,default=5);a=p.parse_args()
    if not 1<=a.rounds<=50:p.error('rounds must be 1..50')
    if sha(a.jpeg.read_bytes())!=DIGEST:p.error('unexpected JPEG digest')
    with Image.open(a.jpeg) as im:dim=list(im.size);raw=im.convert('RGBA').tobytes()
    n=len(raw)//4;assert dim==[1024,574] and n==587776
    seeds=[(j*61+31)%257 for j in range(8)];want,summary=oracle(raw,len(seeds))
    flags=(['--allow-software'] if a.allow_software else [])+(['--device',str(a.device)] if a.device is not None else [])
    def run(*args,**kw):return subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=120,check=True,**kw)
    trusted=['niral.py','gpu_kernel.py','gpu/x23_vulkan.c','gpu/build_runner.py','benchmarks/compact-input/image.nr','benchmarks/gpu-x23/verify_image.py']
    report={'dataset':URL,'source_jpeg_sha256':DIGEST,'dimensions':dim,'pixels':n,'raw_input_sha256':sha(raw),'expected_final_sha256':sha(want),'pillow':pillow,'platform':platform.platform(),'source_sha256':{p:sha((ROOT/p).read_bytes()) for p in trusted},'requested_allow_software':a.allow_software,'seeds':seeds,'rounds':a.rounds,'phase_notes':'Wall clock on host, not GPU timestamp queries. Host-visible mapped buffers, no dedicated staging/DMA measurement. Setup includes driver and pipeline; its shader cache may be warm. Dispatch phase includes command recording + queue submit + wait; first/last also include ordering barriers. All eight transforms re-read the same resident input, returning only final bytes. Wall includes file I/O, executable launch and cleanup; excludes JPEG decode/compilation. Do not compare software ICD results to a physical GPU or the earlier CPU benchmark protocol.'}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);exe=d/'vk';cpu=d/'cpu';src=d/'in.rgba';out=d/'out.rgba';cfg=d/'cfg';spv=d/'kernel.spv'
        build(SOURCE,2,exe);run(sys.executable,ROOT/'niral.py','gpu-kernel',SOURCE,2,'-o',spv)
        report['spirv_sha256']=sha(spv.read_bytes());report['spirv_bytes']=spv.stat().st_size
        report['glslang_version']=run('glslangValidator','--version').stdout.splitlines()[0];report['spirv_val_version']=run('spirv-val','--version').stdout.splitlines()[0]
        report['devices']=json.loads(run(exe,'--list').stdout)
        src.write_bytes(raw);run(sys.executable,ROOT/'niral.py','build',SOURCE,'-O','3','-o',cpu)
        cfg.write_bytes(struct.pack('<3q',8,8,1));cp=run(cpu,src,cfg,out)
        assert cp.stdout.strip()==summary and out.read_bytes()==want;report['native_cpu_x23_final_exact']=True
        def dispatch(strengths,expected):
            out.unlink(missing_ok=True);start=time.perf_counter_ns()
            resp=run(exe,*flags,src,out,n,*strengths);wall=(time.perf_counter_ns()-start)/1e6
            got=out.read_bytes()
            if got!=expected:
                at=next((i for i,(a,b) in enumerate(zip(got,expected)) if a!=b),min(len(got),len(expected)))
                raise ValueError(f'pixel mismatch, first byte at {at}')
            row=json.loads(resp.stdout);row['whole_process_ms']=wall;return row
        exact=[]
        for seed in seeds:
            ref=b''.join(pixel(raw,i,seed) for i in range(n));single=dispatch([seed],ref)
            exact.append({'seed':seed,'checked_pixels':n,'sha256':sha(ref),'dispatch_commands':single['vk_dispatch_commands']})
        report['independent_full_frame_per_seed']=exact
        dispatch(seeds,want) # unmeasured warmup, no assumption of a cold driver cache
        rows=[dispatch(seeds,want) for _ in range(a.rounds)]
        assert sha(src.read_bytes())==report['raw_input_sha256']
        if not a.allow_software:assert all(r['hardware_class'] for r in rows)
        report['selected_device']=rows[0]['device'];report['selected_device_type']=rows[0]['device_type'];report['hardware_class']=rows[0]['hardware_class'];report['source_unchanged']=True;report['samples']=rows
        report['median_ms']={k:statistics.median(r[k] for r in rows) for k in ['device_pipeline_setup_ms','buffer_setup_ms','host_upload_ms','host_readback_ms','file_write_ms','whole_process_ms']}
        report['median_ms']['dispatch_wait_per_pass_amortized']=statistics.median(sum(r['record_submit_wait_ms'])/len(seeds) for r in rows)
    a.output.write_text(json.dumps(report,indent=1)+'\n');print(report['selected_device'],report['selected_device_type'],n,'pixels exact for each of',len(seeds),'seeds;',report['median_ms'])
if __name__=='__main__':main()
