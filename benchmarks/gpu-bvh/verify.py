#!/usr/bin/env python3
"""Compare exact BVH/brute rendering and encoded per-pixel intersection counts."""
import argparse
import hashlib
import importlib.util
import json
import pathlib
import tempfile

ROOT=pathlib.Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location("scene",ROOT/"examples/gpu-bvh/render.py")
SCENE=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(SCENE)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--allow-software",action="store_true")
    p.add_argument("--width",type=int,default=480)
    p.add_argument("--height",type=int,default=320)
    args=p.parse_args()
    values=SCENE.native_scene();nodes,triangles=map(int,values[:2])
    with tempfile.TemporaryDirectory() as tmp:
        tmp=pathlib.Path(tmp);runner=SCENE.build_runner(tmp,len(values)+1);frames=[]
        for mode in range(4):
            scene=tmp/f"{mode}.f32";out=tmp/f"{mode}.rgba"
            SCENE.write_scene(scene,values,mode)
            r=SCENE.dispatch(runner,scene,out,args.width,args.height,args.allow_software)
            info=json.loads(r.stdout)
            raw=out.read_bytes()
            assert len(raw)==args.width*args.height*4 and set(raw[3::4])=={255}
            frames.append(raw)
        assert frames[0]==frames[1],"accelerated scene differs"
        assert set(frames[3][::4])=={triangles},"brute diagnostic expected all triangles"
        a,b=sum(frames[2][::4]),sum(frames[3][::4])
        assert max(frames[2][1::4])<=nodes
        report={"adapter":info["adapter"],"pixels":args.width*args.height,
                "nodes":nodes,"triangles":triangles,"identical":True,
                "rgba_sha256":hashlib.sha256(frames[0]).hexdigest(),
                "bvh_primitive_tests":a,"brute_primitive_tests":b,
                "bvh_box_tests":sum(frames[2][1::4]),
                "primitive_test_reduction":1-a/b}
        print(json.dumps(report,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
