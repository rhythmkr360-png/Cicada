#!/usr/bin/env python3
"""Matched native Cicada vs C++ binary64 room renderer, verified pixels first."""
import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import random
import statistics
import struct
import subprocess
import sys
import tempfile
import time

ROOT=pathlib.Path(__file__).resolve().parents[2]
CPP=pathlib.Path(__file__).with_name("room.cpp")
SPEC=importlib.util.spec_from_file_location("room",ROOT/"examples/gpu-reflective-room/render.py")
ROOM=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(ROOM)
W,H=320,200


def source(pixels):
    values=struct.unpack("<14f",struct.pack("<14f",*ROOM.SPHERES))
    s=ROOM.SHADER.read_text()+"\n@0()i{using scene:=D(14);\n"
    s+="".join(f"scene[{i}]={v!r};\n" for i,v in enumerate(values))
    s+=(f"total:=0;for y in {H}{{for x in {W}{{using c:=pixel(x,y,{W},{H},scene);"
       "r:=i(clip(c[0])*255.0+0.5);g:=i(clip(c[1])*255.0+0.5);"
       "b:=i(clip(c[2])*255.0+0.5);total+=r*65536+g*256+b;")
    if pixels:s+="!r,g,b;"
    s+="}}"
    if not pixels:s+="!total;"
    return s+"^0;}\n"


def build(directory):
    paths={}
    cpp=directory/"cpp"
    subprocess.run(["g++","-O3","-std=c++17","-fno-fast-math","-ffp-contract=off",str(CPP),"-o",str(cpp)],check=True)
    paths["cpp"]=cpp
    for mode in ("pixels","sum"):
        src=directory/(mode+".cicada");src.write_text(source(mode=="pixels"))
        binary=directory/mode
        subprocess.run([sys.executable,str(ROOT/"cicada.py"),"build",str(src),
                        "--ownership","checked","-O3","-o",str(binary)],check=True,cwd=ROOT)
        paths[mode]=binary
    return paths


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs",type=int,default=16)
    p.add_argument("--cpu",type=int,action="append")
    p.add_argument("--tokens",action="store_true")
    p.add_argument("--verify-only",action="store_true")
    args=p.parse_args()
    report={"width":W,"height":H,"pixel_count":W*H,"precision":"binary64",
            "cpp_version":subprocess.check_output(["g++","--version"],text=True).splitlines()[0]}
    with tempfile.TemporaryDirectory() as tmp:
        paths=build(pathlib.Path(tmp))
        cpp_pixels=subprocess.check_output([str(paths["cpp"]),"--pixels"])
        cicada_pixels=subprocess.check_output([str(paths["pixels"])])
        assert cpp_pixels==cicada_pixels,"different pixel stream"
        rgb=bytes(map(int,cpp_pixels.split()))
        assert len(rgb)==W*H*3
        expected=sum((rgb[i]<<16)+(rgb[i+1]<<8)+rgb[i+2] for i in range(0,len(rgb),3))
        report.update({"identical_rgb":True,"rgb_sha256":hashlib.sha256(rgb).hexdigest(),"checksum":expected})
        if not args.verify_only:
            rng=random.Random(412)
            report["timings"]=[]
            cpus=args.cpu or [min(os.sched_getaffinity(0))]
            for cpu in cpus:
                data={"cicada":[],"cpp":[]}
                cmds={"cicada":[str(paths["sum"])],"cpp":[str(paths["cpp"])]}
                def run(name):
                    start=time.perf_counter_ns()
                    out=subprocess.check_output(["taskset","-c",str(cpu),*cmds[name]])
                    elapsed=(time.perf_counter_ns()-start)/1e6
                    assert int(out)==expected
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
        report["source_tokens"]={name:{"cicada_checksum_program":len(tiktoken.get_encoding(name).encode(source(False))),
                    "cpp_complete_program":len(tiktoken.get_encoding(name).encode(CPP.read_text()))}
                    for name in ("o200k_base","cl100k_base")}
    print(json.dumps(report,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
