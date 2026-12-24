"""Verified row guard, fast path selection, and ordered checked fallback."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "niral.py"


@unittest.skipUnless(
    platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"},
    "native checked buffers require Linux x86-64",
)
class CheckedRows(unittest.TestCase):
    def test_paired_counter_and_offset_and_partly_valid_span(self):
        # >=0 checks can prove a safe range with a separate element counter.
        # A span that is too large or starts before the buffer must fall back
        # and preserve any print/write statements before the failing access.
        source = """@1(iiii)i{
 $4:=0;
 ~$1<=$2{
  !100+$1;
  $4=$4+x8($0,$3,x7($0,$3)+1);
  $1=$1+1;$3=$3+8;
 }
 ^$4;
}
@0()i{
 $0:=x0(16);$1:=x11(1);$2:=x2($1,0);x4($1);
 ?$2==97{!@1($0,0,1,0);}
 ?$2==98{!@1($0,0,2,0);}
 ?$2==99{!@1($0,0,1,-1);}
 ?$2==100{!@1(0,3,2,0);}
 ?$2==101{!@1(0,2,2,0);}
 x4($0);^0;
}
"""
        expected = (
            ("a", 0, "100\n101\n2\n", ""),
            ("b", 70, "100\n101\n102\n", "Niral trap: buffer access out of bounds\n"),
            ("c", 70, "100\n", "Niral trap: buffer access out of bounds\n"),
            ("d", 0, "0\n", ""),
            ("e", 70, "102\n", "Niral trap: invalid buffer handle\n"),
        )
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "test.nr"
            p.write_text(source, encoding="utf-8")
            for compiler_flags in ([], ["--no-hoist-buffer-ranges"], ["-O", "0"]):
                with self.subTest(flags=compiler_flags):
                    cmd = [sys.executable, str(CLI)]
                    exe = Path(temp) / "test"
                    subprocess.run([*cmd, "build", p, "-o", exe, *compiler_flags], check=True, capture_output=True)
                    stats = json.loads(subprocess.check_output([*cmd, "opt-report", p, *compiler_flags], text=True))
                    self.assertEqual(bool(stats["counts"].get("proved_buffer_range_loops")), not compiler_flags)
                    for arg, status, out, err in expected:
                        got = subprocess.run([str(exe), arg], capture_output=True, text=True, timeout=5)
                        self.assertEqual((got.returncode, got.stdout, got.stderr), (status, out, err))
