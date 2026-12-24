"""Compile both Cicada graphics stages and rasterize a native Geometry3D mesh."""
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

from test_graphics_scene import oracle

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "vulkan_mesh_scene", ROOT / "examples" / "vulkan-mesh" / "render.py")
SCENE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCENE)


@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine().lower() in
                     ("x86_64", "amd64"), "native Linux x64 graphics")
class VulkanMeshSceneTests(unittest.TestCase):
    def test_native_geometry_to_wire_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            mesh = pathlib.Path(tmp) / "box.mesh"
            SCENE.prepare_mesh(mesh)
            data = mesh.read_bytes()
            self.assertEqual(data[:8], b"CICMESH1")
            self.assertEqual(struct.unpack_from("<II", data, 8), (24, 36))
            self.assertEqual(len(data), 16+24*24+36*4)
            self.assertEqual(set(struct.unpack_from("<36I", data, 16+24*24)), set(range(24)))

    def assert_scene(self, precision):
        if not all(shutil.which(t) for t in ("glslangValidator", "spirv-val")):
            self.skipTest("optional Vulkan shader tools missing")
        cc = shlex.split(os.environ.get("CC", "cc"))
        if not cc or not shutil.which(cc[0]):
            self.skipTest("C compiler unavailable for Vulkan bridge")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            probe = tmp / "probe.c"
            probe.write_text("#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,\"vkCreateInstance\");}")
            p = subprocess.run([*cc, str(probe),
                *shlex.split(os.environ.get("NIRAL_VULKAN_LIB", "-lvulkan")),
                "-o", str(tmp / "probe")], capture_output=True)
            if p.returncode:
                self.skipTest("Vulkan C headers or loader unavailable")
            runner, mesh = SCENE.build_scene(tmp, precision)
            listed = subprocess.run([str(runner), "--list"], capture_output=True, text=True)
            if listed.returncode and ("vkCreateInstance" in listed.stderr or
                                      "vkEnumeratePhysicalDevices" in listed.stderr):
                self.skipTest("Vulkan loader or ICD cannot enumerate adapters")
            self.assertEqual(listed.returncode, 0, listed.stderr)
            devices = json.loads(listed.stdout)
            if not any(d["eligible"] for d in devices):
                self.skipTest("No compatible adapter for Vulkan graphics")
            image = tmp / "box.ppm"
            p = subprocess.run([str(runner), "--allow-software", "--repeat", "3",
                str(mesh), str(image), "192", "144"], capture_output=True,
                text=True, check=True)
            self.assertNotIn("Validation Error", p.stderr)
            receipt = json.loads(p.stdout)
            self.assertEqual(receipt["shader_float64_enabled"], precision == "f64")
            self.assertFalse(receipt["shader_int64_enabled"])
            self.assertEqual(receipt["draws"], 3)
            header = b"P6\n192 144\n255\n"
            raw = image.read_bytes()
            self.assertTrue(raw.startswith(header))
            pixels = raw[len(header):]
            self.assertEqual(len(pixels), 192*144*3)
            checked = 0
            for y in range(144):
                for x in range(192):
                    expect = oracle(x,y)
                    if expect is None:
                        continue
                    i = (y*192+x)*3
                    actual = int.from_bytes(pixels[i:i+3], "big")
                    self.assertEqual(actual, expect, f"pixel {x},{y}")
                    checked += 1
            self.assertGreater(checked, 26000)

    def test_compiled_native_scene_f32_with_vulkan_pixel_oracle(self):
        self.assert_scene("f32")

    def test_compiled_native_scene_f64_with_vulkan_pixel_oracle(self):
        self.assert_scene("f64")


if __name__ == "__main__":
    unittest.main()
