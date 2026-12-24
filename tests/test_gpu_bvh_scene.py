"""Actual compiled portable BVH traversal compared with brute rays and oracle."""
import importlib.util
import json
import math
import os
import pathlib
import platform
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=pathlib.Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location("bvh_scene",ROOT/"examples"/"gpu-bvh"/"render.py")
SCENE=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(SCENE)
LIGHT=(-.451219943,.802168788,-.391057284)


def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def mul(a,c):return tuple(x*c for x in a)
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def unit(a):return mul(a,1/math.sqrt(dot(a,a)))
def clamp(x):return min(1.,max(0.,x))


def reference(x,y,w,h,tris):
    """Plane intersection + barycentric area method, independent of Moller-Trumbore."""
    dx,dy,dz=unit(((2*(x+.5)-w)/h,(h-2*(y+.5))/h-.20,1.85))
    ray=(dx,dy,dz)
    sky=clamp(.5+dy*.8);sky_rgb=(.07+.04*(1-sky),.10+.06*(1-sky),.18+.06*(1-sky))
    best=1e6;best_data=None;edge=False
    for a,b,c,rgb in tris:
        u,v=sub(b,a),sub(c,a);n=cross(u,v);nn=dot(n,n)
        den=dot(n,ray)
        if nn<1e-16 or abs(den)<1e-10:continue
        t=dot(n,a)/den
        if t<=.001 or t>best:continue
        p=mul(ray,t)
        b0=dot(n,cross(sub(b,p),sub(c,p)))/nn
        b1=dot(n,cross(sub(c,p),sub(a,p)))/nn
        b2=1-b0-b1
        minimum=min(b0,b1,b2)
        if minimum<0:
            if minimum>-.005:edge=True
            continue
        best=t;best_data=(n,rgb,minimum)
    if best_data is None:
        if edge:return None
        color=sky_rgb
    else:
        n,rgb,minimum=best_data
        if edge or minimum<.008:return None
        light=.15+.85*clamp(dot(unit(n),LIGHT))
        fog=1/(1+.007*best*best)
        color=tuple(rgb[i]*light*fog+sky_rgb[i]*(1-fog) for i in range(3))
    return tuple(round(255*math.sqrt(clamp(c))) for c in color)


def triangle_records(values):
    v=struct.unpack(f"<{len(values)}f",struct.pack(f"<{len(values)}f",*values))
    nodes,tris=map(int,v[:2]);off=2+9*nodes
    return [(v[k:k+3],v[k+3:k+6],v[k+6:k+9],v[k+9:k+12])
            for k in range(off,off+13*tris,13)]


@unittest.skipUnless(sys.platform.startswith("linux") and
                     platform.machine().lower() in ("x86_64","amd64"),
                     "native Linux x64 BVH")
class GPUSceneTests(unittest.TestCase):
    def test_native_export_layout(self):
        values=SCENE.native_scene()
        nodes,triangles=map(int,values[:2])
        self.assertEqual(triangles,74)
        self.assertGreater(nodes,1)
        self.assertLessEqual(nodes,64)
        self.assertEqual(len(values),2+9*nodes+13*triangles)
        ids=[]
        for j in range(nodes):
            k=2+9*j;escape,first,count=map(int,values[k+6:k+9])
            self.assertTrue(j<escape<=nodes and count<=4)
            self.assertTrue(all(values[k+i]<=values[k+i+3] for i in range(3)))
            if count:
                ids.extend(range(first,first+count))
        self.assertEqual(ids,list(range(triangles)))

    def assert_scene(self,precision):
        if not all(shutil.which(x) for x in ("glslangValidator","spirv-val")):
            self.skipTest("optional Vulkan shader tools missing")
        cc=shlex.split(os.environ.get("CC","cc"))
        if not cc or not shutil.which(cc[0]):self.skipTest("C compiler missing")
        with tempfile.TemporaryDirectory() as tmp:
            tmp=pathlib.Path(tmp);probe=tmp/"probe.c"
            probe.write_text("#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,\"vkCreateInstance\");}")
            p=subprocess.run([*cc,str(probe),*shlex.split(os.environ.get("NIRAL_VULKAN_LIB","-lvulkan")),
                              "-o",str(tmp/"probe")],capture_output=True)
            if p.returncode:self.skipTest("Vulkan headers/loader unavailable")
            values=SCENE.native_scene();runner=SCENE.build_runner(tmp,len(values)+1,precision)
            listed=subprocess.run([str(runner),"--list"],capture_output=True,text=True)
            if listed.returncode and ("vkCreateInstance" in listed.stderr or
                                      "vkEnumeratePhysicalDevices" in listed.stderr):
                self.skipTest("Vulkan loader/ICD cannot enumerate adapters")
            self.assertEqual(listed.returncode,0,listed.stderr)
            if not any(a["eligible"] for a in json.loads(listed.stdout)):
                self.skipTest("No suitable image adapter")
            w,h=97,61;frames=[]
            for mode in range(4):
                scene=tmp/f"{mode}.f32";out=tmp/f"{mode}.rgba";SCENE.write_scene(scene,values,mode)
                r=SCENE.dispatch(runner,scene,out,w,h,True,repeat=2)
                self.assertNotIn("Validation Error",r.stderr)
                receipt=json.loads(r.stdout);self.assertEqual(receipt["frames"],2)
                self.assertEqual(receipt["shader_float64_enabled"],precision=="f64")
                self.assertFalse(receipt["shader_int64_enabled"])
                raw=out.read_bytes();self.assertEqual(len(raw),w*h*4)
                self.assertEqual(set(raw[3::4]),{255})
                frames.append(raw)
            self.assertEqual(frames[0],frames[1])
            self.assertEqual(set(frames[3][::4]),{74})
            self.assertLess(sum(frames[2][::4]),0.3*sum(frames[3][::4]))
            self.assertLessEqual(max(frames[2][1::4]),int(values[0]))
            tris=triangle_records(values);checked=0
            for y in range(h):
                for x in range(w):
                    expect=reference(x,y,w,h,tris)
                    if expect is None:continue
                    off=(y*w+x)*4;actual=frames[0][off:off+3]
                    self.assertTrue(all(abs(actual[i]-expect[i])<=1 for i in range(3)),
                                    f"pixel {x},{y}: {tuple(actual)} != {expect}")
                    checked+=1
            self.assertGreater(checked,5000)
            if precision=="f32":
                broken=list(values);broken[8]=0.0 # root escape, invalid forward topology
                sc=tmp/"invalid.f32";out=tmp/"invalid.rgba";SCENE.write_scene(sc,broken,0)
                SCENE.dispatch(runner,sc,out,9,5,True)
                self.assertEqual(out.read_bytes(),bytes((255,0,255,255))*45)

    def test_accelerated_and_brute_gpu_frames_f32(self):
        self.assert_scene("f32")

    def test_accelerated_and_brute_gpu_frames_f64(self):
        self.assert_scene("f64")


if __name__=="__main__":
    unittest.main()
