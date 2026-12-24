#!/usr/bin/env python3
"""Render textured and lit indexed objects using compiled Cicada shaders."""
import argparse
import math
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
PROJECT = ROOT / "packages" / "vulkan-material.nproj"
SHADERS = pathlib.Path(__file__).with_name("shaders.cicada")
WIDTH, HEIGHT = 480, 320
TEXTURE_SIZE = 32


def cli(*args):
    subprocess.run([sys.executable, *map(str, args)], check=True, cwd=ROOT)


def prepare_mesh(path):
    """Serialize the geometry, tints, normals and UVs from native Cicada."""
    lines = subprocess.check_output(
        [sys.executable, str(ROOT / "cicada.py"), "run", str(PROJECT),
         "--ownership", "checked", "-O3"], text=True, cwd=ROOT
    ).splitlines()
    iterator = iter(lines)
    count = int(next(iterator))
    if count != 3:
        raise ValueError("expected three independent scene objects")
    vertices, indices, ranges = [], [], []
    for _ in range(count):
        nv, ni = int(next(iterator)), int(next(iterator))
        if (nv, ni) != (24, 36):
            raise ValueError("unexpected object mesh dimensions")
        start = len(vertices)
        for _ in range(nv):
            vertex = tuple(float(next(iterator)) for _ in range(11))
            if not all(math.isfinite(v) for v in vertex):
                raise ValueError("nonfinite vertex")
            vertices.append(vertex)
        first = len(indices)
        for _ in range(ni):
            i = int(next(iterator))
            if not 0 <= i < nv:
                raise ValueError("index out of bounds")
            indices.append(start+i)
        ranges.append((first, ni))
    if next(iterator, None) is not None:
        raise ValueError("unexpected native stream suffix")
    raw = (b"CICMAT01" + struct.pack("<II", len(vertices), len(indices)) +
           b"".join(struct.pack("<11f", *v) for v in vertices) +
           struct.pack("<" + "I"*len(indices), *indices))
    with path.open("xb") as out:
        out.write(raw)
    return ranges


def texture_rgb(x, y):
    """A small two-tone texture with thin grid lines, not procedural shader logic."""
    if x % 8 == 0 or y % 8 == 0:
        return (105, 113, 121)
    if (x//8+y//8) % 2:
        return (159, 168, 176)
    return (244, 239, 230)


def prepare_texture(path):
    size = TEXTURE_SIZE
    pixels = bytes(c for y in range(size) for x in range(size) for c in (*texture_rgb(x,y),255))
    with path.open("xb") as out:
        out.write(b"CICTEX01"+struct.pack("<II",size,size)+pixels)


def build_scene(directory, precision="f32"):
    directory = pathlib.Path(directory)
    vertex, fragment, runner, mesh, texture = [
        directory / name for name in ("scene.vert.spv","scene.frag.spv",
                                      "renderer","scene.mesh","scene.tex")]
    for stage, dest in (("vertex",vertex),("fragment",fragment)):
        cli(ROOT/"cicada.py","gpu-shader",SHADERS,stage,"--profile","material",
            "--stage",stage,"--precision",precision,"-o",dest)
    cli(ROOT/"gpu"/"build_mesh_runner.py","--material",vertex,fragment,"-o",runner)
    ranges = prepare_mesh(mesh)
    prepare_texture(texture)
    return runner,mesh,texture,ranges


def render_args(runner,mesh,texture,ranges,output,software=False,device=None,repeat=1):
    args = [str(runner),"--texture",str(texture)]
    if software:
        args += ["--allow-software"]
    if device is not None:
        args += ["--device",str(device)]
    args += ["--repeat",str(repeat)]
    for first,count in ranges:
        args += ["--draw-range",str(first),str(count)]
    return args+[str(mesh),str(output),str(WIDTH),str(HEIGHT)]


def render(output,software=False,device=None,repeat=1,precision="f32"):
    output=pathlib.Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(prefix="cicada-vulkan-material-") as tmp:
        runner,mesh,texture,ranges=build_scene(tmp,precision)
        subprocess.run(render_args(runner,mesh,texture,ranges,output,software,device,repeat),
                       check=True,cwd=ROOT)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=pathlib.Path)
    parser.add_argument("--allow-software",action="store_true")
    parser.add_argument("--device",type=int)
    parser.add_argument("--repeat",type=int,default=1)
    parser.add_argument("--precision",choices=("f32","f64"),default="f32")
    args=parser.parse_args()
    render(args.output,args.allow_software,args.device,args.repeat,args.precision)


if __name__=="__main__":
    main()
