"""Material Vulkan resource and sampler tests (no external images or GPU claims)."""
import ctypes as C
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest

from test_vulkan_mesh import (ROOT,CC,LD,Config,Vertex,vertices,indices,spv_words,
                              compile_shader,proc)
from build_mesh_runner import build,shader

VERTEX="""#version 450
layout(location=0) in vec3 p;
layout(location=1) in vec3 color;
layout(location=2) in vec2 uv;
layout(location=3) in vec3 normal;
layout(location=0) out vec3 vcolor;
layout(location=1) out vec2 vuv;
layout(location=2) out vec3 vnormal;
void main(){gl_Position=vec4(p,1);vcolor=color;vuv=uv;vnormal=normal;}
"""
FRAGMENT="""#version 450
layout(location=0) in vec3 vcolor;
layout(location=1) in vec2 vuv;
layout(location=2) in vec3 vnormal;
layout(set=0,binding=0) uniform sampler2D tex;
layout(location=0) out vec4 out_color;
void main(){vec4 t=textureLod(tex,vuv,0);float d=0.2+0.8*max(0,-vnormal.z);
out_color=vec4(t.rgb*vcolor*d,t.a);}
"""
TEX=bytes([255,0,0,255,0,255,0,200,0,0,255,150,100,150,200,125])
BG=bytes([16,22,32,255])
def quad(x0,x1,nz,z=.5):
    return [(x,y,z,1,1,1,u,v,0,0,nz) for x,y,u,v in [
        (x0,-.75,0,1),(x1,-.75,1,1),(x1,.75,1,0),(x0,.75,0,0)]]
MESH=quad(-.875,0,-1)+quad(0,.875,1)
INDEX=[0,1,2,0,2,3,4,5,6,4,6,7]
def raw_mesh(v,i):
    return b"CICMAT01"+struct.pack("<II",len(v),len(i))+b"".join(struct.pack("<11f",*a) for a in v)+struct.pack(f"<{len(i)}I",*i)
def texture_file(t,w=2,h=2):
    return b"CICTEX01"+struct.pack("<II",w,h)+t

class MaterialABI(unittest.TestCase):
    def test_exact_material_ABI_and_wrong_sampler_fail_closed(self):
        if not all(shutil.which(x) for x in ("glslangValidator","spirv-val")):
            self.skipTest("optional Vulkan shader tools unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);v=compile_shader(d,"material.vert",VERTEX);f=compile_shader(d,"material.frag",FRAGMENT)
            self.assertFalse(shader(v,"vertex",True)[2]);self.assertFalse(shader(f,"fragment",True)[3])
            for p,stage in [(v,"vertex"),(f,"fragment")]:
                with self.assertRaisesRegex(ValueError,"interface must match|resources/descriptors"):
                    shader(p,stage)
            out=d/"preserve";out.write_bytes(b"previous")
            # Valid SPIR-V with incompatible descriptor layout gets rejected by the host builder.
            wrong=compile_shader(d,"wrong.frag",FRAGMENT.replace("binding=0","binding=1"))
            with self.assertRaisesRegex(ValueError,"set 0 binding 0"):
                build(v,wrong,out,material=True)
            array=compile_shader(d,"array.frag",FRAGMENT.replace("sampler2D tex","sampler2DArray tex").replace("tex,vuv,0","tex,vec3(vuv,0),0"))
            with self.assertRaisesRegex(ValueError,"nonarray float32 sampler2D"):
                build(v,array,out,material=True)
            extra=compile_shader(d,"extra.frag",FRAGMENT.replace("void main()","layout(set=0,binding=1) uniform sampler2D second;\nvoid main()").replace("t=textureLod(tex,vuv,0)","t=textureLod(tex,vuv,0)+textureLod(second,vuv,0)"))
            with self.assertRaisesRegex(ValueError,"exactly one"):
                build(v,extra,out,material=True)
            self.assertEqual(out.read_bytes(),b"previous")

class MaterialConfig(C.Structure):
    _fields_=[("mesh",Config),("texture_width",C.c_uint32),("texture_height",C.c_uint32)]
class MatVertex(C.Structure):
    _fields_=[("position",C.c_float*3),("color",C.c_float*3),("uv",C.c_float*2),("normal",C.c_float*3)]
class Range(C.Structure):
    _fields_=[("first_index",C.c_uint32),("index_count",C.c_uint32)]
def matverts(v):
    return (MatVertex*len(v))(*(MatVertex((C.c_float*3)(*a[:3]),(C.c_float*3)(*a[3:6]),
        (C.c_float*2)(*a[6:8]),(C.c_float*3)(*a[8:])) for a in v))

@unittest.skipUnless(sys.platform.startswith("linux"),"Linux Vulkan host")
class MaterialRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(shutil.which(x) for x in ("glslangValidator","spirv-val",CC[0])):
            raise unittest.SkipTest("optional Vulkan shader/compiler tools unavailable")
        t=tempfile.TemporaryDirectory();cls.addClassCleanup(t.cleanup);cls.d=Path(t.name)
        probe=cls.d/"probe.c";probe.write_text('#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,"vkCreateInstance");}')
        if proc(*CC,probe,*LD,"-o",cls.d/"probe").returncode:
            raise unittest.SkipTest("optional Vulkan C headers/loader unavailable")
        cls.v=compile_shader(cls.d,"mat.vert",VERTEX);cls.f=compile_shader(cls.d,"mat.frag",FRAGMENT)
        cls.exe=cls.d/"render";build(cls.v,cls.f,cls.exe,material=True)
        q=proc(cls.exe,"--list")
        if q.returncode:
            if "vkCreateInstance" in q.stderr or "vkEnumeratePhysicalDevices" in q.stderr:
                raise unittest.SkipTest("Vulkan loader/ICD could not enumerate adapters")
            raise AssertionError(q.stderr)
        cls.devices=json.loads(q.stdout)
        if not any(d["eligible"] for d in cls.devices):raise unittest.SkipTest("no eligible material graphics adapter")
        lib=cls.d/"resources.so"
        proc(*CC,"-O2","-std=c11","-Wall","-Wextra","-Werror","-shared","-fPIC",ROOT/"gpu/mesh_vulkan.c",*LD,"-o",lib,check=True)
        cls.lib=C.CDLL(str(lib))
        cls.lib.cicvk_create_material.argtypes=[C.POINTER(MaterialConfig),C.POINTER(C.c_uint32),C.c_size_t,C.POINTER(C.c_uint32),C.c_size_t,C.c_char_p]
        cls.lib.cicvk_create_material.restype=C.c_void_p
        cls.lib.cicvk_upload.argtypes=[C.c_void_p,C.POINTER(Vertex),C.c_uint32,C.POINTER(C.c_uint32),C.c_uint32]
        cls.lib.cicvk_upload_material.argtypes=[C.c_void_p,C.POINTER(MatVertex),C.c_uint32,C.POINTER(C.c_uint32),C.c_uint32]
        cls.lib.cicvk_upload_texture.argtypes=[C.c_void_p,C.POINTER(C.c_uint8),C.c_size_t]
        cls.lib.cicvk_draw_ranges.argtypes=[C.c_void_p,C.c_uint32,C.POINTER(Range),C.c_uint32]
        cls.lib.cicvk_draw.argtypes=[C.c_void_p,C.c_uint32]
        cls.lib.cicvk_read.argtypes=[C.c_void_p,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(C.c_float),C.c_size_t]
        cls.lib.cicvk_error.argtypes=[C.c_void_p];cls.lib.cicvk_error.restype=C.c_char_p
        cls.lib.cicvk_destroy.argtypes=[C.c_void_p];cls.lib.cicvk_destroy.restype=None
    def context(self,w,h):
        cfg=MaterialConfig(Config(w,h,16,36,-1,1,0,0),2,2)
        vs,fs=spv_words(self.v),spv_words(self.f);err=C.create_string_buffer(256)
        m=self.lib.cicvk_create_material(C.byref(cfg),vs,C.sizeof(vs),fs,C.sizeof(fs),err)
        self.assertTrue(m,err.value);self.addCleanup(self.lib.cicvk_destroy,m)
        return m
    def ok(self,m,result): self.assertEqual(result,0,self.lib.cicvk_error(m))
    def upload(self,m,v,i):return self.lib.cicvk_upload_material(m,matverts(v),len(v),indices(i),len(i))
    def texture(self,m,t):return self.lib.cicvk_upload_texture(m,(C.c_uint8*len(t)).from_buffer_copy(t),len(t))
    def read(self,m,w,h):
        out=(C.c_uint8*(w*h*4))();depth=(C.c_float*(w*h))()
        self.ok(m,self.lib.cicvk_read(m,out,len(out),depth,len(depth)))
        return bytes(out),list(depth)
    def ranges(self,m,r):
        rr=(Range*len(r))(*(Range(*a) for a in r))
        return self.lib.cicvk_draw_ranges(m,0x101620ff,rr,len(rr))
    def test_resident_texture_ranges_uv_and_lighting_oracle(self):
        w,h=64,48;m=self.context(w,h)
        self.ok(m,self.upload(m,MESH,INDEX))
        self.assertEqual(self.ranges(m,[(0,6),(6,6)]),-1) # no texture
        self.assertEqual(self.lib.cicvk_upload(m,vertices([]),0,indices([]),0),-1)
        self.ok(m,self.texture(m,TEX))
        self.ok(m,self.ranges(m,[(0,6),(6,6)]));rgba,depth=self.read(m,w,h)
        # Pixel-center oracle: axis-aligned, constant-depth quads, nearest top-down UV,
        # two normal directions give exactly full and ambient-only lighting.
        n=0
        for y in range(h):
            for x in range(w):
                px=2*(x+.5)/w-1;py=1-2*(y+.5)/h;k=y*w+x
                if -.75<py<.75 and -.875<px<.875:
                    left=px<0;u=(px+(.875 if left else 0))/.875;v=(.75-py)/1.5
                    t=4*(int(v>=.5)*2+int(u>=.5));color=TEX[t:t+4]
                    expected=bytes([round(c*(1 if left else .2)) for c in color[:3]]+[color[3]])
                    self.assertEqual(rgba[k*4:k*4+4],expected);self.assertAlmostEqual(depth[k],.5,places=6);n+=1
                else:
                    self.assertEqual(rgba[k*4:k*4+4],BG);self.assertEqual(depth[k],1.0)
        self.assertGreater(n,1900)
        # Bad second range, malformed late UV, and short texture cannot change frame/mesh/texture.
        self.assertEqual(self.ranges(m,[(0,6),(12,3)]),-1);self.assertEqual(self.read(m,w,h),(rgba,depth))
        bad=MESH.copy();bad[-1]=(*bad[-1][:6],float("nan"),*bad[-1][7:])
        self.assertEqual(self.upload(m,bad,INDEX),-1)
        self.assertEqual(self.texture(m,TEX[:-1]),-1)
        self.ok(m,self.ranges(m,[(6,6),(0,6)]));self.assertEqual(self.read(m,w,h),(rgba,depth))
        # Subset and texture replacement reuse the resources; texture upload alone
        # doesn't change last rendered frame. New color and alpha are observable.
        t=bytes([50,100,150,200]*4);self.ok(m,self.texture(m,t));self.assertEqual(self.read(m,w,h),(rgba,depth))
        self.ok(m,self.ranges(m,[(0,6)]));r,d=self.read(m,w,h)
        self.assertEqual(r[(h//2*w+w//4)*4:(h//2*w+w//4)*4+4],t[:4])
        self.assertEqual(r[(h//2*w+3*w//4)*4:(h//2*w+3*w//4)*4+4],BG)
        self.ok(m,self.ranges(m,[]));self.assertEqual(self.read(m,w,h),(BG*w*h,[1.0]*w*h))
        # UV clamp beyond [0,1] is intentional; near quad draws first, far quad fails depth.
        near=[(*a[:2],.2,*a[3:6],-2,3,*a[8:]) for a in quad(-.75,.75,-1)]
        far=[(*a[:2],.8,*a[3:6],2,-3,*a[8:]) for a in quad(-.75,.75,-1)]
        self.ok(m,self.upload(m,near+far,INDEX));self.ok(m,self.texture(m,TEX))
        self.ok(m,self.ranges(m,[(0,6),(6,6)]));r,d=self.read(m,w,h);k=h//2*w+w//2
        self.assertEqual(r[4*k:4*k+4],TEX[8:12]);self.assertAlmostEqual(d[k],.2,places=6)
    def test_cli_material_format_ranges_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);mesh=d/"scene";tex=d/"tex";one=d/"one.ppm";two=d/"two.ppm";bad=d/"bad.ppm"
            mesh.write_bytes(raw_mesh(MESH,INDEX));tex.write_bytes(texture_file(TEX))
            env=dict(os.environ)
            layer=os.environ.get("NIRAL_TEST_VULKAN_VALIDATION")=="1"
            if layer:env.update(VK_INSTANCE_LAYERS="VK_LAYER_KHRONOS_validation",VK_LOADER_DEBUG="layer",VK_LAYER_ENABLES="VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT")
            args=[self.exe,"--allow-software","--texture",tex]
            q=proc(*args,"--draw-range",0,6,"--draw-range",6,6,"--repeat",3,mesh,one,64,48,env=env)
            self.assertEqual(q.returncode,0,q.stderr);r=json.loads(q.stdout)
            self.assertTrue(r["material"]);self.assertEqual(r["draws"],3);self.assertEqual(r["indexed_draw_commands_per_frame"],2)
            if layer:
                self.assertIn('Insert instance layer "VK_LAYER_KHRONOS_validation"',q.stderr)
                self.assertFalse(any(s in q.stdout+q.stderr for s in ("VUID-","SYNC-HAZARD","Validation Error","Validation Warning")),q.stdout+q.stderr)
            proc(*args,mesh,two,64,48,check=True);self.assertEqual(one.read_bytes(),two.read_bytes())
            q=proc(*args,"--draw-range",0,6,"--draw-range",11,3,mesh,bad,64,48);self.assertEqual(q.returncode,2);self.assertFalse(bad.exists())
            tex.write_bytes(texture_file(TEX)+b"x")
            q=proc(*args,mesh,bad,64,48);self.assertEqual(q.returncode,2);self.assertIn("texture dimensions/file length",q.stderr);self.assertFalse(bad.exists())
            tex.write_bytes(texture_file(TEX));mesh.write_bytes(b"CICMESH1"+raw_mesh(MESH,INDEX)[8:])
            q=proc(*args,mesh,bad,64,48);self.assertEqual(q.returncode,2);self.assertIn("CICMAT01 header",q.stderr);self.assertFalse(bad.exists())
