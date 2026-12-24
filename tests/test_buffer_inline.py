"""Differential checks for native inlined checked-buffer operations."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "niral.py"
LIB = ROOT / "stdlib" / "buffers.nr"
ON_NATIVE_LINUX = platform.system() == "Linux" and platform.machine().lower() in ("x86_64", "amd64")


@unittest.skipUnless(ON_NATIVE_LINUX, "normal native Linux x64 runtime required")
class InlineCheckedBufferTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.src = self.path / "program.nr"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *map(str, args)], check=True,
            capture_output=True, text=True, timeout=20,
        ).stdout

    def build(self, source, *, levels=("0", "2", "3"), with_stdlib=False, c_reference=True):
        self.src.write_text(source, encoding="utf-8")
        choices = [(n, "native", n) for n in levels]
        if c_reference and shutil.which("cc"):
            choices.append(("c", "c", "3"))
        result = {}
        for tag, backend, opt in choices:
            path = self.path / ("program-" + tag)
            library = ["--lib", LIB] if with_stdlib else []
            self.cli("build", self.src, "-o", path, "-O", opt, "--backend", backend, *library)
            result[tag] = path
        return result

    def compare(self, executables, args=(), *, stdout="", stderr="", status=0):
        for label, executable in executables.items():
            with self.subTest(backend=label, argv=args):
                # The native program needs glibc, not Python or a toolchain.
                p = subprocess.run(
                    [str(executable), *args], env={**os.environ, "PATH": "", "CC": "missing"},
                    capture_output=True, text=True, timeout=5,
                )
                self.assertEqual((p.returncode, p.stdout, p.stderr), (status, stdout, stderr))

    def test_word_bytes_float_payload_and_library_helpers(self):
        src = """@0()i{
 $0:=x0(17);!x1($0);!x3($0,0,255);!x3($0,16,128);!x2($0,0);!x2($0,16);
 !x8($0,1,-9223372036854775808);!x7($0,1);
 !x8($0,9,9221120237041090626);!x17($0,1,x16($0,9));!x7($0,1);
 x8($0,9,-9223372036854775808);!x17($0,1,x16($0,9));!x7($0,1);
 x8($0,9,1);!x17($0,1,x16($0,9));!x7($0,1);
 x8($0,9,9223372036854775807);!x7($0,9);x4($0);
 $1:=@1000(3);!@1001($1);!@1003($1,0,-42);!@1002($1,0);
 !@1012($1,2,1.5);!@1011($1,2);x4($1);!x10();^0;
}"""
        expected = (
            "17\n255\n128\n255\n128\n"
            "-9223372036854775808\n-9223372036854775808\n"
            "9221120237041090626\n0\n9221120237041090626\n"
            "0\n-9223372036854775808\n0\n1\n9223372036854775807\n"
            "3\n-42\n-42\n0\n1.5\n2\n"
        )
        paths = self.build(src, levels=("0", "1", "2", "3", "s"), with_stdlib=True)
        self.compare(paths, ("unused",), stdout=expected)
        for level in ("0", "2", "3", "s"):
            stats = json.loads(self.cli("opt-report", self.src, "-O", level, "--lib", LIB))["counts"]
            self.assertEqual(stats.get("inlined_checked_buffer_accesses", 0) > 0, level == "3")

    def test_handle_table_end_and_released_entries(self):
        # Allocate and release the earlier handles to exercise the last legal
        # table index without retaining lots of live heap buffers.
        src = """@0()i{
 $0:=x11(1);$1:=x2($0,0);x4($0);
 $2:=1;~$2<65535{$3:=x0(1);x4($3);$2=$2+1;}
 $4:=x0(8);!$4;!x8($4,0,-1);!x7($4,0);x4($4);
 ?$1==97{^x1(65537);}
 ?$1==98{^x7($4,0);}
 ?$1==99{^x7(2,0);}
 ^0;
}"""
        paths = self.build(src)
        prefix = "65536\n-1\n-1\n"
        self.compare(paths, ("ok",), stdout=prefix)
        for mode in ("a", "b", "c"):
            self.compare(paths, (mode,), stdout=prefix, status=70, stderr="Niral trap: invalid buffer handle\n")

    def test_boundary_checks_and_fault_precedence(self):
        actions = {
            "a": ("x1(0)", "invalid buffer handle"),
            "b": ("x3(-1,-1,256)", "invalid buffer handle"),
            "c": ("x2($3,0)", "invalid buffer handle"),
            "d": ("x3($3,0,255)", "invalid buffer handle"),
            "e": ("x7($3,0)", "invalid buffer handle"),
            "f": ("x8($3,0,1)", "invalid buffer handle"),
            "g": ("i(x16($3,0))", "invalid buffer handle"),
            "h": ("x17($3,0,1.0)", "invalid buffer handle"),
            "i": ("x2($1,-1)", "buffer access out of bounds"),
            "j": ("x3($1,8,256)", "buffer access out of bounds"),
            "k": ("x3($1,7,256)", "byte out of range"),
            "l": ("x3($1,7,-1)", "byte out of range"),
            "m": ("x7($2,0)", "buffer access out of bounds"),
            "n": ("x7($1,1)", "buffer access out of bounds"),
            "o": ("x8($1,9223372036854775807,1)", "buffer access out of bounds"),
            "p": ("i(x16($1,-9223372036854775808))", "buffer access out of bounds"),
            "q": ("x17($1,1,1.0)", "buffer access out of bounds"),
        }
        src = (
            "@0()i{$0:=x2(x11(1),0);$1:=x0(8);$2:=x0(7);$3:=x0(8);x4($3);"
            + "".join(f"?$0=={ord(k)}{{^{action};}}" for k, (action, _) in actions.items())
            + "^0;}"
        )
        paths = self.build(src)
        for mode, (_, msg) in actions.items():
            self.compare(paths, (mode,), status=70, stderr=f"Niral trap: {msg}\n")

    def test_arguments_once_and_left_to_right_even_on_trap(self):
        src = """@1(i)i{!101;^$0;}
@2(i)i{!202;!x3($0,0,17);^1;}
@3(i)i{!303;^x2($0,0)+1;}
@4(i)i{!404;x4($0);^1;}
@5(i)i{!505;^x7(0,$0);}
@0()i{
 $0:=x2(x11(1),0);$1:=x0(9);
 ?$0==97{!x8(@1($1),@2($1),@3($1));!x7($1,1);^0;}
 ?$0==98{!x8(@1($1),@4($1),@1(42));^0;}
 ?$0==99{!x8(@1($1),@5(0),@1(42));^0;}
 ^0;
}"""
        paths = self.build(src)
        self.compare(paths, ("a",), stdout="101\n202\n17\n303\n18\n18\n")
        self.compare(paths, ("b",), stdout="101\n404\n101\n", status=70, stderr="Niral trap: invalid buffer handle\n")
        self.compare(paths, ("c",), stdout="101\n505\n", status=70, stderr="Niral trap: invalid buffer handle\n")


if __name__ == "__main__":
    unittest.main()
