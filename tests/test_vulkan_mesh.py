"""Offscreen Vulkan graphics resources; optional build/driver dependencies."""
import ctypes as C
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"gpu"))
from build_mesh_runner import build,shader
VERTEX="""#version 450
layout(location=0) in vec3 pos;
layout(location=1) in vec3 color;
layout(location=0) out vec3 varying_color;
void main(){gl_Position=vec4(pos,1.0);varying_color=color;}
"""
FRAGMENT="""#version 450
layout(location=0) in vec3 varying_color;
layout(location=0) out vec4 out_color;
void main(){out_color=vec4(varying_color,1.0);}
"""
PERSPECTIVE=VERTEX.replace("vec4(pos,1.0)","vec4(pos.xy,pos.z*0.5-0.25,pos.z)")
CC=shlex.split(os.environ.get("CC","cc"))
LD=shlex.split(os.environ.get("NIRAL_VULKAN_LIB","-lvulkan"))
def proc(*args,**kw):return subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=90,**kw)
def compile_shader(directory,name,source):
    p=directory/name;p.write_text(source);spv=p.with_suffix(p.suffix+".spv")
    proc("glslangValidator","-V","--target-env","vulkan1.1",p,"-o",spv,check=True)
    return spv
def raw_mesh(vertices,indices):
    return (b"CICMESH1"+struct.pack("<II",len(vertices),len(indices))+
        b"".join(struct.pack("<6f",*v) for v in vertices)+struct.pack(f"<{len(indices)}I",*indices))

class ShaderABI(unittest.TestCase):
    def setUp(self):
        if not all(shutil.which(x) for x in ("glslangValidator","spirv-val")):
            self.skipTest("optional Vulkan offline compiler/tools missing")
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def test_exact_stages_and_fail_closed_builder(self):
        v=compile_shader(self.d,"good.vert",VERTEX);f=compile_shader(self.d,"good.frag",FRAGMENT)
        self.assertFalse(shader(v,"vertex")[2]);self.assertFalse(shader(f,"fragment")[3])
        out=self.d/"preserve";out.write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError,"single vertex"):
            build(f,v,out)
        with self.assertRaisesRegex(ValueError,"must not overwrite"):
            build(v,f,v)
        wrong=compile_shader(self.d,"wrong.frag",FRAGMENT.replace("location=0) in","location=2) in"))
        with self.assertRaisesRegex(ValueError,"interface must match"):
            build(v,wrong,out)
        resource=compile_shader(self.d,"resource.frag",FRAGMENT.replace("void main()", "layout(set=0,binding=0) uniform X {float alpha;} u;\nvoid main()").replace("1.0);}","u.alpha);}"))
        with self.assertRaisesRegex(ValueError,"resources/descriptors"):
            build(v,resource,out)
        bad=self.d/"bad.spv";bad.write_bytes(v.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError,"byte length"):
            build(bad,f,out)
        self.assertEqual(out.read_bytes(),b"previous")

class Config(C.Structure):
    _fields_=[("width",C.c_uint32),("height",C.c_uint32),("vertex_capacity",C.c_uint32),("index_capacity",C.c_uint32),
              ("device_index",C.c_int),("allow_software",C.c_int),("shader_int64",C.c_int),("shader_float64",C.c_int)]
class Vertex(C.Structure):
    _fields_=[("position",C.c_float*3),("color",C.c_float*3)]
def vertices(v):return (Vertex*len(v))(*(Vertex((C.c_float*3)(*x[:3]),(C.c_float*3)(*x[3:])) for x in v))
def indices(i):return (C.c_uint32*len(i))(*i)
def spv_words(p):
    b=p.read_bytes()
    return (C.c_uint32*(len(b)//4)).from_buffer_copy(b)
def barycentric(p,a,b,c):
    def e(a,b,p):return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
    d=e(a,b,c)
    if not d:return None
    return e(b,c,p)/d,e(c,a,p)/d,e(a,b,p)/d

@unittest.skipUnless(sys.platform.startswith("linux"),"Linux Vulkan host prototype")
class VulkanMesh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(shutil.which(x) for x in ("glslangValidator","spirv-val",CC[0])):
            raise unittest.SkipTest("optional Vulkan shader/compiler tools unavailable")
        t=tempfile.TemporaryDirectory();cls.addClassCleanup(t.cleanup);cls.d=Path(t.name)
        probe=cls.d/"probe.c";probe.write_text("#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,\"vkCreateInstance\");}")
        if proc(*CC,probe,*LD,"-o",cls.d/"probe").returncode:
            raise unittest.SkipTest("optional Vulkan C headers/loader unavailable")
        cls.v=compile_shader(cls.d,"pass.vert",VERTEX);cls.f=compile_shader(cls.d,"pass.frag",FRAGMENT)
        cls.p=compile_shader(cls.d,"persp.vert",PERSPECTIVE)
        cls.exe=cls.d/"renderer";build(cls.v,cls.f,cls.exe)
        listing=proc(cls.exe,"--list")
        if listing.returncode:
            # No Vulkan instance/ICD is a permissible optional dependency failure.
            if "vkCreateInstance" in listing.stderr or "vkEnumeratePhysicalDevices" in listing.stderr:
                raise unittest.SkipTest("Vulkan loader/ICD could not enumerate adapters")
            raise AssertionError(listing.stderr)
        cls.devices=json.loads(listing.stdout)
        if not any(d["eligible"] for d in cls.devices):
            raise unittest.SkipTest("no eligible RGBA8+D32 Vulkan graphics adapter")
        lib=cls.d/"resources.so"
        proc(*CC,"-O2","-std=c11","-Wall","-Wextra","-Werror","-shared","-fPIC",ROOT/"gpu/mesh_vulkan.c",*LD,"-o",lib,check=True)
        cls.lib=C.CDLL(str(lib))
        cls.lib.cicvk_create.argtypes=[C.POINTER(Config),C.POINTER(C.c_uint32),C.c_size_t,C.POINTER(C.c_uint32),C.c_size_t,C.c_char_p]
        cls.lib.cicvk_create.restype=C.c_void_p
        cls.lib.cicvk_upload.argtypes=[C.c_void_p,C.POINTER(Vertex),C.c_uint32,C.POINTER(C.c_uint32),C.c_uint32]
        cls.lib.cicvk_draw.argtypes=[C.c_void_p,C.c_uint32]
        cls.lib.cicvk_read.argtypes=[C.c_void_p,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(C.c_float),C.c_size_t]
        cls.lib.cicvk_error.argtypes=[C.c_void_p];cls.lib.cicvk_error.restype=C.c_char_p
        cls.lib.cicvk_destroy.argtypes=[C.c_void_p];cls.lib.cicvk_destroy.restype=None
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.tmp=Path(t.name)
    def context(self,w,h,perspective=False):
        config=Config(w,h,16,24,-1,1,0,0)
        vs=spv_words(self.p if perspective else self.v);fs=spv_words(self.f)
        err=C.create_string_buffer(256)
        m=self.lib.cicvk_create(C.byref(config),vs,C.sizeof(vs),fs,C.sizeof(fs),err)
        self.assertTrue(m,err.value);self.addCleanup(self.lib.cicvk_destroy,m)
        return m
    def succeeded(self,m,result):self.assertEqual(result,0,self.lib.cicvk_error(m))
    def upload(self,m,v,i):return self.lib.cicvk_upload(m,vertices(v),len(v),indices(i),len(i))
    def read(self,m,w,h):
        rgba=(C.c_uint8*(4*w*h))();depth=(C.c_float*(w*h))()
        self.succeeded(m,self.lib.cicvk_read(m,rgba,len(rgba),depth,len(depth)))
        return bytes(rgba),list(depth)
    def test_persistent_resources_depth_and_rejected_upload_atomicity(self):
        w,h=41,33;m=self.context(w,h)
        v=[(-.75,-.75,.75,1,0,0),(.75,-.75,.75,1,0,0),(0,.75,.75,1,0,0),
           (-.5,-.5,.125,0,1,0),(.5,-.5,.125,0,1,0),(0,.5,.125,0,1,0)]
        self.assertEqual(self.lib.cicvk_draw(m,0),-1)
        self.assertEqual(self.lib.cicvk_read(m,None,0,None,0),-1)
        self.succeeded(m,self.upload(m,v,list(range(6))))
        self.succeeded(m,self.lib.cicvk_draw(m,0x101620ff))
        rgba,depth=self.read(m,w,h);tested=0
        for y in range(h):
            for x in range(w):
                p=(2*(x+.5)/w-1,1-2*(y+.5)/h);expected=(16,22,32,255);z=1;ambiguous=False
                for j in (0,3):
                    b=barycentric(p,*[a[:2] for a in v[j:j+3]])
                    if abs(min(b))<.005:ambiguous=True
                    if min(b)>0:z=v[j][2];expected=tuple(int(t*255) for t in v[j][3:])+(255,)
                if ambiguous:continue
                k=y*w+x;self.assertEqual(tuple(rgba[4*k:4*k+4]),expected)
                self.assertAlmostEqual(depth[k],z,places=6);tested+=1
        self.assertGreater(tested,1250)
        self.assertEqual(self.lib.cicvk_read(m,None,4,None,0),-1)
        # Last index malformed and late vertex NaN: preceding valid resources survive.
        self.assertEqual(self.upload(m,v,[0,1,2,3,4,6]),-1)
        broken=v.copy();broken[-1]=(*broken[-1][:3],0,float("nan"),0)
        self.assertEqual(self.upload(m,broken,list(range(6))),-1)
        self.succeeded(m,self.lib.cicvk_draw(m,0x101620ff));self.assertEqual(self.read(m,w,h),(rgba,depth))
        # Reversed order still occludes far triangle; change winding and redraw.
        self.succeeded(m,self.upload(m,v,[5,4,3,2,1,0]))
        self.succeeded(m,self.lib.cicvk_draw(m,0x101620ff));self.assertEqual(self.read(m,w,h),(rgba,depth))
        # Empty upload clears both images without draw.
        self.succeeded(m,self.lib.cicvk_upload(m,None,0,None,0))
        self.succeeded(m,self.lib.cicvk_draw(m,0x11223344))
        self.assertEqual(self.read(m,w,h),(bytes([17,34,51,68])*w*h,[1.0]*(w*h)))
        # Independent context dimensions/storage and fresh upload in original.
        other=self.context(3,5);self.succeeded(other,self.lib.cicvk_upload(other,None,0,None,0));self.succeeded(other,self.lib.cicvk_draw(other,0x12345678))
        self.assertEqual(self.read(other,3,5),(bytes([18,52,86,120])*15,[1.0]*15))
        self.succeeded(m,self.upload(m,v,list(range(6))))
        self.succeeded(m,self.lib.cicvk_draw(m,0x101620ff));self.assertEqual(self.read(m,w,h),(rgba,depth))
    def test_hardware_frustum_clipping_and_strict_depth_ties(self):
        w,h=33,29;m=self.context(w,h)
        # Entirely outside near/far: no fragments. A partly outside side
        # triangle crosses the clip boundary. Its equal-depth duplicate
        # must not overwrite the first color.
        v=[(-1.5,-.8,.5,1,0,0),(.5,-.8,.5,1,0,0),(.5,.8,.5,1,0,0),
           (-1.5,-.8,.5,0,1,0),(.5,-.8,.5,0,1,0),(.5,.8,.5,0,1,0),
           (-1,-1,-.1,0,0,1),(1,-1,-.1,0,0,1),(0,1,-.1,0,0,1),
           (-1,-1,1.1,1,1,1),(1,-1,1.1,1,1,1),(0,1,1.1,1,1,1)]
        self.succeeded(m,self.upload(m,v,list(range(12))))
        self.succeeded(m,self.lib.cicvk_draw(m,0x101620ff))
        rgba,depth=self.read(m,w,h);tested=0;red=0
        for y in range(h):
            for x in range(w):
                p=(2*(x+.5)/w-1,1-2*(y+.5)/h);b=barycentric(p,*[a[:2] for a in v[:3]])
                if abs(min(b))<.01:continue
                inside=min(b)>0;k=y*w+x
                self.assertEqual(rgba[4*k:4*k+4],bytes([255,0,0,255] if inside else [16,22,32,255]))
                self.assertAlmostEqual(depth[k],.5 if inside else 1.0,places=6)
                tested+=1;red+=inside
        self.assertGreater(tested,900);self.assertGreater(red,200)
    def test_perspective_correct_interpolation_and_depth(self):
        w,h=45,39;m=self.context(w,h,True)
        v=[(-1.5,-1,2,1,0,0),(2,-1.6,4,0,1,0),(0,.65,1,0,0,1)]
        self.succeeded(m,self.upload(m,v,[0,1,2]))
        self.succeeded(m,self.lib.cicvk_draw(m,0x101620ff))
        rgba,depth=self.read(m,w,h);screen=[(x/z,y/z) for x,y,z,*_ in v];n=0
        for y in range(h):
            for x in range(w):
                p=(2*(x+.5)/w-1,1-2*(y+.5)/h);b=barycentric(p,*screen);k=y*w+x
                if min(b)>.01:
                    r=[b[j]/v[j][2] for j in range(3)];s=sum(r)
                    for i in range(3):self.assertLessEqual(abs(rgba[4*k+i]-round(255*r[i]/s)),1)
                    self.assertEqual(rgba[4*k+3],255)
                    z=sum(b[j]*(.5-.25/v[j][2]) for j in range(3))
                    # Rasterizer uses finite implementation-specific subpixel precision.
                    self.assertLess(abs(depth[k]-z),2e-4);n+=1
                elif min(b)<-.01:self.assertEqual(rgba[4*k:4*k+4],bytes([16,22,32,255]));self.assertEqual(depth[k],1.0)
        self.assertGreater(n,200)
    def test_cli_fixed_binary_input_and_repeat_no_overwrite(self):
        v=[(-.8,-.7,.5,0,1,0),(.8,-.7,.5,0,1,0),(0,.8,.5,0,1,0)]
        source=self.tmp/"in.mesh";source.write_bytes(raw_mesh(v,[0,1,2]));out=self.tmp/"out.ppm";out2=self.tmp/"out2.ppm"
        q=proc(self.exe,"--allow-software","--repeat",3,source,out,48,32,check=True)
        r=json.loads(q.stdout);self.assertEqual(r["draws"],3);self.assertEqual(r["indices"],3)
        self.assertIn(r["adapter"]["type"],[d["type"] for d in self.devices])
        proc(self.exe,"--allow-software",source,out2,48,32,check=True)
        self.assertEqual(out.read_bytes(),out2.read_bytes())
        h=b"P6\n48 32\n255\n";self.assertTrue(out.read_bytes().startswith(h))
        self.assertEqual(len(out.read_bytes()),len(h)+48*32*3)
        self.assertIn(bytes([0,255,0]),out.read_bytes())
        q=proc(self.exe,"--allow-software",source,out,48,32);self.assertEqual(q.returncode,2)
        self.assertIn("never overwrite",q.stderr);self.assertEqual(out.read_bytes(),out2.read_bytes())
        if not any(d["eligible"] and d["hardware_class"] for d in self.devices):
            q=proc(self.exe,source,self.tmp/"hardware.ppm",48,32);self.assertEqual(q.returncode,2)
            self.assertIn("no eligible hardware-class",q.stderr)
            self.assertFalse((self.tmp/"hardware.ppm").exists())
        y=self.tmp/"bad.ppm"
        for raw,err in [(b"bad","regular CICMESH1"),(raw_mesh(v,[0,1,2])+b"x","file length"),(raw_mesh(v,[0,1,3]),"outside vertex range"),
                (raw_mesh([(float("inf"),*v[0][1:]),*v[1:]],[0,1,2]),"invalid vertex position"),(raw_mesh(v,[0,1]),"counts")]:
            source.write_bytes(raw)
            q=proc(self.exe,"--allow-software",source,y,48,32)
            self.assertEqual(q.returncode,2);self.assertIn(err,q.stderr);self.assertFalse(y.exists())
        source.write_bytes(raw_mesh(v,[0,1,2]))
        q=proc(self.exe,"--allow-software","--device",9999,source,y,48,32)
        self.assertEqual(q.returncode,2);self.assertIn("invalid Vulkan device index",q.stderr);self.assertFalse(y.exists())
    @unittest.skipUnless(os.environ.get("NIRAL_TEST_VULKAN_VALIDATION")=="1","optional Khronos validation layer")
    def test_layer_repeated_render_and_cleanup(self):
        v=[(-.5,-.5,.5,1,0,0),(.5,-.5,.5,1,0,0),(0,.5,.5,1,0,0)]
        source=self.tmp/"mesh";source.write_bytes(raw_mesh(v,[0,1,2]))
        env={**os.environ,"VK_INSTANCE_LAYERS":"VK_LAYER_KHRONOS_validation","VK_LOADER_DEBUG":"layer"}
        for i in range(2):
            q=proc(self.exe,"--allow-software","--repeat",3,source,self.tmp/f"frame{i}",32,32,env=env)
            self.assertEqual(q.returncode,0,q.stderr)
            self.assertIn('Insert instance layer "VK_LAYER_KHRONOS_validation"',q.stderr)
            self.assertFalse(any(s in q.stdout+q.stderr for s in ("VUID-","Validation Error","Validation Warning")),q.stdout+q.stderr)
