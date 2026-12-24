#!/usr/bin/env python3
"""Verify private ABI safety repair on exact room + real training workloads.

The separate elision-experiment.json records a rejected optimization.
This script does not run a performance benchmark of that discarded pass.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
PARENT="8b16243c5c6e2ac72011404d9799a014af83b22e"
sys.path.insert(0,str(ROOT/"benchmarks/training-step"))
from oracle import results

def run(*args):
    return subprocess.run(list(map(str,args)),capture_output=True,check=True,timeout=90)
def sha(b):return hashlib.sha256(b).hexdigest()
def compile_(repo,src,out,*flags):
    run(sys.executable,repo/"cicada.py","build",src,"-O3",*flags,"-o",out)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline",type=Path,required=True)
    p.add_argument("--candidate-option",action="append",default=[],help="optional extra compiler ablation flag to isolate this repair")
    p.add_argument("--batch",type=int,default=128)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args();old=a.baseline.resolve()
    assert 1<=a.batch<=4096
    out={"baseline":PARENT,"status":"safety_only",
         "candidate_options":a.candidate_option,
         "compiler_sha256":{name:sha((ROOT/name).read_bytes()) for name in
                            ("niral.py","native_x64.py","typed_x64.py","private_fp_preservation.py")},
         "room":{},"training":{"batch":a.batch}}
    tr=ROOT/"benchmarks/training-step"
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);r=d/"room";r.mkdir();t=d/"train";t.mkdir()
        src=ROOT/"benchmarks/extra-fp-registers/room-explicit.cicada"
        text=src.read_text();old_tail="total+=r*65536+g*256+b;}}!total;^0;}"
        new_tail="total+=r*65536+g*256+b;!r,g,b;}}^0;}"
        assert text.count(old_tail)==1
        pix=r/"pixels.cicada";pix.write_text(text.replace(old_tail,new_tail))
        for k,co,flags in (("parent",old,[]),("safety",ROOT,a.candidate_option)):
            compile_(co,src,r/k,"--ownership","checked",*flags)
            compile_(co,pix,r/(k+"-pixels"),"--ownership","checked",*flags)
            compile_(co,tr/"train.nr",t/k,*flags)
        run("g++","-O3","-std=c++17","-fno-fast-math","-ffp-contract=off",ROOT/"benchmarks/reflective-room/room.cpp","-o",r/"cpp")
        run("g++","-O3","-std=c++17","-march=x86-64","-ffp-contract=off",tr/"reference.cpp","-o",t/"cpp")
        images=[run(r/"parent-pixels").stdout,run(r/"safety-pixels").stdout,run(r/"cpp","--pixels").stdout]
        assert images[0]==images[1]==images[2]
        rgb=bytes(map(int,images[0].split()));assert len(rgb)==64000*3
        checksum=sum((rgb[i]<<16)+(rgb[i+1]<<8)+rgb[i+2] for i in range(0,len(rgb),3))
        keys=("parent","safety","cpp")
        out["room"].update(source_sha256=sha(src.read_bytes()),rgb_sha256=sha(rgb),checksum=checksum,pixels=64000,
            binaries_sha256={k:sha((r/k).read_bytes()) for k in keys},
            safety_equals_parent=(r/"safety").read_bytes()==(r/"parent").read_bytes())
        ins,want,loss=results(a.batch)
        ip=[t/n for n in ("features","targets","parameters")];op=[t/n for n in ("updated","gradient","loss","prediction")]
        for f,b in zip(ip,ins):f.write_bytes(b)
        out["training"].update(input_sha256=list(map(sha,ins)),output_sha256=list(map(sha,want)),loss_history=loss,
            binaries_sha256={k:sha((t/k).read_bytes()) for k in keys},
            safety_equals_parent=(t/"safety").read_bytes()==(t/"parent").read_bytes())
        for k in keys:
            assert int(run(r/k).stdout)==checksum
            for f in op:f.unlink(missing_ok=True)
            run(t/k,*ip,*op)
            for f,b in zip(op,want):assert f.read_bytes()==b,(k,f.name)
    a.output.write_text(json.dumps(out,indent=2,sort_keys=True)+"\n")
    print("room and training matched; executable identity",out["room"]["safety_equals_parent"],out["training"]["safety_equals_parent"])

if __name__=="__main__":main()
