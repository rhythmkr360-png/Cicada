#!/usr/bin/env python3
"""Pixel-matched native local vector values vs scalar Cicada and C++."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile
import time
import verify as reference

ROOT=reference.ROOT
VECTOR=Path(__file__).with_name("room-vector.cicada")
W,H=reference.W,reference.H

def vector_source(pixels):
    scalar=reference.source(pixels)
    prefix=reference.ROOM.SHADER.read_text()
    assert scalar.startswith(prefix)
    return VECTOR.read_text()+scalar[len(prefix):]

def scalar_hoisted_source(pixels):
    """Control for immutable scene-value hoisting in the vector rewrite."""
    text=reference.source(pixels)
    # Only the pixel function proper, not the scene initialization driver.
    prefix=reference.ROOM.SHADER.read_text()
    aliases={0:"c0x",1:"c0y",2:"c0z",3:"radius0",7:"c1x",8:"c1y",9:"c1z",10:"radius1"}
    for i,name in aliases.items():prefix=prefix.replace(f"scene[{i}]",name)
    declarations="".join(f"{name}:=scene[{i}];" for i,name in aliases.items())
    prefix=prefix.replace(" for bounce in 4{"," "+declarations+"\n for bounce in 4{",1)
    return prefix+text[len(reference.ROOM.SHADER.read_text()):]

def compile_cicada(root,source,out,opt="3",backend=None):
    cmd=[sys.executable,str(root/"cicada.py"),"build",str(source),"--ownership","checked","-O"+opt,"-o",str(out)]
    if backend:cmd.extend(["--backend",backend])
    subprocess.run(cmd,check=True,cwd=root)

def build(tmp,baseline=None):
    paths=reference.build(tmp)
    for key,pixels,author in (("vector_pixels",True,vector_source),("vector_sum",False,vector_source),
                              ("hoisted_pixels",True,scalar_hoisted_source),("hoisted_sum",False,scalar_hoisted_source)):
        src=tmp/(key+".cicada");src.write_text(author(pixels));binary=tmp/key
        compile_cicada(ROOT,src,binary);paths[key]=binary
    if baseline:
        # Same scalar source on the actual parent compiler, not a different algorithm.
        before=tmp/"scalar_parent"
        compile_cicada(baseline,tmp/"sum.cicada",before)
        paths["scalar_parent"]=before
    return paths

def verify(paths):
    cpp=subprocess.check_output([str(paths["cpp"]),"--pixels"])
    scalar=subprocess.check_output([str(paths["pixels"])])
    vector=subprocess.check_output([str(paths["vector_pixels"])])
    hoisted=subprocess.check_output([str(paths["hoisted_pixels"])])
    assert cpp==scalar==vector==hoisted,"vector/scalar/hoisted/C++ pixel stream differs"
    rgb=bytes(map(int,cpp.split()));assert len(rgb)==W*H*3
    expected=sum((rgb[i]<<16)+(rgb[i+1]<<8)+rgb[i+2] for i in range(0,len(rgb),3))
    return {"identical_rgb":True,"rgb_sha256":hashlib.sha256(rgb).hexdigest(),"checksum":expected}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs",type=int,default=16)
    p.add_argument("--cpu",type=int,action="append")
    p.add_argument("--tokens",action="store_true")
    p.add_argument("--verify-only",action="store_true")
    p.add_argument("--baseline",type=Path)
    args=p.parse_args()
    report={"width":W,"height":H,"pixel_count":W*H,"precision":"binary64",
            "cpp_version":subprocess.check_output(["g++","--version"],text=True).splitlines()[0]}
    with tempfile.TemporaryDirectory() as tmp:
        paths=build(Path(tmp),args.baseline)
        report.update(verify(paths));expected=report["checksum"]
        report["vector_source_sha256"]=hashlib.sha256(VECTOR.read_bytes()).hexdigest()
        report["vector_executable_sha256"]=hashlib.sha256(paths["vector_sum"].read_bytes()).hexdigest()
        report["compiler_files_sha256"]={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                                          for name in ("niral.py","named_vectors.py","optimizer.py","typed_x64.py")}
        if args.baseline:
            report["scalar_parent_executable_identical"]=paths["sum"].read_bytes()==paths["scalar_parent"].read_bytes()
        if not args.verify_only:
            rng=random.Random(412);report["timings"]=[]
            cpus=args.cpu or [min(os.sched_getaffinity(0))]
            for cpu in cpus:
                cmds={"scalar":paths["sum"],"vector":paths["vector_sum"],"scalar_hoisted":paths["hoisted_sum"],"cpp":paths["cpp"]}
                if args.baseline:cmds["scalar_parent"]=paths["scalar_parent"]
                data={k:[] for k in cmds}
                def run(name):
                    start=time.perf_counter_ns()
                    out=subprocess.check_output(["taskset","-c",str(cpu),str(cmds[name])])
                    elapsed=(time.perf_counter_ns()-start)/1e6
                    assert int(out)==expected,(name,out,expected)
                    return elapsed
                for _ in range(3):
                    for name in cmds:run(name)
                for _ in range(args.runs):
                    order=list(cmds);rng.shuffle(order)
                    for name in order:data[name].append(run(name))
                report["timings"].append({"cpu":cpu,"rounds":args.runs,
                    "median_ms":{name:statistics.median(v) for name,v in data.items()},
                    "samples_ms":data})
    if args.tokens:
        import tiktoken
        report["source_tokens"]={name:{"scalar_checksum_program":len(tiktoken.get_encoding(name).encode(reference.source(False))),
                    "vector_checksum_program":len(tiktoken.get_encoding(name).encode(vector_source(False))),
                    "scalar_hoisted_checksum_program":len(tiktoken.get_encoding(name).encode(scalar_hoisted_source(False))),
                    "cpp_complete_program":len(tiktoken.get_encoding(name).encode(reference.CPP.read_text()))}
                    for name in ("o200k_base","cl100k_base")}
    print(json.dumps(report,indent=2,sort_keys=True))

if __name__=="__main__":main()
