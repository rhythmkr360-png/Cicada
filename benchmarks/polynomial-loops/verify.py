#!/usr/bin/env python3
"""Ablate one backend rule against a preceding checkout; compare complete executable and shader bytes."""
import argparse, hashlib, json, platform, runpy, subprocess, sys, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];OFF='--no-polynomial-loops'
def run(*c):
    return subprocess.run(list(map(str,c)),capture_output=True,text=True,check=True,timeout=90)
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();old=a.baseline.resolve()
    prior=json.loads((ROOT/'benchmarks/induction-tables/verification.json').read_text())
    tests=list(prior['cpu'])+[{'group':'new_photo_resampler','source':'benchmarks/polynomial-loops/resample.nr','flags':['-O3']}]
    result={'baseline_commit':'a85f5e7e02cd40b3ab2fd4a41e96d59b979fd5f7','platform':platform.platform(),'cpu':[],'shaders':[]}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);out=d/'out'
        rendered=runpy.run_path(str(ROOT/'benchmarks/3d/bench_scene.py'))
        special={'mixed_source':d/'mixed.nr','ray_scene_runtime_source':d/'ray.nr'}
        special['mixed_source'].write_text(json.loads((ROOT/'benchmarks/gpu-x23/verification.json').read_text())['mixed_source'])
        special['ray_scene_runtime_source'].write_text(rendered['source'](True)+rendered['RUNTIME_MAIN'])
        for row in tests:
            rel=row['source'];src=special.get(rel,ROOT/rel)
            imgs=[]
            for checkout,extra in [(old,[]),(ROOT,[OFF]),(ROOT,[])]:
                run(sys.executable,checkout/'niral.py','build',src,*row['flags'],*extra,'-o',out);imgs.append(out.read_bytes())
            expected=rel in ('benchmarks/volume-rays/volume.nr','benchmarks/polynomial-loops/resample.nr') and row['flags']==['-O3']
            if imgs[0]!=imgs[1] or (imgs[0]!=imgs[2])!=expected:raise ValueError(('wrong whole-binary identity',row['group'],rel))
            if 'new_sha256' in row and sha(imgs[0])!=row['new_sha256']:raise ValueError(('baseline is not recorded revision',rel))
            result['cpu'].append({'group':row['group'],'source':rel,'flags':row['flags'],'ablation_identical':True,
                                   'default_changed':expected,'old_sha256':sha(imgs[0]),'new_sha256':sha(imgs[2])})
        for shader in prior['shaders']:
            b=[]
            for co in (old,ROOT):
                run(sys.executable,co/'niral.py','gpu-kernel',co/shader['source'],shader['kernel'],'-o',out)
                run('spirv-val','--target-env','vulkan1.1',out);b.append(out.read_bytes())
            if b[0]!=b[1] or sha(b[0])!=shader['sha256']:raise ValueError(('changed shader',shader['source']))
            result['shaders'].append({'source':shader['source'],'kernel':shader['kernel'],'bytes':len(b[1]),'sha256':sha(b[1]),'identical':True,'spirv_val':'vulkan1.1'})
    stage=json.loads(run(sys.executable,ROOT/'bootstrap/verify_stage1.py').stdout)
    if not (stage['all_generated_compilers_identical'] and stage['matches_shipped_executable']
            and stage['compiler_sha256']=='512879b68a05442a8206236431bf10b39344caa7ce2c7e6c1a6eb6744dd5f379'):
        raise ValueError('stage1 bootstrap changed')
    result['stage1']=stage
    print(len(result['cpu']),'CPU ablations identical;',sum(not r['default_changed'] for r in result['cpu']),'default executables unchanged;',len(result['shaders']),'unchanged validated shaders')
    a.output.write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
