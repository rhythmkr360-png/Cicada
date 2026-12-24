"""A proved byte span may replace its counter, never the checked fallback."""
import json
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"},
                     "requires the native Linux x64 buffer runtime")
class ByteCursor(unittest.TestCase):
    def compare(self, function, cases, *, eligible=True, recurrence=False):
        # Read input from a binary record, avoid compile-time specialization
        # and check both counters after the loop, including skipped reads.
        program = function + """
@0()i{$0:=x5(x11(1));$1:=x0(65);$2:=$1;?x7($0,40)==0{$2=0;}
 @1($2,x7($0,0),x7($0,8),x7($0,16),x7($0,24),x7($0,32));
 !x7($1,1);!x7($1,9);x4($0);x4($1);^0;}"""
        modes = [("-O","3"), ("-O","0"), ("--no-hoist-buffer-ranges",),
                 ("--no-register-arithmetic",)]
        if shutil.which("cc"):
            modes += [("--backend","c")]
        with tempfile.TemporaryDirectory() as d:
            td = Path(d)
            s = td / "test.nr"
            s.write_text(program)
            def cli(*args):
                p = subprocess.run([sys.executable, ROOT/"niral.py", *args],
                                   capture_output=True, text=True, timeout=20)
                self.assertEqual(p.returncode,0,p.stderr)
                return p
            counts = json.loads(cli("opt-report", s, "-O", "3").stdout)["counts"]
            self.assertEqual(counts.get("proved_byte_cursor_loops",0)>0, eligible)
            if recurrence:
                self.assertGreater(counts.get("proved_register_recurrences",0),0)
            for mode in modes:
                exe = td / "test"
                cli("build", s, "-o", exe, *mode)
                for values, expected in cases:
                    with self.subTest(mode=mode, values=values):
                        row = td/"args"
                        row.write_bytes(struct.pack("<6q", *values))
                        proc = subprocess.run([exe,row], capture_output=True, text=True, timeout=3)
                        outcome = (proc.returncode, proc.stdout, proc.stderr)
                        if isinstance(expected,str):
                            self.assertEqual(outcome, (70,"","Niral trap: "+expected+"\n"))
                        else:
                            self.assertEqual(outcome, (0,"".join(str(v)+"\n" for v in expected),""))

    def test_inclusive_guarded_and_fallback_exits(self):
        # Unaligned word offsets, nested checked reads/stores, dynamic
        # recurrence, post-loop counter, skipped access on an invalid handle.
        fun = """@1(iiiiii)i{$6:=15;
 ~$1<=$2{?$4!=0{x8($0,$3,x7($0,$3)+$6);}$6=$6+$5;
 $3=$3+8;$1=$1+1;}!$1;!$3;!$6;^0;}"""
        hi = (1<<63)-1
        self.compare(fun, [
            ((5,6,1,1,7,1), [7,17,29,15,22]),
            ((6,6,1,1,-3,1), [7,9,12,15,0]),
            ((7,6,hi,1,2,0), [7,hi,15,0,0]),
            ((-2,-1,1,1,7,1), [0,17,29,15,22]),
            ((hi-2,hi-1,1,1,7,1), [hi,17,29,15,22]),
            ((0,1,hi,0,7,0), [2,-9223372036854775793,29,0,0]),
            ((0,1,58,1,7,1), "buffer access out of bounds"),
            ((0,0,1,1,7,0), "invalid buffer handle"),
        ])

    def test_exclusive_offset_order_and_guarded_stride(self):
        fun = """@1(iiiiii)i{$6:=0;
 ~$1<$2+$5{?$4!=0{x8($0,$3+1,x7($0,$3+1)+1);}$6=$6+$3;
 $1=$1+1;$3=$3+16;}!$1;!$3;!$6;^0;}"""
        self.compare(fun, [
            ((4,4,0,1,2,1), [6,32,16,1,0]),
            ((4,4,0,1,0,0), [4,0,0,0,0]),
            ((4,4,31,0,1,0), [5,47,31,0,0]),
            ((3,4,56,1,1,1), "buffer access out of bounds"),
        ])

    def test_one_cursor_same_index_predicate_and_partial_tail(self):
        fun = """@1(iiiiii)i{$6:=0;
 ~$3<$2+$5{?$4!=0{$6=$6+x8($0,$3,1+x7($0,$3));}$3=$3+8;}
 !$1;!$3;!$6;^0;}"""
        self.compare(fun, [
            ((7,15,1,1,2,1), [7,17,2,1,1]),
            ((7,14,1,1,2,1), [7,17,2,1,1]), # partial last record: fallback
            ((7,1,1,1,0,0), [7,1,0,0,0]),
            ((7,65,58,1,0,1), "buffer access out of bounds"),
        ])

    def test_a_counter_read_in_the_body_is_not_removed(self):
        fun = """@1(iiiiii)i{$6:=0;
 ~$1<=$2{x8($0,$3,$1);$6=$6+$1;$1=$1+1;$3=$3+8;}
 !$1;!$3;!$6;^0;}"""
        self.compare(fun, [((4,5,1,1,2,1), [6,17,9,4,5])], eligible=False)

    def test_spilled_recurrences_and_post_loop_values(self):
        # Six simultaneous dynamic recurrences force at least one induction
        # across the normal five-register local allocation. Verify both the
        # successful path and the unpromoted partial-range fallback.
        fun = """@1(iiiiii)i{$6:=1;$7:=2;$8:=3;$9:=4;$10:=5;$11:=6;
 ~$1<=$2{?$4!=0{x8($0,$3,$6+$7+$8+$9+$10+$11);}
 $6=$6+$5;$7=$7-$5;$8=$8+$5;$9=$9-$5;$10=$10+$5;$11=$11-$5;
 $3=$3+8;$1=$1+1;}!$1;!$3;!$6;!$7;!$8;!$9;!$10;!$11;^0;}"""
        self.compare(fun, [
            ((5,6,1,1,7,1),[7,17,15,-12,17,-10,19,-8,21,21]),
            ((5,6,58,0,7,1),[7,74,15,-12,17,-10,19,-8,0,0]),
            ((5,4,1,1,7,0),[5,1,1,2,3,4,5,6,0,0]),
        ], recurrence=True)

    def test_float_word_nested_stores_and_signed_division(self):
        fun = """@1(iiiiii)i{$6:=0;$7:=23;
 ~$1<$2{
  x17($0,$3+8,x16($0,$3+8)+d($7/$5));
  x8($0,$3,i(x16($0,$3+8))+x8($0,$3,2));
  $6=$6+i(x16($0,$3+8));$7=$7+$4;$1=$1+1;$3=$3+16;
 }!$1;!$3;!$6;!$7;^0;}"""
        signed_word = lambda d: struct.unpack("<q",struct.pack("<d",d))[0]
        self.compare(fun, [
            ((5,7,1,6,3,1),[7,33,16,35,9,signed_word(7.0)]),
            ((5,7,1,6,-3,1),[7,33,-16,35,-5,signed_word(-7.0)]),
            ((5,6,1,6,0,1),"division by zero"),
            ((5,5,1,6,0,0),[5,1,0,23,0,0]),
        ])
