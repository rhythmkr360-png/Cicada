#!/usr/bin/env python3
"""Verify unchanged legacy codegen and checked aggregate programs at a pinned baseline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PARENT = '9807a3e140e54d8934254e048daa58ec228223ee'
PARENT_FRONTEND = 'ab1da01e73820d66cb46ae759ac5fae20230c269589a41de7397421140486860'


def run(*args):
    result = subprocess.run(list(map(str,args)), capture_output=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f'{args}: {result.stderr.decode(errors="replace")}')
    return result.stdout


def sha(data):
    return hashlib.sha256(data).hexdigest()


def command(tree, cmd, src, *flags):
    return run(sys.executable, tree/'niral.py', cmd, src, *flags)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    a=p.parse_args()
    verify(a.baseline,a.output,PARENT,PARENT_FRONTEND)


def verify(baseline,output,parent,frontend):
    old=baseline.resolve()
    if sha((old/'niral.py').read_bytes())!=frontend:
        raise ValueError('use the reference checkout at '+parent)
    manifest=old/'benchmarks/typed-aggregates/verification.json'
    prior=json.loads(manifest.read_bytes())
    r={'parent':parent,'platform':platform.platform(),'historical_manifest_sha256':sha(manifest.read_bytes())}

    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        ray=d/'ray.nr';mixed=d/'mixed.nr'
        scene=runpy.run_path(str(old/'benchmarks/3d/bench_scene.py'))
        ray.write_text(scene['source'](True)+scene['RUNTIME_MAIN'])
        mixed.write_text(json.loads((old/'benchmarks/gpu-x23/verification.json').read_bytes())['mixed_source'])
        special={'ray_scene_runtime_source':ray,'mixed_source':mixed}

        def control(row):
            key,c=row
            work=d/f'control-{key}';work.mkdir()
            src=special.get(c['source'],old/c['source'])
            def same(cmd, flags, expected):
                artifact=work/'out'
                command(old,cmd,src,*flags,'-o',artifact);x=artifact.read_bytes()
                command(ROOT,cmd,src,*flags,'-o',artifact);y=artifact.read_bytes()
                if x!=y or sha(y)!=expected:
                    raise ValueError((c['source'],cmd,flags))
            same('pack',(),c['packed_sha256'])
            same('build',c['flags'],c['native_sha256'])
            if 'batch_workers_8_sha256' in c:
                same('build',c['flags']+['--batch-workers','8'],c['batch_workers_8_sha256'])
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(control,enumerate(prior['controls'])))
        r['old_native_and_packed_identical']=len(prior['controls'])
        r['additional_eight_worker_images_identical']=sum('batch_workers_8_sha256' in c for c in prior['controls'])
        r['validated_shaders']=[]
        for shader in prior['shaders']:
            out=d/'shader'
            for tree in (old,ROOT):
                command(tree,'gpu-kernel',old/shader['source'],shader['kernel'],'-o',out)
                run('spirv-val','--target-env','vulkan1.1',out)
                if sha(out.read_bytes())!=shader['sha256']:
                    raise ValueError(('shader',shader['source']))
            r['validated_shaders'].append({'source':shader['source'],'bytes':out.stat().st_size,'sha256':shader['sha256']})

        r['checked_programs']={}
        for name,truth in (('typed-particles',prior['particle_adoption']['output']),
                           ('owned-meter',['0','7','10','13','318'])):
            src=ROOT/'examples'/(name+'.nr');nb=d/'program.nb';elf=d/'program'
            expected=('\n'.join(truth)+'\n').encode()
            command(old,'pack',src,'-o',nb);outside=nb.read_bytes()
            command(ROOT,'pack',src,'--ownership','checked','-o',nb)
            if nb.read_bytes()!=outside: raise ValueError(('wire',name))
            byopt={}
            for opt in ('0','2','3','s'):
                images=[]
                for tree,path,flags in ((old,src,()),(ROOT,src,('--ownership','checked')),
                                        (ROOT,nb,('--ownership','checked'))):
                    command(tree,'build',path,'-O'+opt,*flags,'-o',elf)
                    images.append(elf.read_bytes())
                    if run(elf)!=expected: raise ValueError(('result',name,opt))
                if not images[0]==images[1]==images[2]: raise ValueError(('images',name,opt))
                byopt['-O'+opt]={'bytes':len(images[0]),'sha256':sha(images[0])}
            csrc=d/'program.c'
            command(old,'emit-c',src,'-o',csrc);old_c=csrc.read_bytes()
            command(ROOT,'emit-c',nb,'--ownership','checked','-o',csrc)
            if old_c!=csrc.read_bytes(): raise ValueError(('C source',name))
            if command(ROOT,'run',src,'--backend','c','--ownership','checked')!=expected:
                raise ValueError(('C result',name))
            r['checked_programs'][name]={'native_per_opt':byopt,'packed_bytes':len(outside),
                                         'packed_sha256':sha(outside),'output':truth,'generated_c_sha256':sha(old_c)}
        stage=json.loads(run(sys.executable,ROOT/'bootstrap/verify_stage1.py'))
        if not (stage['matches_shipped_executable'] and stage['all_generated_compilers_identical'] and
                stage['compiler_sha256']==prior['stage1']['compiler_sha256']):
            raise ValueError('bootstrap changed')
        r['native_stage1']={'bytes':stage['native_compiler_bytes'],'sha256':stage['compiler_sha256'],
                            'source_and_packed_match_shipped':True}
    output.write_text(json.dumps(r,indent=2)+'\n')
    print(f"{r['old_native_and_packed_identical']} historical images + packed ASTs, "
          f"{r['additional_eight_worker_images_identical']} eight-worker images, "
          f"{len(r['validated_shaders'])} shaders and the native bootstrap match.")
    print('Checked source/packed, all four native build levels and C match:', ', '.join(r['checked_programs']))


if __name__=='__main__':
    main()
