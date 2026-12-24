#!/usr/bin/env python3
"""Render the reflective white-room example with Cicada and Vulkan."""
import argparse
import importlib.util
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT=pathlib.Path(__file__).resolve().parents[2]
SHADER=pathlib.Path(__file__).with_name("scene.cicada")
SPHERES=(-1.25,-.38,4.2,1.22,.92,.95,1.,1.25,-.35,5.,1.25,.99,.86,.66)
SPEC=importlib.util.spec_from_file_location("ray_image_io",ROOT/"examples/gpu-raytrace/render.py")
IO=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(IO)


def build_runner(directory,precision="f32"):
    runner=pathlib.Path(directory)/"reflective-room"
    subprocess.run([sys.executable,str(ROOT/"gpu"/"build_image_runner.py"),
                    str(SHADER),"pixel","--precision",precision,
                    "--scene-count","14","-o",str(runner)],check=True,cwd=ROOT)
    return runner


def render(output,width=1600,height=1000,precision="f32",software=False,device=None,repeat=1):
    output=pathlib.Path(output).resolve()
    if output.exists():raise FileExistsError(output)
    with tempfile.TemporaryDirectory(prefix="cicada-reflective-room-") as tmp:
        tmp=pathlib.Path(tmp);runner=build_runner(tmp,precision)
        scene=tmp/"room.f32";rgba=tmp/"room.rgba"
        scene.write_bytes(struct.pack("<14f",*SPHERES))
        receipt=IO.dispatch(runner,scene,rgba,width,height,software,device,repeat)
        with output.open("xb") as f:f.write(IO.ppm(width,height,rgba))
        if receipt.stderr:print(receipt.stderr,file=sys.stderr,end="")
        print(receipt.stdout,end="")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=pathlib.Path)
    p.add_argument("--width",type=int,default=1600);p.add_argument("--height",type=int,default=1000)
    p.add_argument("--precision",choices=("f32","f64"),default="f32")
    p.add_argument("--allow-software",action="store_true");p.add_argument("--device",type=int)
    p.add_argument("--repeat",type=int,default=1)
    a=p.parse_args()
    render(a.output,a.width,a.height,a.precision,a.allow_software,a.device,a.repeat)


if __name__=="__main__":
    main()
