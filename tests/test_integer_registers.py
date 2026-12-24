"""Differential tests for scheduling pure i64 trees into x64 registers."""
import json
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "niral.py"


@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine().lower() in ("x86_64", "amd64"),
                     "normal native Linux x64 runtime required")
class IntegerRegisterTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = Path(td.name)
        self.src = self.d / "main.nr"

    def run_code(self, source, level="3", backend="native", *, status=0):
        self.src.write_text(source, encoding="utf-8")
        p = subprocess.run([sys.executable, str(CLI), "run", str(self.src), "-O", level, "--backend", backend],
                           capture_output=True, text=True, timeout=15)
        self.assertEqual(p.returncode, status, p.stdout + p.stderr)
        return p.stdout, p.stderr

    def opt_report(self):
        p = subprocess.run([sys.executable, str(CLI), "opt-report", str(self.src), "-O", "3"],
                           capture_output=True, text=True, check=True, timeout=10)
        return json.loads(p.stdout)["counts"]

    def equal_reference(self, source, *, status=0):
        expected = self.run_code(source, "0", status=status)
        self.assertEqual(self.run_code(source, "2", status=status), expected)
        self.assertEqual(self.run_code(source, "3", status=status), expected)
        if shutil.which("cc"):
            self.assertEqual(self.run_code(source, backend="c", status=status), expected)
        return expected

    def test_deep_noncommutative_tree_and_scratch_exhaustion(self):
        term = "$10"
        for i in reversed(range(1, 10)):
            term = "$0-($" + str(i) + "-(" + term + "))"
        source = (
            "@1(iiiiiiiiiii)i{" +
            f"^({term})-($0*9223372036854775807+(-($1*256)));" +
            "} @0()i{$0:=x10();!@1($0,-1,3,4,-5,6,7,8,9,-10,11);^0;}"
        )
        self.equal_reference(source)
        report = self.opt_report()
        for key in ("scheduled_integer_expressions", "integer_scratch_subtrees", "integer_tree_spills"):
            self.assertGreater(report.get(key, 0), 0, key)

    def test_wraps_assignments_register_compare_and_spilled_words(self):
        source = """@1(i)i{
 $1:=x10();$2:=-9223372036854775808;$3:=9223372036854775807;
 $4:=8192;$5:=-8191;$6:=127;$7:=-128;$8:=1234567890123456789;
 $9:=0;
 ~$9<$0{
  $1=$1+($1*256)-$7;
  $2=$2-($6+$2*$4);$3=$3-($8+($2*8));
  $4=$4+2;$5=$5-2;
  $6=$6+$8;$7=$7-$8;$8=$8+$8;
  ?$2<$1{$3=$3+3;}?($6==0||$2>=$1)&&$5!=0{$6=$6-2;}
  $9=$9+1;
 }
 ^$1+$2+$3+$4+$5+$6+$7+$8;
}
@0()i{!@1(0);!@1(17);!@1(120);^0;}"""
        self.equal_reference(source)
        report = self.opt_report()
        for key in ("direct_integer_assignments", "direct_integer_branches"):
            self.assertGreater(report.get(key, 0), 0, key)

    def test_random_pure_trees_and_effectful_operands(self):
        rng = random.Random(870331)
        values = ("$0", "$1", "$2", "$3", "-9223372036854775808", "-2147483649",
                  "-129", "-128", "0", "127", "128", "65536", "4294967296", "9223372036854775807")

        def tree(depth):
            if not depth or rng.random() < 0.25:
                return rng.choice(values)
            if rng.random() < 0.18:
                return f"-({tree(depth - 1)})"
            return f"({tree(depth - 1)}){rng.choice('+-*')}({tree(depth - 1)})"

        body = "".join(f"!({tree(5)});" for _ in range(75))
        source = (
            "@1(i)i{!$0;^$0;}"
            "@2(iiii)i{" + body + "^0;}"
            "@0()i{$0:=x10();@2($0,-1,$0*42,-$0);"
            "!(@1(2)+@1(3))-(@1(4)*@1(5));^0;}"
        )
        stdout, _ = self.equal_reference(source)
        self.assertTrue(stdout.endswith("2\n3\n4\n5\n-15\n"))
        self.assertEqual(self.equal_reference("@1(i)i{!$0;^$0;} @0()i{!(@1(7)+1/0)-@1(8);^0;}", status=70),
                         ("7\n", "Niral trap: division by zero\n"))

    def test_branchless_signed_minmax_matches_full_domain(self):
        import struct
        rng = random.Random(5529)
        limits = [-(1<<63),-(1<<31),-1,0,1,(1<<31)-1,(1<<63)-1]
        pairs = [(a,b) for a in limits for b in limits]
        pairs += [(rng.randint(-(1<<63),(1<<63)-1),
                   rng.randint(-(1<<63),(1<<63)-1)) for _ in range(200)]
        data = self.d/"pairs.bin"
        data.write_bytes(b"".join(struct.pack("<qq",a,b) for a,b in pairs))
        source = """@0()i{
 $0:=x11(1);$1:=x5($0);x4($0);$2:=0;
 ~$2<x1($1){
  $3:=x7($1,$2);$4:=x7($1,$2+8);
  $5:=$3;?$4<$5{$5=$4;}!$5;
  $5=$3;?$5<=$4{$5=$4;}!$5;
  $5=$3;?$5>$4{$5=$4;}!$5;
  $5=$3;?$4>=$5{$5=$4;}!$5;
  $5=$3;?$5<0{$5=0;}!$5;
  $5=$4;?$5>4294967296{$5=4294967296;}!$5;
  $2=$2+16;
 }
 x4($1);^0;
}"""
        self.src.write_text(source)
        expected = "".join(f"{v}\n" for a,b in pairs for v in
                           (min(a,b),max(a,b),min(a,b),max(a,b),max(a,0),min(b,4294967296)))
        for flags in (["-O","0"],["-O","3"],["-O","3","--no-register-arithmetic"],
                      ["-O","3","--backend","c"]):
            executable = self.d/"minmax"
            subprocess.run([sys.executable,CLI,"build",self.src,"-o",executable,*flags],
                           check=True,capture_output=True,timeout=20)
            got = subprocess.run([executable,data],check=True,capture_output=True,text=True,timeout=5)
            self.assertEqual(got.stdout,expected)
        self.assertGreaterEqual(self.opt_report().get("integer_conditional_selects",0),6)

    def test_select_does_not_speculate_trapping_or_effectful_rhs(self):
        src = """@1(i)i{!$0;^$0;}
@0()i{
 $0:=x10();$1:=0;
 ?$0<0{$1=1/0;}?$0<0{$1=@1(7);}
 ?$0<0{$1=x7(0,0);} !$1;^0;
}"""
        self.assertEqual(self.equal_reference(src),("0\n",""))
        self.assertEqual(self.opt_report().get("integer_conditional_selects",0),0)

    def test_combined_sign_tests_full_width_and_short_circuit(self):
        import struct
        vals=[-(1<<63),-1,0,1,(1<<63)-1]
        from itertools import product
        triples=list(product(vals,repeat=3))
        data=self.d/"signs.bin"
        data.write_bytes(b"".join(struct.pack("<qqq",*row) for row in triples))
        # Exercise positive/negative targets, reversed operand order,
        # zero (including equality at zero), nested condition and OR.
        src="""@0()i{
 $0:=x11(1);$1:=x5($0);x4($0);$2:=0;
 ~$2<x1($1){
  $3:=x7($1,$2);$4:=x7($1,$2+8);$5:=x7($1,$2+16);
  ?$3>=0&&0<=$4&&$5>=0{!1;}:{!0;}
  ?$3<0||0>$4||$5<0{!1;}:{!0;}
  ?!($3>=0&&$4>=0&&$5>=0){!1;}:{!0;}
  $2=$2+24;
 }
 x4($1);^0;
}"""
        self.src.write_text(src)
        expected="".join(f"{v}\n" for a,b,c in triples for v in
                         (int(min(a,b,c)>=0),int(min(a,b,c)<0),int(min(a,b,c)<0)))
        for flags in (["-O","0"],["-O","3"],["-O","3","--no-register-arithmetic"],["-O","3","--backend","c"]):
            exe=self.d/"signs"
            subprocess.run([sys.executable,CLI,"build",self.src,"-o",exe,*flags],capture_output=True,check=True,timeout=20)
            self.assertEqual(subprocess.check_output([exe,data],text=True,timeout=5),expected)
        self.assertGreaterEqual(self.opt_report().get("combined_sign_branches",0),3)
        # Neither this potentially trapping RHS nor an effectful call
        # may be evaluated on the skipped branch.
        src="""@1()i{!7;^1;}
@0()i{$0:=x10();?$0<0&&x7(0,0)>=0&&@1()>=0{!99;}
 ?$0>=0||x7(0,0)<0||@1()<0{!42;}^0;}"""
        self.assertEqual(self.equal_reference(src),("42\n",""))
        self.assertEqual(self.opt_report().get("combined_sign_branches",0),0)


if __name__ == "__main__":
    unittest.main()
