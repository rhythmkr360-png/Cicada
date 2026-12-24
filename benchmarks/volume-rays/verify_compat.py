#!/usr/bin/env python3
"""Rebuild historical native artifacts and the integer-only shader; optionally compare direct baseline bytes."""
import argparse,hashlib,json,platform,subprocess,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
def run(*a):return subprocess.run(list(map(str,a)),check=True,capture_output=True,text=True,timeout=180)
def sha(v):return hashlib.sha256(v).hexdigest()
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--baseline',type=Path,help='optional previous checkout with niral.py');ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
    hist=json.loads((ROOT/'benchmarks/gpu-x23/verification.json').read_text())
    old=json.loads((ROOT/'benchmarks/gpu-x23/software-receipt.json').read_text())
    result={'historical_manifest':'benchmarks/gpu-x23/verification.json','integer_shader_manifest':'benchmarks/gpu-x23/software-receipt.json','direct_previous_checkout_comparison':bool(a.baseline),'platform':platform.platform(),'cases':[]}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);mixed=d/'mixed.nr';mixed.write_text(hist['mixed_source']);out=d/'built';other=d/'previous'
        for group,cases in hist.items():
            if not group.endswith('_identity'):continue
            for case in cases:
                rel=case['source'];path=mixed if rel=='mixed_source' else ROOT/rel
                run(sys.executable,ROOT/'niral.py','build',path,*case['options'],'-o',out)
                actual=out.read_bytes();digest=sha(actual)
                if digest!=case['identical_sha256'] or len(actual)!=case['bytes']:raise ValueError(f'historical mismatch: {group}/{rel}')
                if a.baseline:
                    orig=mixed if rel=='mixed_source' else a.baseline/rel
                    run(sys.executable,a.baseline/'niral.py','build',orig,*case['options'],'-o',other)
                    if other.read_bytes()!=actual:raise ValueError(f'checkout mismatch: {group}/{rel}')
                result['cases'].append({'group':group,**case})
        rel='benchmarks/compact-input/image.nr'
        run(sys.executable,ROOT/'niral.py','gpu-kernel',ROOT/rel,2,'-o',out)
        actual=out.read_bytes()
        if sha(actual)!=old['spirv_sha256']:raise ValueError('historical integer shader differs (requires original glslang version)')
        if a.baseline:
            run(sys.executable,a.baseline/'niral.py','gpu-kernel',a.baseline/rel,2,'-o',other)
            if other.read_bytes()!=actual:raise ValueError('integer shader differs from previous checkout')
        result['unchanged_integer_spirv']={'source':rel,'bytes':len(actual),'sha256':sha(actual)}
        src=HERE/'volume.nr';packed=d/'volume.nb';spv=d/'new.spv';binaryspv=d/'packed.spv'
        run(sys.executable,ROOT/'niral.py','pack',src,'-o',packed)
        for p,s in ((src,spv),(packed,binaryspv)):
            run(sys.executable,ROOT/'niral.py','gpu-kernel',p,2,'-o',s);run('spirv-val','--target-env','vulkan1.1',s)
        if spv.read_bytes()!=binaryspv.read_bytes():raise ValueError('packed/source shader differs')
        result['volume_spirv_source_packed_identical']={'bytes':spv.stat().st_size,'sha256':sha(spv.read_bytes())}
    a.output.write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
