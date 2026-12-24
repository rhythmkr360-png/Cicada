#!/usr/bin/env python3
"""Embed trusted, offline-validated graphics shaders in a native Vulkan runner."""
import argparse
import os
from pathlib import Path
import shlex
import struct
import subprocess
import tempfile

GPU=Path(__file__).resolve().parent
MAX_SHADER_BYTES=16*1024*1024


def shader(path, stage):
    """Read one exact SPIR-V byte snapshot. Return words and feature needs.

    Vulkan validation checks individual modules; this additionally restricts
    each module to the host's fixed interface, no descriptors/push constants,
    no unsupported optional capabilities, one main entry of the expected stage.
    This is NOT a sandbox; only trusted, reviewed shader code should be built.
    """
    with Path(path).open("rb") as f:
        raw=f.read(MAX_SHADER_BYTES+1)
    if len(raw)<20 or len(raw)>MAX_SHADER_BYTES or len(raw)%4:
        raise ValueError("invalid SPIR-V byte length")
    words=struct.unpack(f"<{len(raw)//4}I",raw)
    if words[0]!=0x07230203 or words[4]!=0:
        raise ValueError("invalid SPIR-V header")
    caps=set()
    entries=[]
    loc={}
    ptrs={}
    vectors={}
    floats={}
    vars={}
    member_builtins=set()
    builtin_vars=set()
    flags={}
    n=5
    while n<len(words):
        size=words[n]>>16
        op=words[n]&0xffff
        if size==0 or n+size>len(words):
            raise ValueError("invalid SPIR-V instruction length")
        a=words[n+1:n+size]
        if op==17 and len(a)==1: # OpCapability
            caps.add(a[0])
        elif op==15: # OpEntryPoint
            if len(a)<3:
                raise ValueError("invalid SPIR-V entry point")
            name=struct.pack(f"<{len(a)-2}I",*a[2:]).split(b"\0",1)[0]
            entries.append((a[0],name))
        elif op==22 and len(a)==2: # OpTypeFloat
            floats[a[0]]=a[1]
        elif op==23 and len(a)==3: # OpTypeVector
            vectors[a[0]]=(a[1],a[2])
        elif op==32 and len(a)==3: # OpTypePointer
            ptrs[a[0]]=(a[1],a[2])
        elif op==59 and len(a)>=3: # OpVariable
            if a[2] not in (1,3,6,7): # Input, Output, Private, Function
                raise ValueError("shader resources/descriptors/push constants are unsupported")
            vars[a[1]]=(a[0],a[2])
        elif op==71 and len(a)>=2: # OpDecorate
            ident,dec=a[:2]
            flags.setdefault(ident,set()).add(dec)
            if dec==30 and len(a)==3: loc[ident]=a[2] # Location
            elif dec==11 and len(a)==3: builtin_vars.add(ident) # BuiltIn
        elif op==72 and len(a)>=4 and a[2]==11: # OpMemberDecorate BuiltIn
            member_builtins.add(a[0])
        n+=size
    if caps-{0,1,10,11} or 1 not in caps:
        raise ValueError(f"unsupported SPIR-V capabilities: {sorted(caps)}")
    expected_model={"vertex":0,"fragment":4}[stage]
    if entries!=[(expected_model,b"main")]:
        raise ValueError(f"expected a single {stage} entry named main")
    actual={}
    for ident,(ptr,storage) in vars.items():
        if storage not in (1,3): continue
        pstorage,pointee=ptrs.get(ptr,(None,None))
        if pstorage!=storage:
            raise ValueError("invalid shader interface pointer")
        if ident not in loc:
            if ident in builtin_vars or pointee in member_builtins:
                continue
            raise ValueError("interface variable lacks Location/BuiltIn")
        if flags[ident]&{13,14,16,17,31,32}: # interpolation/packing decorations
            raise ValueError("shader uses unsupported interpolation/component decoration")
        key=(storage,loc[ident])
        scalar,lanes=vectors.get(pointee,(None,None))
        if key in actual or floats.get(scalar)!=32:
            raise ValueError("shader locations must be unique binary32 vectors")
        actual[key]=lanes
    expected={(1,0):3,(1,1):3,(3,0):3} if stage=="vertex" else {(1,0):3,(3,0):4}
    if actual!=expected:
        raise ValueError(f"{stage} interface must match {expected}, got {actual}")
    return raw,words,10 in caps,11 in caps


def build(vertex,fragment,out):
    out=Path(out).resolve()
    vertex=Path(vertex).resolve()
    fragment=Path(fragment).resolve()
    if out in (vertex,fragment):
        raise ValueError("runner output must not overwrite input SPIR-V")
    cc=shlex.split(os.environ.get("CC","cc"))
    ld=shlex.split(os.environ.get("NIRAL_VULKAN_LIB","-lvulkan"))
    stages=[("vertex",shader(vertex,"vertex")),("fragment",shader(fragment,"fragment"))]
    with tempfile.TemporaryDirectory(dir=out.parent,prefix=".cicada-mesh-") as tmp:
        tmp=Path(tmp)
        lines=["#include <stdint.h>"]
        float64=int(any(data[2] for _,data in stages))
        int64=int(any(data[3] for _,data in stages))
        lines += [f"#define CICVK_SHADER_FLOAT64 {float64}",f"#define CICVK_SHADER_INT64 {int64}"]
        for name,(raw,words,_,_) in stages:
            snapshot=tmp/f"{name}.spv";snapshot.write_bytes(raw)
            subprocess.run(["spirv-val","--target-env","vulkan1.1",snapshot],check=True)
            lines.append(f"static const uint32_t cicvk_{name}_spv[]={{")
            lines.extend(",".join(f"0x{w:08x}u" for w in words[i:i+12])+"," for i in range(0,len(words),12))
            lines.append("};")
        (tmp/"shader.h").write_text("\n".join(lines)+"\n")
        binary=tmp/"renderer"
        subprocess.run([*cc,"-O2","-std=c11","-Wall","-Wextra","-Werror","-I",tmp,
            '-DCICVK_SHADER_HEADER="shader.h"',GPU/"mesh_runner.c",GPU/"mesh_vulkan.c",*ld,"-o",binary],check=True)
        os.replace(binary,out)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("vertex",type=Path);p.add_argument("fragment",type=Path)
    p.add_argument("-o","--output",type=Path,required=True)
    a=p.parse_args()
    try: build(a.vertex,a.fragment,a.output)
    except (OSError,ValueError,subprocess.CalledProcessError) as e:p.exit(2,f"error: {e}\n")
