"""Checked straight-line read groups must not change program behavior."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "niral.py"


@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine().lower() in ("amd64", "x86_64"),
                     "normal Linux x64 buffer runtime required")
class SharedCheckedReads(unittest.TestCase):
    def check(self, src, inputs, grouped=True, spans=False):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            f, exe = d/"test.nr", d/"test"
            f.write_text(src)
            for mode, flags in (
                ("normal", []), ("reference", ["-O", "0"]),
                ("no-ranges", ["--no-hoist-buffer-ranges"]),
                ("no-inline", ["--no-inline-buffers"]),
            ):
                def cli(*args):
                    return subprocess.run([sys.executable, CLI, *args, *flags],
                                          capture_output=True, check=True, text=True, timeout=20).stdout
                stats = json.loads(cli("opt-report", f))["counts"]
                self.assertEqual(stats.get("shared_buffer_read_groups", 0) > 0,
                                 mode == "normal" and grouped, mode)
                self.assertEqual(stats.get("shared_buffer_read_spans", 0) > 0,
                                 mode == "normal" and spans, mode)
                cli("build", f, "-o", exe)
                for value, expected in inputs.items():
                    p = subprocess.run([exe, value], capture_output=True, text=True, timeout=5)
                    self.assertEqual((p.returncode, p.stdout, p.stderr), expected, (mode,value))

    def test_word_and_mixed_groups(self):
        src = """@1(ii)i{
 $2:=x7($0,$1);$3:=x7($0,$1+8);$4:=x7($0,$1+1);
 ^$2+$3+$4;
}
@2(ii)i{
 $2:=x2($0,$1);$3:=x7($0,$1+1);$4:=x2($0,$1+8);
 ^$2+$3+$4;
}
@0()i{
 $0:=x0(16);x3($0,0,1);x3($0,1,2);x3($0,8,3);
 $1:=x2(x11(1),0);
 ?$1==97{!@1($0,0);!@2($0,0);}
 ?$1==98{!@1($0,-1);}
 ?$1==99{!@2($0,8);}
 ?$1==100{!@2(0,-1);}
 ?$1==101{!@1(x0(7),0);}
 ^0;
}"""
        word2 = (3 << 56) | 2
        bad_access = (70, "", "Niral trap: buffer access out of bounds\n")
        self.check(src, {
            "a": (0, f"{513+3+word2}\n{1+word2+3}\n", ""),
            "b": bad_access, "c": bad_access, "d": (70, "", "Niral trap: invalid buffer handle\n"),
            "e": bad_access,
        })

    def test_mutation_and_print_are_barriers(self):
        src = """@0()i{
 $0:=x0(24);$1:=x0(24);x8($0,0,10);x8($1,0,20);
 $2:=x7($0,0);!$2;
 $3:=x7($0,0);
 $0=$1;
 $4:=x7($0,0);
 x8($0,0,30);
 $5:=x7($0,0);
 !$3+$4+$5;
 ^0;
}"""
        self.check(src, {"a": (0,"10\n60\n","")}, grouped=False)

    def test_adjacent_words_guard_whole_span(self):
        # The 24-byte read starts at unaligned offsets as well. Exercise
        # exact-fit, a failure only on the last word, short allocation,
        # negative offsets, wrapping additions, invalid and freed handles.
        src = """@1(ii)i{
 $2:=x7($0,$1);$3:=x7($0,$1+8);$4:=x7($0,$1+16);
 ^$2+$3+$4;
}
@0()i{
 $0:=x0(25);x3($0,1,1);x3($0,9,2);x3($0,17,3);
 $1:=x2(x11(1),0);
 ?$1==97{!@1($0,1);}
 ?$1==98{!@1($0,2);}
 ?$1==99{!@1(x0(7),0);}
 ?$1==100{!@1($0,-8);}
 ?$1==101{!@1($0,9223372036854775807);}
 ?$1==102{!@1(0,-8);}
 ?$1==103{x4($0);!@1($0,0);}
 ^0;
}"""
        bounds = (70,"","Niral trap: buffer access out of bounds\n")
        invalid = (70,"","Niral trap: invalid buffer handle\n")
        self.check(src, {"a":(0,"6\n",""),"b":bounds,"c":bounds,
                         "d":bounds,"e":bounds,"f":invalid,"g":invalid},spans=True)

    def test_offset_mutation_is_not_a_span(self):
        src = """@1(ii)i{
 $1=x7($0,$1);$2:=x7($0,$1+8);$3:=x7($0,$1+16);
 ^$1+$2+$3;
}
@0()i{
 $0:=x0(32);x8($0,0,8);x8($0,16,7);x8($0,24,9);
 !@1($0,0);^0;
}"""
        self.check(src,{"a":(0,"24\n","")},grouped=False)

    def test_variable_base_and_repeated_records(self):
        src = """@1(iii)i{
 $3:=x7($0,$1);$4:=x7($0,$1+8);$5:=x7($0,$1+16);
 $6:=x7($0,$2);$7:=x7($0,$2+8);$8:=x7($0,$2+16);
 ?$3==$8{^0;}^$3+$4+$5+$6+$7+$8;
}
@0()i{
 $0:=x0(48);x8($0,0,1);x8($0,8,2);x8($0,16,3);
 x8($0,24,4);x8($0,32,5);x8($0,40,6);
 $1:=x2(x11(1),0)-97;$2:=x2(x11(2),0)-97;
 !@1($0,$1,$2);x4($0);^0;
}"""
        # Both offsets are read at runtime from argv.
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.nr";p.write_text(src)
            for flags in ([],["-O","0"],["--no-hoist-buffer-ranges"]):
                stats=json.loads(subprocess.check_output([sys.executable,CLI,"opt-report",p,*flags]))["counts"]
                self.assertEqual(stats.get("shared_buffer_read_spans",0)==2, not flags)
                exe=Path(d)/"test"
                subprocess.check_call([sys.executable,CLI,"build",p,"-o",exe,*flags])
                for a,b,expected in (("a","y",(0,"21\n","")),("y","y",(0,"30\n","")),
                                     ("a","z",(70,"","Niral trap: buffer access out of bounds\n")),
                                     ("A","a",(70,"","Niral trap: buffer access out of bounds\n"))):
                    r=subprocess.run([exe,a,b],capture_output=True,text=True,timeout=5)
                    self.assertEqual((r.returncode,r.stdout,r.stderr),expected)
