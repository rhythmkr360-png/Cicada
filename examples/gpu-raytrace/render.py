#!/usr/bin/env python3
"""Compute-ray-trace the Cicada example through an actual Vulkan dispatch."""
import argparse
import math
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT=pathlib.Path(__file__).resolve().parents[2]
SHADER=pathlib.Path(__file__).with_name("scene.cicada")
SCENE=(
    -1.10,-0.18,4.90,0.82,0.08,0.65,0.80,
    1.12,-0.11,5.60,0.89,0.90,0.42,0.09,
    0.20,-0.48,3.75,0.52,0.50,0.17,0.65,
)
SCENE_COUNT=len(SCENE)
MAX_SPHERES=256


def write_scene(path,values=SCENE):
    count=len(values)
    if not 0<count<=7*MAX_SPHERES or count%7 or not all(math.isfinite(v) for v in values):
        raise ValueError("the scene expects one or more complete, finite sphere records")
    for j in range(0,count,7):
        if values[j+3]<=0 or not all(0<=v<=1 for v in values[j+4:j+7]):
            raise ValueError("each radius must be positive and RGB must be in [0,1]")
    fmt=f"<{count}f"
    data=struct.pack(fmt,*values)
    packed=struct.unpack(fmt,data)
    if not all(math.isfinite(v) for v in packed) or any(packed[j+3]<=0 for j in range(0,count,7)):
        raise ValueError("sphere values must remain finite and radii positive in f32")
    with pathlib.Path(path).open("xb") as out:
        out.write(data)


def build_runner(directory,precision="f32",scene_count=SCENE_COUNT):
    runner=pathlib.Path(directory)/"raytrace"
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


def ppm(width,height,rgba):
    raw=pathlib.Path(rgba).read_bytes()
    if len(raw)!=width*height*4 or any(a!=255 for a in raw[3::4]):
        raise ValueError("unexpected ray trace output")
    return f"P6\n{width} {height}\n255\n".encode()+bytes(
        c for i,c in enumerate(raw) if i%4!=3)


def render(output,width=640,height=360,precision="f32",software=False,
           device=None,repeat=1,scene_values=SCENE):
    output=pathlib.Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(prefix="cicada-raytrace-") as tmp:
        tmp=pathlib.Path(tmp)
        scene=tmp/"scene.f32";rgba=tmp/"image.rgba"
        write_scene(scene,scene_values)
        runner=build_runner(tmp,precision,len(scene_values))
        receipt=dispatch(runner,scene,rgba,width,height,software,device,repeat)
        if receipt.stderr:
            print(receipt.stderr,file=sys.stderr,end="")
        with output.open("xb") as out:
            out.write(ppm(width,height,rgba))
        print(receipt.stdout,end="")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=pathlib.Path)
    p.add_argument("--width",type=int,default=640)
    p.add_argument("--height",type=int,default=360)
    p.add_argument("--precision",choices=("f32","f64"),default="f32")
    p.add_argument("--allow-software",action="store_true")
    p.add_argument("--device",type=int)
    p.add_argument("--repeat",type=int,default=1)
    p.add_argument("--scene",type=pathlib.Path,help="raw little-endian f32 sphere records (7 values per sphere)")
    a=p.parse_args()
    values=SCENE
    if a.scene is not None:
        if not 0<a.scene.stat().st_size<=MAX_SPHERES*28 or a.scene.stat().st_size%28:
            raise ValueError("scene file must contain complete 28-byte sphere records")
        raw=a.scene.read_bytes();values=struct.unpack(f"<{len(raw)//4}f",raw)
    render(a.output,a.width,a.height,a.precision,a.allow_software,a.device,a.repeat,values)


if __name__=="__main__":
    main()
