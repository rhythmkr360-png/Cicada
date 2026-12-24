#!/usr/bin/env python3
"""Render a Cicada-generated indexed box with two compiled Vulkan shaders."""
import argparse
import math
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
PROJECT = ROOT / "packages" / "vulkan-mesh.nproj"
SHADERS = ROOT / "examples" / "gpu-graphics" / "scene.cicada"
WIDTH, HEIGHT = 192, 144
PALETTE = (0x58c3d8, 0x5781bc, 0x1d829f, 0x3e7aae, 0x237087, 0xa4e8eb)


def cli(*args):
    subprocess.run([sys.executable, *map(str, args)], check=True, cwd=ROOT)


def prepare_mesh(path):
    """Pack the native geometry stream into the renderer's public file ABI.

    Each face shares its own four vertices. Duplicating across faces preserves
    distinct flat face colors without introducing seams within either triangle.
    No transforms or projection are performed by Python.
    """
    result = subprocess.check_output(
        [sys.executable, str(ROOT / "cicada.py"), "run", str(PROJECT),
         "--ownership", "checked", "-O3"], text=True, cwd=ROOT
    ).splitlines()
    nv, ni = map(int, result[:2])
    if (nv, ni) != (8, 36) or len(result) != 2 + 3*nv + ni:
        raise ValueError("unexpected mesh dimensions")
    xyz = list(map(float, result[2:2+3*nv]))
    indices = list(map(int, result[2+3*nv:]))
    if not all(math.isfinite(v) for v in xyz) or not all(0 <= k < nv for k in indices):
        raise ValueError("invalid native mesh stream")
    vertices, triangles = [], []
    for face, col in enumerate(PALETTE):
        face_map = {}
        rgb = ((col >> 16)/255, ((col >> 8) & 255)/255, (col & 255)/255)
        for index in indices[face*6:face*6+6]:
            if index not in face_map:
                face_map[index] = len(vertices)
                vertices.append((*xyz[3*index:3*index+3], *rgb))
            triangles.append(face_map[index])
    assert len(vertices) == 24 and len(triangles) == 36
    packed = (b"CICMESH1" + struct.pack("<II", len(vertices), len(triangles)) +
              b"".join(struct.pack("<6f", *v) for v in vertices) +
              struct.pack("<" + "I"*len(triangles), *triangles))
    with path.open("xb") as out:
        out.write(packed)


def build_scene(directory, precision="f32"):
    directory = pathlib.Path(directory)
    vertex, fragment, runner, mesh = [directory / name for name in (
        "scene.vert.spv", "scene.frag.spv", "renderer", "box.mesh")]
    for stage, dest in (("vertex", vertex), ("fragment", fragment)):
        cli(ROOT / "cicada.py", "gpu-shader", SHADERS, stage, "--stage", stage,
            "--precision", precision, "-o", dest)
    cli(ROOT / "gpu" / "build_mesh_runner.py", vertex, fragment, "-o", runner)
    prepare_mesh(mesh)
    return runner, mesh


def render(output, precision="f32", software=False, device=None, repeat=1):
    output = pathlib.Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(prefix="cicada-vulkan-scene-") as tmp:
        runner, mesh = build_scene(tmp, precision)
        args = [str(runner)]
        if software:
            args += ["--allow-software"]
        if device is not None:
            args += ["--device", str(device)]
        args += ["--repeat", str(repeat), str(mesh), str(output), str(WIDTH), str(HEIGHT)]
        subprocess.run(args, check=True, cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=pathlib.Path)
    parser.add_argument("--precision", choices=("f32", "f64"), default="f32")
    parser.add_argument("--allow-software", action="store_true")
    parser.add_argument("--device", type=int)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    render(args.output, args.precision, args.allow_software, args.device, args.repeat)


if __name__ == "__main__":
    main()
