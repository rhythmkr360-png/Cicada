"""Independent Vulkan compute-image host checks, optional SDK/driver."""
import ctypes as C
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest

from test_vulkan_mesh import ROOT,CC,LD,proc,compile_shader,spv_words
sys.path.insert(0,str(ROOT/"gpu"))
from build_image_runner import embed,inspect_spirv

COMPUTE="""#version 450
layout(local_size_x=64,local_size_y=1,local_size_z=1) in;
layout(set=0,binding=0,std430) readonly buffer Scene {float values[];};
layout(set=0,binding=1,std430) writeonly buffer Destination {uint pixels[];};
layout(push_constant) uniform Job {uint width,height,scene_count,base;} job;
void main(){
 uint total=job.width*job.height;
 if(job.scene_count!=2||job.base>=total||gl_GlobalInvocationID.x>=total-job.base)return;
 uint i=job.base+gl_GlobalInvocationID.x,x=i%job.width,y=i/job.width;
 pixels[i]=(x&255)|((y&255)<<8)|(uint(values[0])<<16)|(uint(values[1])<<24);
}
"""
ZERO=COMPUTE.replace("scene_count!=2","scene_count!=0").replace("uint(values[0])","75u").replace("uint(values[1])","255u")
def expected(w,h,b,a):
    # Full byte-wise oracle. Build distinct rows efficiently even for >4M pixels.
    row0=bytes(c for x in range(w) for c in (x&255,0,b,a))
    rows=[]
    for y in range(min(256,h)):
        row=bytearray(row0);row[1::4]=bytes([y])*w;rows.append(bytes(row))
    return b"".join(rows[y%256] for y in range(h))

class ComputeABI(unittest.TestCase):
    def test_shader_interface_fails_closed(self):
        if not all(shutil.which(t) for t in ("glslangValidator","spirv-val")):
            self.skipTest("optional Vulkan shader tools unavailable")
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);good=compile_shader(d,"good.comp",COMPUTE)
            self.assertEqual(inspect_spirv(good.read_bytes())[1:],(0,0))
            out=d/"preserve";out.write_bytes(b"previous")
            for source,message in [
                (COMPUTE.replace("local_size_x=64","local_size_x=32"),"local size 64x1x1"),
                (COMPUTE.replace("binding=1","binding=2"),"bindings 0 and 1"),
                (COMPUTE.replace("readonly buffer Scene","buffer Scene"),"readonly float32"),
                (COMPUTE.replace("float values[]","uint values[]"),"readonly float32"),
                (COMPUTE.replace("uint width,height,scene_count,base","uint width;layout(offset=8) uint height,scene_count,base"),"offsets 0,4,8,12"),
                (COMPUTE.replace("writeonly buffer Destination","buffer Destination"),"writeonly uint32"),
            ]:
                wrong=compile_shader(d,"wrong.comp",source)
                with self.assertRaisesRegex(ValueError,message):embed(wrong.read_bytes(),2,out)
            self.assertEqual(out.read_bytes(),b"previous")
            with self.assertRaisesRegex(ValueError,"scene-count"):
                embed(good.read_bytes(),1_048_577,out)
            with self.assertRaisesRegex(ValueError,"SPIR-V length"):
                embed(good.read_bytes()[:-1],2,out)

class Config(C.Structure):
    _fields_=[("pixel_capacity",C.c_uint32),("scene_count",C.c_uint32),("device_index",C.c_int),
        ("allow_software",C.c_int),("shader_int64",C.c_int),("shader_float64",C.c_int)]

@unittest.skipUnless(sys.platform.startswith("linux"),"Linux Vulkan host")
class ComputeImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(shutil.which(t) for t in ("glslangValidator","spirv-val",CC[0])):
            raise unittest.SkipTest("optional Vulkan shader/compiler tools unavailable")
        t=tempfile.TemporaryDirectory();cls.addClassCleanup(t.cleanup);cls.d=Path(t.name)
        probe=cls.d/"probe.c";probe.write_text('#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,"vkCreateInstance");}')
        if proc(*CC,probe,*LD,"-o",cls.d/"probe").returncode:
            raise unittest.SkipTest("optional Vulkan C headers/loader unavailable")
        cls.spv=compile_shader(cls.d,"image.comp",COMPUTE);cls.zero=compile_shader(cls.d,"zero.comp",ZERO)
        cls.exe=cls.d/"renderer";embed(cls.spv.read_bytes(),2,cls.exe)
        cls.zero_exe=cls.d/"zero-render";embed(cls.zero.read_bytes(),0,cls.zero_exe)
        q=proc(cls.exe,"--list")
        if q.returncode:
            if "vkCreateInstance" in q.stderr or "vkEnumeratePhysicalDevices" in q.stderr:
                raise unittest.SkipTest("Vulkan loader/ICD could not enumerate adapters")
            raise AssertionError(q.stderr)
        cls.devices=json.loads(q.stdout)
        if not any(d["eligible"] for d in cls.devices):raise unittest.SkipTest("no eligible compute-image adapter")
        library=cls.d/"image.so"
        proc(*CC,"-O2","-std=c11","-Wall","-Wextra","-Werror","-shared","-fPIC",ROOT/"gpu/image_vulkan.c",*LD,"-o",library,check=True)
        cls.lib=C.CDLL(str(library))
        cls.lib.cicimage_create.argtypes=[C.POINTER(Config),C.POINTER(C.c_uint32),C.c_size_t,C.c_char_p]
        cls.lib.cicimage_create.restype=C.c_void_p
        cls.lib.cicimage_upload.argtypes=[C.c_void_p,C.POINTER(C.c_float),C.c_uint32]
        cls.lib.cicimage_dispatch.argtypes=[C.c_void_p,C.c_uint32,C.c_uint32,C.POINTER(C.c_uint32)]
        cls.lib.cicimage_read.argtypes=[C.c_void_p,C.POINTER(C.c_uint8),C.c_size_t]
        cls.lib.cicimage_error.argtypes=[C.c_void_p];cls.lib.cicimage_error.restype=C.c_char_p
        cls.lib.cicimage_destroy.argtypes=[C.c_void_p];cls.lib.cicimage_destroy.restype=None
    def context(self,capacity,n=2):
        cfg=Config(capacity,n,-1,1,0,0);err=C.create_string_buffer(256);spv=spv_words(self.spv if n else self.zero)
        m=self.lib.cicimage_create(C.byref(cfg),spv,C.sizeof(spv),err)
        self.assertTrue(m,err.value);self.addCleanup(self.lib.cicimage_destroy,m);return m
    def ok(self,m,r):self.assertEqual(r,0,self.lib.cicimage_error(m))
    def upload(self,m,s):return self.lib.cicimage_upload(m,(C.c_float*len(s))(*s),len(s))
    def render(self,m,w,h,b,a):
        calls=C.c_uint32(0);self.ok(m,self.lib.cicimage_dispatch(m,w,h,C.byref(calls)))
        self.assertGreaterEqual(calls.value,1)
        p=(C.c_uint8*(w*h*4))();self.ok(m,self.lib.cicimage_read(m,p,len(p)))
        self.assertEqual(bytes(p),expected(w,h,b,a))
    def test_reusable_scene_and_image_size_validation_atomicity(self):
        m=self.context(4096)
        self.assertEqual(self.lib.cicimage_read(m,None,0),-1)
        self.assertEqual(self.lib.cicimage_dispatch(m,1,1,None),-1)
        self.ok(m,self.upload(m,[33.,255.]))
        for w,h in [(1,1),(63,1),(64,1),(65,1),(127,2),(13,71),(64,64)]:
            self.render(m,w,h,33,255)
        # Mutation rejected before changing previous upload/frame.
        for s in [(42,),[1.,float("inf")],[float("nan"),42.]]:
            self.assertEqual(self.upload(m,s),-1)
        for w,h in [(0,1),(1,0),(16385,1),(4097,1),(65,64),(0xffffffff,0xffffffff)]:
            self.assertEqual(self.lib.cicimage_dispatch(m,w,h,None),-1)
        p=(C.c_uint8*(64*64*4))();self.ok(m,self.lib.cicimage_read(m,p,len(p)))
        self.assertEqual(bytes(p),expected(64,64,33,255))
        self.assertEqual(self.lib.cicimage_read(m,p,len(p)-1),-1)
        self.render(m,73,17,33,255)
        self.ok(m,self.upload(m,[222.,99.]))
        self.render(m,71,13,222,99)
        # Separate empty-scene context does not mutate original.
        zero=self.context(17,0);self.ok(zero,self.lib.cicimage_upload(zero,None,0));self.render(zero,17,1,75,255)
        self.render(m,32,32,222,99)
    def test_file_bounds_and_hardware_policy(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);src=d/"scene";dst=d/"frame";other=d/"bad"
            src.write_bytes(struct.pack("<2f",17.,128.));original=src.read_bytes()
            q=proc(self.exe,"--allow-software","--repeat",3,src,dst,17,23,check=True)
            r=json.loads(q.stdout);self.assertEqual(r["frames"],3);self.assertEqual(r["scene_count"],2)
            self.assertEqual(r["vk_dispatch_commands_per_frame"],1);self.assertEqual(dst.read_bytes(),expected(17,23,17,128))
            self.assertEqual(src.read_bytes(),original)
            q=proc(self.exe,"--allow-software",src,dst,17,23);self.assertEqual(q.returncode,2);self.assertIn("never overwrite",q.stderr)
            if not any(x["hardware_class"] and x["eligible"] for x in self.devices):
                q=proc(self.exe,src,other,17,23);self.assertEqual(q.returncode,2)
                self.assertIn("no eligible hardware-class",q.stderr);self.assertFalse(other.exists())
            for raw,msg in [(original[:-1],"byte length"),(original+b"x","byte length"),(struct.pack("<2f",17,float("nan")),"finite")]:
                src.write_bytes(raw);q=proc(self.exe,"--allow-software",src,other,17,23)
                self.assertEqual(q.returncode,2);self.assertIn(msg,q.stderr);self.assertFalse(other.exists())
            src.write_bytes(original)
            for args in [("--allow-software",src,other,0,4),("--allow-software",src,other,16384,16384),
                         ("--allow-software","--device",99999,src,other,4,4),("--allow-software","--repeat",0,src,other,4,4)]:
                q=proc(self.exe,*args);self.assertEqual(q.returncode,2);self.assertFalse(other.exists())
            src.write_bytes(b"");proc(self.zero_exe,"--allow-software",src,other,17,23,check=True)
            self.assertEqual(other.read_bytes(),expected(17,23,75,255))
    def test_cross_portable_dispatch_limit_exact_output_and_validation(self):
        # 65,535*64 + at least one pixel; guard tail after second dispatch.
        w,h=4097,1024
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);src=d/"scene";dst=d/"frame"
            src.write_bytes(struct.pack("<2f",13.,249.))
            env=dict(os.environ)
            layer=os.environ.get("NIRAL_TEST_VULKAN_VALIDATION")=="1"
            if layer:env.update(VK_INSTANCE_LAYERS="VK_LAYER_KHRONOS_validation",VK_LOADER_DEBUG="layer",VK_LAYER_ENABLES="VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT")
            q=proc(self.exe,"--allow-software","--repeat",2,src,dst,w,h,env=env)
            self.assertEqual(q.returncode,0,q.stderr)
            self.assertGreaterEqual(json.loads(q.stdout)["vk_dispatch_commands_per_frame"],2)
            self.assertEqual(dst.read_bytes(),expected(w,h,13,249))
            if layer:
                self.assertIn('Insert instance layer "VK_LAYER_KHRONOS_validation"',q.stderr)
                self.assertFalse(any(t in q.stdout+q.stderr for t in ("VUID-","SYNC-HAZARD","Validation Error","Validation Warning")),q.stdout+q.stderr)
