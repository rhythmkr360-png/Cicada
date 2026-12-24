"""End-to-end native mesh, texture, shader and shared-depth rendering oracle."""
import importlib.util
import json
import math
import os
import pathlib
import platform
import shlex
import shutil
import struct
import sys
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "vulkan_material_scene", ROOT/"examples"/"vulkan-material"/"render.py")
SCENE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCENE)

# Independent analytic box geometry and perspective. Avoid uncertain
# subpixel silhouettes/texture texel boundaries and near-equal surfaces.
BOXES = (
    ((3.4,.05,3.9),0.0,(0.0,-2.40,7.8),(.47,.54,.62)),
    ((.82,.82,.82),.55,(-1.12,-1.53,5.6),(.49,.85,.92)),
    ((.78,.93,.73),-.4,(1.08,-1.42,6.4),(.98,.70,.42)),
)
LIGHT = (-.4558423058385518,.7597371763975864,-.4634396776025277)


def analytic_pixel(x,y):
    # Inverse camera pitch: camera ray into the original world.
    vc,vs=math.cos(.23),math.sin(.23)
    dx,dy,dz=(x+.5-240)/360,(160-y-.5)/360,1.0
    d=(dx,vc*dy-vs*dz,vs*dy+vc*dz)
    intersections=[]
    for box in BOXES:
        half,yaw,trans,tint=box
        c,s=math.cos(yaw),math.sin(yaw)
        def inv(v):
            return (c*v[0]-s*v[2],v[1],s*v[0]+c*v[2])
        o=inv(tuple(-t for t in trans));v=inv(d)
        near,far,plane=-math.inf,math.inf,None
        for i in range(3):
            if abs(v[i])<1e-14:
                if abs(o[i])>half[i]:
                    near=math.inf;break
                continue
            lo,hi=(-half[i]-o[i])/v[i],(half[i]-o[i])/v[i]
            sign=1 if lo>hi else -1
            if min(lo,hi)>near:
                near,plane=min(lo,hi),(i,sign)
            far=min(far,max(lo,hi))
        if near<=far and near>0.5 and near<20 and plane is not None:
            pt=tuple((o[i]+near*v[i])/half[i] for i in range(3))
            intersections.append((near,pt,plane,c,s,tint))
        elif math.isfinite(near) and abs(near-far)<.025:
            return None
    if not intersections:
        return ((16,22,32),-1)
    intersections.sort(key=lambda k:k[0])
    t,pt,(axis,sign),c,s,tint=intersections[0]
    if len(intersections)>1 and intersections[1][0]-t<.02:
        return None
    if any(abs(pt[i])>.985 for i in range(3) if i!=axis):
        return None
    if axis==0:
        u=(pt[2]+1)/2;v=(1-pt[1])/2
        normal=(sign*c,0,-sign*s)
    elif axis==1:
        u=(pt[0]+1)/2;v=(pt[2]+1)/2
        normal=(0,sign,0)
    else:
        u=(pt[0]+1)/2;v=(1-pt[1])/2
        normal=(sign*s,0,sign*c)
    fu,fv=u*32,v*32
    if any(abs(q-round(q))<.025 for q in (fu,fv)):
        return None
    a,b=math.floor(fu),math.floor(fv)
    if not 0<=a<32 or not 0<=b<32:
        return None
    # Independent nearest-sampled fixture texel.
    if a%8==0 or b%8==0:
        tex=(105,113,121)
    elif (a//8+b//8)%2:
        tex=(159,168,176)
    else:
        tex=(244,239,230)
    normal=(normal[0],vc*normal[1]+vs*normal[2],-vs*normal[1]+vc*normal[2])
    lighting=.20+.80*max(0,sum(a*b for a,b in zip(normal,LIGHT)))
    return (tuple(round(tex[i]*tint[i]*lighting) for i in range(3)),1)


def parse_ppm(path):
    header=b"P6\n480 320\n255\n"
    raw=path.read_bytes()
    if not raw.startswith(header) or len(raw)!=len(header)+480*320*3:
        raise ValueError("invalid scene PPM")
    return raw[len(header):]


@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine().lower()
                     in ("x86_64","amd64"),"native Linux x64 graphics")
class MaterialSceneTests(unittest.TestCase):
    def test_native_vertex_texture_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=pathlib.Path(tmp);mesh=tmp/"scene.mesh";tex=tmp/"scene.tex"
            self.assertEqual(SCENE.prepare_mesh(mesh),[(0,36),(36,36),(72,36)])
            SCENE.prepare_texture(tex)
            raw=mesh.read_bytes()
            self.assertEqual(raw[:8],b"CICMAT01")
            self.assertEqual(struct.unpack_from("<II",raw,8),(72,108))
            self.assertEqual(len(raw),16+72*44+108*4)
            v=struct.unpack_from("<792f",raw,16)
            for j in range(72):
                n=v[j*11+8:j*11+11]
                self.assertAlmostEqual(sum(x*x for x in n),1.,places=6)
            ix=struct.unpack_from("<108I",raw,16+72*44)
            for j in range(3):
                self.assertEqual(set(ix[j*36:j*36+36]),set(range(j*24,(j+1)*24)))
            pixels=tex.read_bytes()
            self.assertEqual(pixels[:8],b"CICTEX01")
            self.assertEqual(struct.unpack_from("<II",pixels,8),(32,32))
            self.assertEqual(len(pixels),16+32*32*4)

    def assert_scene(self, precision):
        if not all(shutil.which(x) for x in ("glslangValidator","spirv-val")):
            self.skipTest("optional Vulkan shader tools missing")
        cc=shlex.split(os.environ.get("CC","cc"))
        if not cc or not shutil.which(cc[0]):
            self.skipTest("C compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            tmp=pathlib.Path(tmp);probe=tmp/"probe.c"
            probe.write_text("#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,\"vkCreateInstance\");}")
            p=subprocess.run([*cc,str(probe),*shlex.split(os.environ.get("NIRAL_VULKAN_LIB","-lvulkan")),
                              "-o",str(tmp/"probe")],capture_output=True)
            if p.returncode:
                self.skipTest("Vulkan headers/loader unavailable")
            runner,mesh,tex,ranges=SCENE.build_scene(tmp,precision)
            listed=subprocess.run([str(runner),"--list"],capture_output=True,text=True)
            if listed.returncode and ("vkCreateInstance" in listed.stderr or
                                      "vkEnumeratePhysicalDevices" in listed.stderr):
                self.skipTest("Vulkan loader or ICD cannot enumerate adapters")
            self.assertEqual(listed.returncode,0,listed.stderr)
            if not any(a["eligible"] for a in json.loads(listed.stdout)):
                self.skipTest("No suitable material graphics adapter")
            a,b=tmp/"multi.ppm",tmp/"single.ppm"
            for out,rr in ((a,ranges),(b,[])):
                r=subprocess.run(SCENE.render_args(runner,mesh,tex,rr,out,True,repeat=3),
                                 capture_output=True,text=True,check=True)
                self.assertNotIn("Validation Error",r.stderr)
                receipt=json.loads(r.stdout)
                self.assertTrue(receipt["material"])
                self.assertEqual(receipt["shader_float64_enabled"],precision=="f64")
                self.assertEqual(receipt["indexed_draw_commands_per_frame"],len(rr) or 1)
            actual=parse_ppm(a)
            self.assertEqual(actual,parse_ppm(b))
            checked=shaded=0
            for y in range(0,320,2):
                for x in range(0,480,2):
                    ref=analytic_pixel(x,y)
                    if ref is None:
                        continue
                    want,fg=ref;off=(y*480+x)*3;got=actual[off:off+3]
                    self.assertTrue(all(abs(got[i]-want[i])<=1 for i in range(3)),
                                    f"pixel {x},{y}: {tuple(got)} != {want}")
                    checked+=1;shaded+=fg==1
            self.assertGreater(checked,30000)
            self.assertGreater(shaded,10000)

    def test_textured_lit_scene_f32_and_multiple_draw_ranges(self):
        self.assert_scene("f32")

    def test_textured_lit_scene_f64_and_multiple_draw_ranges(self):
        self.assert_scene("f64")


if __name__=="__main__":
    unittest.main()
