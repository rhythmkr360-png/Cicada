"""Independent ray/sphere oracle for the portable Cicada compute image demo."""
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
SPEC=importlib.util.spec_from_file_location("raytrace_scene",ROOT/"examples"/"gpu-raytrace"/"render.py")
SCENE=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(SCENE)
LIGHT=(-0.4512199429985135, 0.8021687875529129, -0.39105728393204503)
FAR=1e6


def f32(x):
    return struct.unpack("<f",struct.pack("<f",x))[0]


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def add(a,b):
    return tuple(x+y for x,y in zip(a,b))


def mul(a,t):
    return tuple(x*t for x in a)


def sub(a,b):
    return add(a,mul(b,-1))


def normalize(a):
    length=math.sqrt(dot(a,a))
    return mul(a,1/length) if length else (0,0,0)


def mix(a,b,t):
    return add(mul(a,1-t),mul(b,t))


def clamp(x):
    return min(1,max(0,x))


def sphere_t(origin,direction,sphere):
    center,radius,_=sphere
    q=sub(origin,center);b=dot(q,direction)
    h=b*b-dot(q,q)+radius*radius
    if h<0:
        return FAR
    q=math.sqrt(h)
    return min((v for v in (-b-q,-b+q) if v>.002),default=FAR)


def trace(origin,direction,spheres):
    return min((sphere_t(origin,direction,s),i) for i,s in enumerate(spheres))


def ray_pixel(x,y,w,h,values):
    spheres=[(tuple(values[j:j+3]),values[j+3],tuple(values[j+4:j+7]))
             for j in range(0,len(values),7)]
    d=normalize(((2*(x+.5)-w)/h,(h-2*(y+.5))/h-.15,1.85))
    origin=(0,.35,0)
    t,i=trace(origin,d,spheres)
    ground=(-1-origin[1])/d[1] if d[1]<-.0001 else FAR
    floor=ground<t
    if floor:
        t=ground
    sky=mix((.110,.160,.260),(.035,.075,.160),clamp(.5+d[1]*.9))
    if t>=FAR:
        color=sky
    else:
        p=add(origin,mul(d,t))
        if floor:
            n,base=(0,1,0),(.24,.28,.34)
        else:
            center,radius,base=spheres[i]
            n=mul(sub(p,center),1/radius)
        shadow=trace(add(p,mul(n,.004)),LIGHT,spheres)[0]<FAR
        diffuse=0 if shadow else max(0,dot(n,LIGHT))
        halfway=normalize(sub(LIGHT,d))
        highlight=.55*max(0,dot(n,halfway))**32 if diffuse>0 else 0
        color=add(mul(base,.12+.88*diffuse),(highlight,)*3)
        if floor:
            ro=add(p,(0,.004,0));rd=(d[0],-d[1],d[2])
            rt,ri=trace(ro,rd,spheres)
            reflection=sky
            if rt<FAR:
                center,radius,base=spheres[ri]
                rn=mul(sub(add(ro,mul(rd,rt)),center),1/radius)
                reflection=mul(base,.12+.88*max(0,dot(rn,LIGHT)))
            color=mix(color,reflection,.20+.35*(1+d[1])**2)
        color=mix(sky,color,1/(1+.012*t*t))
    rgb=tuple(math.floor(f32(f32(math.sqrt(clamp(c)))*255)+.5) for c in color)
    return (*rgb,255)


def reference(width,height,values):
    values=tuple(map(f32,values))
    return bytes(c for y in range(height) for x in range(width)
                 for c in ray_pixel(x,y,width,height,values))


@unittest.skipUnless(sys.platform.startswith("linux") and
                     platform.machine().lower() in ("x86_64","amd64"),
                     "Linux x64 native image kernel")
class RayTraceSceneTests(unittest.TestCase):
    def test_input_roundtrip_and_native_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=pathlib.Path(tmp);scene=tmp/"scene.f32"
            SCENE.write_scene(scene)
            values=struct.unpack("<21f",scene.read_bytes())
            self.assertEqual(values,tuple(map(f32,SCENE.SCENE)))
            w,h=64,36
            src=SCENE.SHADER.read_text()+"\n@0()i{using scene:=D(21);\n"
            src+="".join(f"scene[{i}]={v!r};\n" for i,v in enumerate(values))
            src+=(f"for y in {h}{{for x in {w}{{using c:=pixel(x,y,{w},{h},scene);"
                  "!i(unit(c[0])*255.0+0.5),i(unit(c[1])*255.0+0.5),"
                  "i(unit(c[2])*255.0+0.5),i(unit(c[3])*255.0+0.5);}}^0;}\n")
            path=tmp/"cpu.cicada";path.write_text(src)
            native=subprocess.check_output([sys.executable,str(ROOT/"cicada.py"),
                                            "run",str(path),"--ownership","checked","-O3"],
                                           cwd=ROOT,text=True)
            actual=bytes(map(int,native.splitlines()))
            want=reference(w,h,values)
            self.assertEqual(len(actual),len(want))
            self.assertLessEqual(max(abs(a-b) for a,b in zip(actual,want)),1)

    def test_compute_dispatch_against_independent_rays(self):
        if not all(shutil.which(t) for t in ("glslangValidator","spirv-val")):
            self.skipTest("optional Vulkan shader tools not available")
        cc=shlex.split(os.environ.get("CC","cc"))
        if not cc or not shutil.which(cc[0]):
            self.skipTest("C compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            tmp=pathlib.Path(tmp)
            probe=tmp/"probe.c"
            probe.write_text("#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,\"vkCreateInstance\");}")
            p=subprocess.run([*cc,str(probe),*shlex.split(os.environ.get("NIRAL_VULKAN_LIB","-lvulkan")),
                              "-o",str(tmp/"probe")],capture_output=True)
            if p.returncode:
                self.skipTest("Vulkan headers/loader unavailable")
            prior=None
            for precision in ("f32","f64"):
                with self.subTest(precision=precision):
                    d=tmp/precision;d.mkdir()
                    runner=SCENE.build_runner(d,precision)
                    listed=subprocess.run([str(runner),"--list"],capture_output=True,text=True)
                    if listed.returncode and ("vkCreateInstance" in listed.stderr or
                                              "vkEnumeratePhysicalDevices" in listed.stderr):
                        self.skipTest("Vulkan loader or ICD cannot enumerate adapters")
                    self.assertEqual(listed.returncode,0,listed.stderr)
                    if not any(a["eligible"] for a in json.loads(listed.stdout)):
                        if precision=="f64":
                            continue
                        self.skipTest("No suitable image adapter")
                    for j,values in enumerate((SCENE.SCENE,tuple(
                            .9 if i==4 else .1 if i==5 else v
                            for i,v in enumerate(SCENE.SCENE)))):
                        scene=d/f"scene-{j}.f32";rgba=d/f"image-{j}.rgba"
                        SCENE.write_scene(scene,values)
                        # Deliberately odd dimensions: final workgroup is partial.
                        w,h=97,61
                        result=SCENE.dispatch(runner,scene,rgba,w,h,True,repeat=2)
                        self.assertNotIn("Validation Error",result.stderr)
                        receipt=json.loads(result.stdout)
                        self.assertEqual(receipt["frames"],2)
                        self.assertEqual(receipt["scene_count"],21)
                        self.assertEqual(receipt["shader_float64_enabled"],precision=="f64")
                        self.assertFalse(receipt["shader_int64_enabled"])
                        self.assertGreaterEqual(receipt["vk_dispatch_commands_per_frame"],1)
                        actual=rgba.read_bytes();want=reference(w,h,values)
                        self.assertEqual(len(actual),len(want))
                        self.assertTrue(all(a==255 for a in actual[3::4]))
                        bad=sum(max(abs(actual[i+k]-want[i+k]) for k in range(3))>2
                                for i in range(0,len(actual),4))
                        self.assertLessEqual(bad,4)
                        if j==0:
                            prior=actual
                        else:
                            self.assertNotEqual(prior,actual)
                    if precision=="f32":
                        # Same authored shader, another compile-time scene count.
                        values=SCENE.SCENE+(-2.1,-.6,6.2,.4,.85,.18,.1,
                                            2.3,-.65,6.5,.35,.1,.85,.2)
                        five=d/"five";five.mkdir()
                        sc=five/"five.f32";out=five/"five.rgba"
                        SCENE.write_scene(sc,values)
                        exe=SCENE.build_runner(five,"f32",len(values))
                        run=SCENE.dispatch(exe,sc,out,97,61,True)
                        self.assertEqual(json.loads(run.stdout)["scene_count"],35)
                        want=reference(97,61,values);actual=out.read_bytes()
                        self.assertEqual(len(actual),len(want))
                        self.assertLessEqual(sum(max(abs(actual[i+k]-want[i+k]) for k in range(3))>2
                                                 for i in range(0,len(actual),4)),4)


if __name__=="__main__":
    unittest.main()
