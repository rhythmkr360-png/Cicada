#!/usr/bin/env python3
"""Reproduce native self-hosting and verify the shipped executable & 3D scene."""
from pathlib import Path
import hashlib, json, os, platform, shutil, statistics, subprocess, sys, tempfile, time
from make_seed import seed
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'benchmarks'/'3d'))
from bench_scene import entry, decode

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    import argparse
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--benchmark',action='store_true',help='also verify and measure the full 640x360 3D scene against C')
    args=ap.parse_args()
    env={**os.environ,'PATH':'','PYTHONHOME':'/unavailable','CC':'missing'}
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);initial=d/'initial';rt=d/'seed';rt.write_bytes(seed())
        src=ROOT/'bootstrap'/'stage1.nr';shipped=ROOT/'bootstrap'/'niral-stage1-linux-x64'
        def run(cmd,**kwargs):
            return subprocess.run(list(map(str,cmd)),check=True,capture_output=True,**kwargs).stdout
        run([sys.executable,ROOT/'niral.py','build',src,'-O','2','-o',initial])
        a=d/'a';b=d/'b';c=d/'c';pack=d/'self.nb';ref=d/'ref.nb'
        run([initial,src,a,rt],env=env)
        run([a,src,b],env=env)
        run([b,'--pack',src,pack],env=env)
        run([b,pack,c],env=env)
        run([sys.executable,ROOT/'niral.py','pack',src,'-o',ref])
        assert a.read_bytes()==b.read_bytes()==c.read_bytes()==shipped.read_bytes()
        assert pack.read_bytes()==ref.read_bytes()
        report={'platform':platform.platform(),'native_compiler_bytes':a.stat().st_size,
            'source_bytes':src.stat().st_size,'packed_compiler_source_bytes':pack.stat().st_size,'runtime_seed_bytes':rt.stat().st_size,
            'compiler_sha256':sha(a),'packed_sha256':sha(pack),'self_compiled_from_source_twice':True,
            'self_compiled_from_packed_ast':True,'all_generated_compilers_identical':True,
            'matches_shipped_executable':True,'packed_ast_matches_python_reference':True,
            'native_process_PATH_empty':True,'native_process_PYTHONHOME_invalid':True,
            'scope':'Linux x86-64/glibc normal executables; unoptimized direct code generation, native source and packed frontend; Python only used by this verification script and initial seed creation.'}
        if args.benchmark:
            if not shutil.which('gcc'):raise SystemExit('GCC required for benchmark reference')
            w,h=640,360;runs=7
            src_img=d/'image.nr';src_img.write_text(entry(w,h,True))
            src_bench=d/'benchmark.nr';src_bench.write_text(entry(w,h,False))
            si=d/'stage1-image';pi=d/'reference-image';cbin=d/'c-render';sb=d/'stage1';pb=d/'python-o3'
            run([b,src_img,si],env=env)
            run([sys.executable,ROOT/'niral.py','build',src_img,'-O','3','-o',pi])
            run(['gcc','-std=c11','-O3','-ffp-contract=off','-fno-fast-math',ROOT/'benchmarks'/'3d'/'scene'/'scene.c','-o',cbin])
            actual,checksum=decode(run([si],env=env).decode(),w,h)
            reference,rc=decode(run([pi],env=env).decode(),w,h)
            c_rgb,cc=decode(run([cbin,w,h,'pixels'],env=env).decode(),w,h)
            assert actual==reference==c_rgb and checksum==rc==cc
            compile_times={}
            for label,command,output in [('Niral_native_self_hosted',[b,src_bench,sb],sb),
                    ('Niral_Python_O3',[sys.executable,ROOT/'niral.py','build',src_bench,'-O','3','-o',pb],pb)]:
                t=time.perf_counter_ns();run(command,**({'env':env} if label.startswith('Niral_native') else {}))
                compile_times[label]=round((time.perf_counter_ns()-t)/1e6,3)
            cmds={'Niral_native_self_hosted':[sb],'Niral_Python_O3':[pb],'C_O3':[cbin,w,h]}
            for cmd in cmds.values():assert int(run(cmd,env=env))==checksum
            timings={k:[] for k in cmds};keys=list(cmds)
            for i in range(runs):
                order=keys[i%len(keys):]+keys[:i%len(keys)]
                if i%2:order.reverse()
                for k in order:
                    t=time.perf_counter_ns();r=run(cmds[k],env=env)
                    timings[k].append(round((time.perf_counter_ns()-t)/1e6,3));assert int(r)==checksum
            report['3d']={'width':w,'height':h,'samples_per_pixel':4,'variant':'original Newton square root',
                'pixels_compared':w*h,'all_pixels_match':True,'checksum':checksum,'rgb_sha256':hashlib.sha256(actual).hexdigest(),
                'runs':runs,'compile_ms_single_run':compile_times,'timings_ms':timings,
                'median_ms':{k:round(statistics.median(v),3) for k,v in timings.items()},
                'native_executable_bytes':sb.stat().st_size,'optimized_executable_bytes':pb.stat().st_size}
        print(json.dumps(report,indent=2))
if __name__=='__main__':main()
