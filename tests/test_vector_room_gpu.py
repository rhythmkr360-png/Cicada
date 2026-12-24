"""Value-vector and scalar room shaders run through the same Vulkan backend."""
import importlib.util
import json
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
SPEC=importlib.util.spec_from_file_location("room",ROOT/"examples/gpu-reflective-room/render.py")
ROOM=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(ROOM)
VECTOR=ROOT/"benchmarks"/"reflective-room"/"room-vector.cicada"


@unittest.skipUnless(sys.platform.startswith("linux") and
                     platform.machine().lower() in ("x86_64","amd64"),
                     "native Linux x64 Vulkan")
class VectorRoomGPU(unittest.TestCase):
    @unittest.skipUnless(all(shutil.which(t) for t in ("glslangValidator","spirv-val")),
                         "optional shader tools missing")
    def test_compiled_vector_shader_matches_scalar(self):
        cc=shlex.split(os.environ.get("CC","cc"))
        if not cc or not shutil.which(cc[0]):self.skipTest("C compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            tmp=pathlib.Path(tmp);probe=tmp/"probe.c"
            probe.write_text("#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,\"vkCreateInstance\");}")
            if subprocess.run([*cc,str(probe),*shlex.split(os.environ.get("NIRAL_VULKAN_LIB","-lvulkan")),
                               "-o",str(tmp/"probe")],capture_output=True).returncode:
                self.skipTest("Vulkan headers/loader unavailable")
            scene=tmp/"room.f32";scene.write_bytes(struct.pack("<14f",*ROOM.SPHERES))
            for precision in ("f32","f64"):
                with self.subTest(precision=precision):
                    images=[]
                    for name,src in (("scalar",ROOM.SHADER),("vector",VECTOR)):
                        runner=tmp/(name+precision)
                        subprocess.run([sys.executable,str(ROOT/"gpu"/"build_image_runner.py"),
                                        str(src),"pixel","--precision",precision,
                                        "--scene-count","14","-o",str(runner)],check=True,cwd=ROOT)
                        listed=subprocess.run([str(runner),"--list"],capture_output=True,text=True)
                        if listed.returncode and ("vkCreateInstance" in listed.stderr or
                                                  "vkEnumeratePhysicalDevices" in listed.stderr):
                            self.skipTest("Vulkan loader/ICD cannot enumerate adapters")
                        self.assertEqual(listed.returncode,0,listed.stderr)
                        if not any(d["eligible"] for d in json.loads(listed.stdout)):
                            if precision=="f64":break
                            self.skipTest("No suitable image adapter")
                        out=tmp/(name+precision+".rgba")
                        r=ROOM.IO.dispatch(runner,scene,out,97,61,True,repeat=2)
                        self.assertNotIn("Validation Error",r.stderr)
                        raw=out.read_bytes();self.assertEqual(len(raw),97*61*4)
                        images.append(raw)
                    if len(images)==2:self.assertEqual(images[0],images[1])


if __name__=="__main__":
    unittest.main()
