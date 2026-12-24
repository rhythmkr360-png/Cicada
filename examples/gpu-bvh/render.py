#!/usr/bin/env python3
"""Render a native Cicada-built BVH through the portable Vulkan image kernel."""
import argparse
import math
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT=pathlib.Path(__file__).resolve().parents[2]
PROJECT=ROOT/"packages"/"gpu-bvh.nproj"
SHADER=pathlib.Path(__file__).with_name("scene.cicada")


def native_scene():
    lines=subprocess.check_output([sys.executable,str(ROOT/"cicada.py"),"run",str(PROJECT),
                                   "--ownership","checked","-O3"],cwd=ROOT,text=True).splitlines()
    size=int(lines[0]);values=tuple(map(float,lines[1:]))
    if len(values)!=size or size<2 or not all(math.isfinite(x) for x in values):
        raise ValueError("invalid native BVH stream")
    nodes,triangles=map(int,values[:2])
    if values[:2]!=(nodes,triangles) or not (1<=nodes<=64 and 1<=triangles<=128):
        raise ValueError("scene exceeds this GPU example's traversal budget")
    if size!=2+9*nodes+13*triangles:
        raise ValueError("BVH layout mismatch")
    return values


def write_scene(path,values,mode=0):
    if mode not in (0,1,2,3):
        raise ValueError("invalid demo mode")
    raw=struct.pack(f"<{len(values)+1}f",*values,float(mode))
    with pathlib.Path(path).open("xb") as f:
        f.write(raw)


def build_runner(directory,scene_count,precision="f32"):
    runner=pathlib.Path(directory)/"bvh-renderer"
    subprocess.run([sys.executable,str(ROOT/"gpu"/"build_image_runner.py"),
                    str(SHADER),"pixel","--precision",precision,
                    "--scene-count",str(scene_count),"-o",str(runner)],
                   check=True,cwd=ROOT)
    return runner


def dispatch(runner,scene,rgba,width,height,software=False,device=None,repeat=1):
    args=[str(runner)]
    if software:
        args+=["--allow-software"]
    if device is not None:
        args+=["--device",str(device)]
    args+=["--repeat",str(repeat),str(scene),str(rgba),str(width),str(height)]
    return subprocess.run(args,cwd=ROOT,capture_output=True,text=True,check=True)


def render(output,width=480,height=320,precision="f32",software=False,
           device=None,repeat=1,brute=False):
    output=pathlib.Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    values=native_scene()
    with tempfile.TemporaryDirectory(prefix="cicada-bvh-") as tmp:
        tmp=pathlib.Path(tmp);runner=build_runner(tmp,len(values)+1,precision)
        scene=tmp/"scene.f32";rgba=tmp/"out.rgba"
        write_scene(scene,values,int(brute))
        result=dispatch(runner,scene,rgba,width,height,software,device,repeat)
        raw=rgba.read_bytes()
        if len(raw)!=width*height*4 or any(a!=255 for a in raw[3::4]):
            raise ValueError("invalid RGBA frame")
        pixels=bytes(c for i,c in enumerate(raw) if i%4!=3)
        with output.open("xb") as f:
            f.write(f"P6\n{width} {height}\n255\n".encode()+pixels)
        print(result.stdout,end="")
        if result.stderr:
            print(result.stderr,file=sys.stderr,end="")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=pathlib.Path)
    p.add_argument("--width",type=int,default=480)
    p.add_argument("--height",type=int,default=320)
    p.add_argument("--precision",choices=("f32","f64"),default="f32")
    p.add_argument("--allow-software",action="store_true")
    p.add_argument("--device",type=int)
    p.add_argument("--repeat",type=int,default=1)
    p.add_argument("--brute",action="store_true",help="test every triangle instead of using BVH")
    a=p.parse_args()
    render(a.output,a.width,a.height,a.precision,a.allow_software,a.device,a.repeat,a.brute)


if __name__=="__main__":
    main()
