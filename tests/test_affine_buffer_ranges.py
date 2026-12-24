"""Full-record range proofs must agree with checked byte/word operations."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "niral.py"
OOB = "buffer access out of bounds"
BAD_HANDLE = "invalid buffer handle"
BAD_BYTE = "byte out of range"


@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine().lower() in ("amd64", "x86_64"),
                     "requires the native Linux x64 buffer runtime")
class AffineBufferRanges(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.src = self.dir / "check.nr"

    def cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), *map(str, args)], check=True,
                              capture_output=True, text=True, timeout=20).stdout

    def check(self, source, cases, expected_accesses, register_base=False):
        self.src.write_text(source, encoding="utf-8")
        for mode, flags in (("fast", []), ("no-proof", ["--no-hoist-buffer-ranges"]), ("O0", ["-O", "0"])):
            exe = self.dir / mode
            self.cli("build", self.src, "-o", exe, *flags)
            counts = json.loads(self.cli("opt-report", self.src, *flags))["counts"]
            # Constant function arguments can generate multiple specialized
            # functions, each with its own loop body and access sites.
            loops = counts.get("proved_buffer_range_loops", 0)
            self.assertEqual(loops > 0, mode == "fast")
            self.assertEqual(counts.get("proved_buffer_range_accesses", 0),
                             expected_accesses * loops)
            self.assertEqual(counts.get("register_buffer_bases", 0), loops if register_base else 0)
            for arg, output, trap in cases:
                with self.subTest(mode=mode, arg=arg):
                    p = subprocess.run([str(exe), arg], capture_output=True, text=True, timeout=5)
                    self.assertEqual((p.returncode, p.stdout, p.stderr),
                                     (70 if trap else 0, output, "Niral trap: " + trap + "\n" if trap else ""))

    def test_rgba_stride_unguarded_prefix_partial_records_and_wraparound(self):
        # The aligned and unaligned whole-record cases must both run. A
        # nonmultiple end can succeed or fail: only the original executes
        # the partial record, so its leading side effects stay visible.
        src = """@1(iiii)i{
 ~$1<$2{!$1;!x3($0,$1,$3);!x3($0,1+$1,x2($0,$1)+10);
         !x3($0,$1+3,x2($0,$1+1)+10);$1=$1+4;}
 ^$1;}
@0()i{$0:=x0(9);$1:=x2(x11(1),0);
 ?$1==97{!@1($0,1,9,7);}
 ?$1==98{!@1($0,1,10,7);}
 ?$1==99{!@1($0,1,8,7);}
 ?$1==100{!@1($0,7,8,7);}
 ?$1==101{!@1(0,2,2,7);}
 ?$1==102{!@1(0,0,4,7);}
 ?$1==103{!@1($0,-1,3,7);}
 ?$1==104{!@1($0,0,4,256);}
 ?$1==105{!@1($0,9223372036854775806,9223372036854775807,1);}
 ?$1==106{!@1($0,9,10,256);}
 ^0;}"""
        two = "1\n7\n17\n27\n5\n7\n17\n27\n"
        self.check(src, [
            ("a", two + "9\n", None), ("b", two + "9\n", OOB), ("c", two + "9\n", None),
            ("d", "7\n7\n17\n", OOB), ("e", "2\n", None), ("f", "0\n", BAD_HANDLE),
            ("g", "-1\n", OOB), ("h", "0\n", BAD_BYTE), ("i", "9223372036854775806\n", OOB),
            ("j", "9\n", OOB),
        ], 5)

    def test_separate_inclusive_counter_float_word_and_byte_members(self):
        # Byte, integer word, and float word members share a 16-byte record.
        # The word is unaligned relative to the record and (when start=1)
        # to the allocation. get_f64/set_f64 must keep raw IEEE data.
        src = """@1(iiii)i{
 ~$1<=$2{!$1;!x17($0,$3+1,-1.5);!x16($0,1+$3);!x7($0,$3+1);
         !x8($0,$3+8,31);!x3($0,$3+15,10);!x2($0,$3+8);
         $3=$3+16;$1=$1+1;}
 ^$3;}
@0()i{$0:=x0(33);$1:=x2(x11(1),0);
 ?$1==97{!@1($0,10,11,1);}
 ?$1==98{!@1($0,10,12,1);}
 ?$1==99{!@1(0,2,1,7);}
 ?$1==100{!@1($0,0,9223372036854775807,9223372036854775807);}
 ?$1==101{!@1($0,-1,1,9223372036854775807);}
 ^0;}"""
        body = "\n0\n-1.5\n-4613937818241073152\n31\n10\n31\n"
        two = "10" + body + "11" + body
        self.check(src, [("a", two + "33\n", None), ("b", two + "12\n", OOB), ("c", "7\n", None),
                         ("d", "0\n", OOB), ("e", "-1\n", OOB)], 6)

    def test_nested_stores_once_and_skipped_invalid_handle(self):
        # When no access is reached a failed speculative probe cannot trap.
        # Where reached, a nested store must run exactly once before the outer.
        src = """@1(iii)i{
 $3:=0;
 ~$3<$1{!$3;?$2!=0{
  !x3($0,$3+1,1+x3($0,$3+2,1+x2($0,$3+2)));
  !x2($0,$3+2);!x3($0,$3+3,260);
 }$3=$3+4;}
 ^$3;}
@0()i{$0:=x0(8);$1:=x2(x11(1),0);
 ?$1==97{!@1($0,4,1);}
 ?$1==98{!@1(0,4,0);}
 ?$1==99{!@1(0,4,1);}
 ^0;}"""
        self.check(src, [("a", "0\n2\n1\n", BAD_BYTE), ("b", "0\n4\n", None),
                         ("c", "0\n", BAD_HANDLE)], 5)

    def test_call_free_fast_loop_keeps_base_across_nested_writes(self):
        src = """@1(iiii)i{
 $4:=0;
 ~$4<$1{
  x3($0,$4+3,x3($0,$4+2,1+x2($0,$4+2))+1);
  x17($0,$4+4,-1.5);
  x7($0,$4+4);
  x3($0,$4+15,$3);
  $4=$4+16;
 }
 ^x2($0,2)+x2($0,3)+x2($0,15);}
@0()i{$0:=x0(32);$1:=x2(x11(1),0);
 ?$1==97{!@1($0,32,0,7);}
 ?$1==98{!@1($0,33,0,7);}
 ?$1==99{!@1($0,16,0,256);}
 ^0;}"""
        self.check(src, [("a", "10\n", None), ("b", "", OOB), ("c", "", BAD_BYTE)],
                   6, register_base=True)

    def test_ineligible_offsets_widths_and_loop_mutations(self):
        # Negative, dynamic, crossing a record, aliasing a different base,
        # and a mutation before the final induction step are all unsafe to
        # accept under the full-record proof. Retain checked element access.
        cases = [
            (4, "!x2($0,$1-1);"), (4, "!x2($0,$1+$2);"), (4, "!x2($0,$1+4);"),
            (8, "!x7($0,$1+1);"), (4, "!x2($0,$1);!x2($0,$2+1);"),
            (4, "!x2($0,$1+1);$1=$1+$2;"),
            (4, "!x2($0,$1+1);x13($0,10);"), (3, "!x2($0,$1+2);"),
        ]
        for step, body in cases:
            with self.subTest(body=body, step=step):
                self.src.write_text("@0()i{$0:=x0(64);$1:=x10()-1;$2:=x10();~$1<32{"
                                    + body + f"$1=$1+{step};" + "}^0;}", encoding="utf-8")
                counts = json.loads(self.cli("opt-report", self.src))["counts"]
                self.assertNotIn("proved_buffer_range_loops", counts)
