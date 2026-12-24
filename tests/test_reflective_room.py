"""Reflective-room scene: actual Vulkan profile and matched C++ native check."""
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


@unittest.skipUnless(sys.platform.startswith("linux") and
                     platform.machine().lower() in ("x86_64","amd64"),
                     "native Linux x64 scene")
class ReflectiveRoomTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("g++"),"C++ comparison compiler missing")
    def test_native_matches_cpp_every_rgb_pixel(self):
        r=subprocess.check_output([sys.executable,str(ROOT/"benchmarks/reflective-room/verify.py"),
                                   "--verify-only"],cwd=ROOT,text=True)
        report=json.loads(r)
        self.assertTrue(report["identical_rgb"])
        self.assertEqual(report["pixel_count"],64000)
        self.assertEqual(report["rgb_sha256"],"0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87")

    @unittest.skipUnless(all(shutil.which(t) for t in ("glslangValidator","spirv-val")),
                         "optional Vulkan shader tools missing")
    def test_reflective_room_compute_precision(self):
        cc=shlex.split(os.environ.get("CC","cc"))
        if not cc or not shutil.which(cc[0]):self.skipTest("C compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            tmp=pathlib.Path(tmp);probe=tmp/"probe.c"
            probe.write_text("#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,\"vkCreateInstance\");}")
            if subprocess.run([*cc,str(probe),*shlex.split(os.environ.get("NIRAL_VULKAN_LIB","-lvulkan")),
                               "-o",str(tmp/"probe")],capture_output=True).returncode:
                self.skipTest("Vulkan headers/loader unavailable")
            scene=tmp/"room.f32";scene.write_bytes(struct.pack("<14f",*ROOM.SPHERES))
            images=[]
            for precision in ("f32","f64"):
                directory=tmp/precision;directory.mkdir()
                runner=ROOM.build_runner(directory,precision)
                listed=subprocess.run([str(runner),"--list"],capture_output=True,text=True)
                if listed.returncode and ("vkCreateInstance" in listed.stderr or
                                          "vkEnumeratePhysicalDevices" in listed.stderr):
                    self.skipTest("Vulkan loader/ICD cannot enumerate adapters")
                self.assertEqual(listed.returncode,0,listed.stderr)
                if not any(d["eligible"] for d in json.loads(listed.stdout)):
                    if precision=="f64":continue
                    self.skipTest("No suitable image adapter")
                raw=directory/"room.rgba"
                r=ROOM.IO.dispatch(runner,scene,raw,97,61,True,repeat=2)
                self.assertNotIn("Validation Error",r.stderr)
                receipt=json.loads(r.stdout);self.assertEqual(receipt["scene_count"],14)
                rgba=raw.read_bytes()
                self.assertEqual(len(rgba),97*61*4)
                self.assertEqual(set(rgba[3::4]),{255})
                self.assertGreater(len(set(rgba[::4])),50)
                self.assertGreater(max(rgba[::4]),250)
                self.assertLess(min(rgba[::4]),140)
                images.append(rgba)
            if len(images)==2:
                a,b=images
                close=sum(max(abs(a[i+k]-b[i+k]) for k in range(3))<=2
                          for i in range(0,len(a),4))
                self.assertGreater(close,0.98*97*61)


if __name__=="__main__":
    unittest.main()
