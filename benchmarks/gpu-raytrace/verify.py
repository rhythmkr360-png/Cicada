#!/usr/bin/env python3
"""Matched explicit and counted-loop ray tracers on the selected Vulkan adapter."""
import argparse
import hashlib
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT=pathlib.Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location("scene",ROOT/"examples"/"gpu-raytrace"/"render.py")
SCENE=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(SCENE)
EXPLICIT=pathlib.Path(__file__).with_name("explicit.cicada")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-software",action="store_true")
    parser.add_argument("--tokens",action="store_true",help="also count raw source tokens using tiktoken")
    args=parser.parse_args()
    report={}
    sources={"explicit":EXPLICIT,"counted":SCENE.SHADER}
    with tempfile.TemporaryDirectory() as tmp:
        d=pathlib.Path(tmp);scene=d/"scene.f32";SCENE.write_scene(scene)
        images={}
        for name,src in sources.items():
            spv=d/(name+".spv");runner=d/name;rgba=d/(name+".rgba")
            subprocess.run([sys.executable,str(ROOT/"cicada.py"),"gpu-image",str(src),"pixel",
                            "--precision","f32","--scene-count","21","-o",str(spv)],check=True)
            subprocess.run([sys.executable,str(ROOT/"gpu"/"build_image_runner.py"),str(src),"pixel",
                            "--precision","f32","--scene-count","21","-o",str(runner)],check=True)
            r=SCENE.dispatch(runner,scene,rgba,640,360,args.allow_software)
            info=json.loads(r.stdout)
            images[name]=rgba.read_bytes()
            report[name]={"spirv_bytes":spv.stat().st_size}
            report["adapter"]=info["adapter"]
        assert images["explicit"]==images["counted"],"different ray traced frame"
        report["rgba_sha256"]=hashlib.sha256(images["counted"]).hexdigest()
        report["pixels"]=640*360
    if args.tokens:
        import tiktoken
        report["source_tokens"]={enc:{name:len(tiktoken.get_encoding(enc).encode(src.read_text()))
                                     for name,src in sources.items()}
                                 for enc in ("o200k_base","cl100k_base")}
    print(json.dumps(report,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
