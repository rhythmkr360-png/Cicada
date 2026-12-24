#!/usr/bin/env python3
"""Isolate a packed record optimizer change against a previous checkout; CPU file and shader identities."""
import argparse, hashlib, json, platform, runpy, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

def run(*args):
    return subprocess.run(list(map(str,args)),capture_output=True,text=True,check=True,timeout=90)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--study',choices=('bytes','doubles'),default='bytes',
                        help='Defaults to the original byte study and preserves its historical controls.')
    args=parser.parse_args();old=args.baseline.resolve()
    hist=json.loads((ROOT/'benchmarks/gpu-x23/verification.json').read_text())
    numeric=args.study=='doubles'
    off='--no-packed-doubles' if numeric else '--no-packed-bytes'
    result={'platform':platform.platform(), 'comparison':'Matching whole CPU executable bytes against the actual prior native compiler, both with ablation and with default options. New SIMD intentionally changes eligible executables; unchanged controls do not establish faster runtime. SPIR-V bytes/validation checked separately, not GPU timing.',
            'baseline_commit':('7b657549f767c6729c1ed146962c498114581ea0' if numeric else '4a928846f156338dcf3fe2df3af2cc1dc5a63c63'),'cpu_cases':[],'shaders':[]}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);out=d/'out'
        special={'mixed_source':d/'mixed.nr','ray_scene_runtime_source':d/'ray.nr'}
        special['mixed_source'].write_text(hist['mixed_source'])
        sc=runpy.run_path(str(ROOT/'benchmarks/3d/bench_scene.py'))
        special['ray_scene_runtime_source'].write_text(sc['source'](True)+sc['RUNTIME_MAIN'])
        cases=[(k,c['source'],c['options']) for k,v in hist.items() if k.endswith('_identity') for c in v]
        result['legacy_matrix_cases']=len(cases)
        extra=['benchmarks/volume-rays/volume.nr','benchmarks/bound-inlining/gradient.nr','benchmarks/typed-slots/row_tone.nr','benchmarks/loop-values/find-bytes.nr','benchmarks/real-world/earthquakes.nr','ray_scene_runtime_source']
        cases.extend(('real_controls',path,['-O3']) for path in extra)
        numeric_sources=['benchmarks/packed-doubles/uv.nr','benchmarks/packed-doubles/tone.nr']
        if numeric:
            cases.append(('previous_simd','benchmarks/packed-bytes/byte-class.nr',['-O3']))
            for rel in numeric_sources:
                # New fixtures are absent from the baseline. Both compilers use identical source.
                special[rel]=ROOT/rel
                cases.append(('numeric_maps',rel,['-O3']))
        for group,rel,flags in cases:
            contents=[]
            for co,opts in ((old,flags),(ROOT,[*flags,off]),(ROOT,flags)):
                run(sys.executable,co/'niral.py','build',special.get(rel,co/rel),*opts,'-o',out)
                contents.append(out.read_bytes())
            prev,disabled,default=contents;changed=default!=prev
            eligible=(rel in numeric_sources) if numeric else (rel=='benchmarks/real-world/grayscale.nr' and '3' in flags)
            if prev!=disabled or changed!=eligible:raise ValueError(('unexpected executable difference',group,rel,flags))
            result['cpu_cases'].append(dict(group=group,source=rel,options=flags,
                old_sha256=sha(prev),disabled_matches_old=True,new_sha256=sha(default),
                default_changed=changed,old_bytes=len(prev),new_bytes=len(default)))
        for rel,digest in [('benchmarks/compact-input/image.nr','fe1e44a5c1d2a85fe7ca3685c82f15aaa8034601b6d8adf77e6642b195a42299'),
                           ('benchmarks/volume-rays/volume.nr','d642e2025c9bfecd0743e8d0fdcee9fd9fb4719f3bbf9fe91805c6d64937fab3')]:
            result_bytes=[]
            for co in (old,ROOT):
                run(sys.executable,co/'niral.py','gpu-kernel',co/rel,2,'-o',out)
                result_bytes.append(out.read_bytes())
            if result_bytes[0]!=result_bytes[1] or sha(result_bytes[1])!=digest:raise ValueError(('shader mismatch',rel))
            run('spirv-val','--target-env','vulkan1.1',out)
            result['shaders'].append(dict(source=rel,kernel=2,bytes=len(result_bytes[1]),sha256=digest,
                                         identical_to_previous=True,spirv_val='vulkan1.1'))
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print('CPU:',len(cases),'cases;',sum(not c['default_changed'] for c in result['cpu_cases']),'defaults unchanged; every ablation identical. Shader identities:',len(result['shaders']))

if __name__=='__main__':main()
