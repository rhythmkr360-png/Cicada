#!/usr/bin/env python3
"""Compile a Cicada compute-image function and embed its validated Vulkan code."""
import argparse
import os
from pathlib import Path
import shlex
import struct
import subprocess
import sys
import tempfile

GPU=Path(__file__).resolve().parent
ROOT=GPU.parent
MAX_SCENE=1_048_576
MAX_SPV=16*1024*1024


def inspect_spirv(raw):
    """Check the fixed compute host ABI as well as offline SPIR-V validation.
    This is not a sandbox. The public builder invokes Star Thought directly;
    no user-editable executable shader or metadata is consumed at runtime.
    """
    if len(raw)<20 or len(raw)>MAX_SPV or len(raw)%4:
        raise ValueError("invalid SPIR-V length")
    words=struct.unpack(f"<{len(raw)//4}I",raw)
    if words[0]!=0x07230203 or words[4]!=0:
        raise ValueError("invalid SPIR-V header")
    caps=set();entries=[];sizes=[];types={};variables={};decor={};members={}
    n=5
    while n<len(words):
        count=words[n]>>16;op=words[n]&0xffff;a=words[n+1:n+count]
        if count==0 or n+count>len(words):
            raise ValueError("invalid SPIR-V instruction length")
        if op==17 and len(a)==1: caps.add(a[0]) # OpCapability
        elif op==15 and len(a)>=3: # OpEntryPoint
            name=struct.pack(f"<{len(a)-2}I",*a[2:]).split(b"\0",1)[0]
            entries.append((a[0],a[1],name))
        elif op==16 and len(a)>=2 and a[1]==17: sizes.append(tuple(a)) # LocalSize
        elif op in (21,22,29,30,32) and a: types[a[0]]=(op,tuple(a[1:]))
        elif op==59 and len(a)>=3: variables[a[1]]=(a[0],a[2])
        elif op==71 and len(a)>=2: decor.setdefault(a[0],{})[a[1]]=tuple(a[2:])
        elif op==72 and len(a)>=3: members.setdefault((a[0],a[1]),{})[a[2]]=tuple(a[3:])
        n+=count
    if caps-{0,1,10,11} or 1 not in caps:
        raise ValueError(f"unsupported SPIR-V capabilities: {sorted(caps)}")
    if len(entries)!=1 or entries[0][0]!=5 or entries[0][2]!=b"main" or sizes!=[(entries[0][1],17,64,1,1)]:
        raise ValueError("expected one compute main with local size 64x1x1")
    buffers={};push=[]
    for ident,(ptr,storage) in variables.items():
        if storage in (1,6,7): continue # Input, Private, Function
        if storage not in (9,12): raise ValueError("unsupported compute shader resource storage class")
        op,pa=types.get(ptr,(0,()))
        if op!=32 or len(pa)!=2 or pa[0]!=storage:
            raise ValueError("invalid resource pointer type")
        struct_id=pa[1];op,fields=types.get(struct_id,(0,()))
        if op!=30 or 2 not in decor.get(struct_id,{}): # Block
            raise ValueError("resource must be a block struct")
        if storage==9:
            if len(fields)!=4 or any(types.get(t)!=(21,(32,0)) for t in fields):
                raise ValueError("push constants must be four uint32 fields")
            if any(members.get((struct_id,i),{}).get(35)!=(i*4,) for i in range(4)):
                raise ValueError("push constants must have offsets 0,4,8,12")
            push.append(ident);continue
        v=decor.get(ident,{})
        binding=v.get(33,())
        if v.get(34)!= (0,) or binding not in ((0,),(1,)) or binding[0] in buffers or len(fields)!=1:
            raise ValueError("expected unique storage buffers at set 0 bindings 0 and 1")
        if members.get((struct_id,0),{}).get(35)!=(0,):
            raise ValueError("storage block array offset must be zero")
        array=fields[0];op,arr=types.get(array,(0,()))
        if op!=29 or len(arr)!=1 or decor.get(array,{}).get(6)!=(4,): # runtime array, ArrayStride 4
            raise ValueError("storage buffers must contain a runtime array with stride 4")
        expected=(22,(32,)) if binding==(0,) else (21,(32,0))
        required=24 if binding==(0,) else 25 # NonWritable / NonReadable
        if types.get(arr[0])!=expected or (required not in v and required not in members.get((struct_id,0),{})):
            raise ValueError("binding 0 must be readonly float32, binding 1 writeonly uint32")
        buffers[binding[0]]=ident
    if len(push)!=1 or set(buffers)!={0,1}:
        raise ValueError("expected exactly two storage buffers and one push-constant block")
    return words, int(10 in caps), int(11 in caps)


def embed(raw,scene_count,out):
    """Internal build helper for reviewed shader bytes and their fixed scene count.
    Only build() derives and binds that count from an actual compiler invocation.
    """
    if not isinstance(scene_count,int) or not 0<=scene_count<=MAX_SCENE:
        raise ValueError("scene-count out of range")
    words,float64,int64=inspect_spirv(raw)
    out=Path(out).resolve()
    cc=shlex.split(os.environ.get("CC","cc"));ld=shlex.split(os.environ.get("NIRAL_VULKAN_LIB","-lvulkan"))
    with tempfile.TemporaryDirectory(dir=out.parent,prefix=".cicada-image-") as tmp:
        d=Path(tmp);p=d/"shader.spv";p.write_bytes(raw)
        subprocess.run(["spirv-val","--target-env","vulkan1.1",p],check=True)
        lines=["#include <stdint.h>",f"#define CICIMAGE_SCENE_COUNT {scene_count}u",
            f"#define CICIMAGE_SHADER_FLOAT64 {float64}",f"#define CICIMAGE_SHADER_INT64 {int64}",
            "static const uint32_t cicimage_spirv[]={"]
        lines.extend(",".join(f"0x{w:08x}u" for w in words[i:i+12])+"," for i in range(0,len(words),12))
        lines.append("};")
        (d/"shader.h").write_text("\n".join(lines)+"\n")
        binary=d/"renderer"
        subprocess.run([*cc,"-O2","-std=c11","-Wall","-Wextra","-Werror","-I",d,
            '-DCICIMAGE_SHADER_HEADER="shader.h"',GPU/"image_runner.c",GPU/"image_vulkan.c",*ld,"-o",binary],check=True)
        os.replace(binary,out)


def build(source,entry,precision,scene_count,out):
    source=Path(source).resolve();out=Path(out).resolve()
    if source==out:raise ValueError("runner output must not overwrite input source")
    if precision not in ("f32","f64"):raise ValueError("precision must be f32 or f64")
    if not isinstance(scene_count,int) or not 0<=scene_count<=MAX_SCENE:raise ValueError("scene-count out of range")
    with tempfile.TemporaryDirectory(prefix=".cicada-compile-image-") as tmp:
        shader=Path(tmp)/"image.spv"
        subprocess.run([sys.executable,ROOT/"cicada.py","gpu-image",source,str(entry),"--precision",precision,
                        "--scene-count",str(scene_count),"-o",shader],check=True)
        with shader.open("rb") as f:raw=f.read(MAX_SPV+1)
        embed(raw,scene_count,out)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path);p.add_argument("entry")
    p.add_argument("--precision",choices=("f32","f64"),required=True)
    p.add_argument("--scene-count",type=int,required=True)
    p.add_argument("-o","--output",type=Path,required=True)
    a=p.parse_args()
    try: build(a.source,a.entry,a.precision,a.scene_count,a.output)
    except (OSError,ValueError,subprocess.CalledProcessError) as e:p.exit(2,f"error: {e}\n")
