#!/usr/bin/env python3
"""Check complete historical/ablation binaries, both shaders and the native bootstrap."""
import argparse, hashlib, json, platform, runpy, subprocess, sys, tempfile
from pathlib import Path

H = Path(__file__).resolve().parent
R = H.parents[1]
PARENT = 'aa8a59b851775496740ba8eb37887356d4ac7961'

def run(*args):
    return subprocess.run(list(map(str,args)), check=True, capture_output=True, timeout=90)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    a=p.parse_args(); parent=a.baseline.resolve()
    prev=json.loads((R/'benchmarks/parallel-inference/verification.json').read_text())
    receipt={'parent':PARENT,'platform':platform.platform(),'historical':[],'new_programs':[],'shaders':[]}
    with tempfile.TemporaryDirectory() as td:
        d=Path(td); out=d/'image'
        b3=runpy.run_path(str(R/'benchmarks/3d/bench_scene.py'))
        special={'mixed_source':d/'mixed.nr','ray_scene_runtime_source':d/'ray.nr'}
        special['ray_scene_runtime_source'].write_text(b3['source'](True)+b3['RUNTIME_MAIN'])
        special['mixed_source'].write_text(json.loads((R/'benchmarks/gpu-x23/verification.json').read_text())['mixed_source'])
        def image(tree,src,flags):
            run(sys.executable,tree/'niral.py','build',src,*flags,'-o',out)
            return out.read_bytes()
        def case(src,flags,expected):
            old=image(parent,src,flags); new=image(R,src,flags)
            off=image(R,src,[*flags,'--no-array-streams'])
            if old!=off or digest(old)!=expected:
                raise ValueError(('unexpected parent or ablation',src,flags))
            return {'parent_sha256':digest(old),'candidate_sha256':digest(new),'unchanged':old==new,'ablation_identical':True}
        for row in prev['cpu']:
            path=row['source']; src=special.get(path,R/path); flags=row['flags']
            c={'source':path,'flags':flags,**case(src,flags,row['sha256'])}
            if 'opt_in_sha256' in row:
                c['batch_workers_8']=case(src,[*flags,'--batch-workers','8'],row['opt_in_sha256'])
            if not c['unchanged'] or not c.get('batch_workers_8',{'unchanged':True})['unchanged']:
                raise ValueError(('historical image changed',path,flags))
            receipt['historical'].append(c)
        for filename,reports in [('train.nr',['cpu5.json','cpu8.json']),('diffusion.nr',['diffusion.json'])]:
            hashes=[json.loads((H/f).read_text())['binaries'] for f in reports]
            c=case(H/filename,['-O3'],hashes[0]['old'])
            if c['unchanged'] or not all(c['parent_sha256']==h['old'] and c['candidate_sha256']==h['new'] for h in hashes):
                raise ValueError(('timed executables were not reproduced',filename))
            receipt['new_programs'].append({'source':filename,**c})
        for shader in prev['shaders']:
            for tree in (parent,R):
                run(sys.executable,tree/'niral.py','gpu-kernel',tree/shader['source'],shader['kernel'],'-o',out)
                run('spirv-val','--target-env','vulkan1.1',out)
                if digest(out.read_bytes())!=shader['sha256']:
                    raise ValueError(('shader changed',shader))
            receipt['shaders'].append(shader)
    stage=json.loads(run(sys.executable,R/'bootstrap/verify_stage1.py').stdout)
    if not (stage['all_generated_compilers_identical'] and stage['matches_shipped_executable'] and stage['compiler_sha256']==prev['stage1']['compiler_sha256']):
        raise ValueError(('bootstrap changed',stage))
    receipt['stage1']=stage
    a.output.write_text(json.dumps(receipt,indent=2)+'\n')
    print('Unchanged historical binaries:',sum(c['unchanged'] for c in receipt['historical']),'/',len(receipt['historical']))
    print('Changed historical defaults:',[c['source'] for c in receipt['historical'] if not c['unchanged']])
    print('Changed optional 8-worker images:',[c['source'] for c in receipt['historical'] if not c.get('batch_workers_8',{'unchanged':True})['unchanged']])
    print('Both timed programs reproduced; both shaders and the native stage1 bootstrap match.')
if __name__=='__main__':
    main()
