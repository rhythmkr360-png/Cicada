"""Check proof, fallback, and original read/write ordering for fixed-size record maps."""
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
OOB = "Niral trap: buffer access out of bounds\n"
HANDLE = "Niral trap: invalid buffer handle\n"


@unittest.skipUnless(platform.system()=="Linux" and platform.machine().lower() in ("amd64","x86_64"),
                     "requires the native Linux x64 buffer runtime")
class IndexedRecordMaps(unittest.TestCase):
    def compare(self, source, cases, *, accepts=True, check_modes=True):
        with tempfile.TemporaryDirectory() as temp:
            td=Path(temp); src=td/"map.nr"; src.write_text(source)
            exe=td/"test"; args=td/"controls.bin"
            def cli(*argv):
                p=subprocess.run([sys.executable,ROOT/"niral.py",*argv],capture_output=True,text=True,timeout=25)
                self.assertEqual(p.returncode,0,p.stderr)
                return p.stdout
            self.assertNotIn("checked_indexed_record_loops",json.loads(cli("opt-report",src))["counts"])
            counts=json.loads(cli("opt-report",src,"--prove-indexed-records"))["counts"]
            self.assertEqual(counts.get("checked_indexed_record_loops",0)>0,accepts)
            if not check_modes:return
            modes=[("-O","3","--prove-indexed-records"),("-O","3","--prove-indexed-records","--no-register-arithmetic"),("-O","3"),("-O","0"),("--no-hoist-buffer-ranges",),("--no-register-arithmetic",)]
            if shutil.which("cc"):modes.append(("--backend","c"))
            for mode in modes:
                cli("build",src,"-o",exe,*mode)
                for values,wanted in cases:
                    with self.subTest(values=values,mode=mode):
                        args.write_bytes(struct.pack("<"+"q"*len(values),*values))
                        q=subprocess.run([exe,args],capture_output=True,text=True,timeout=4)
                        self.assertEqual((q.returncode,q.stdout,q.stderr),wanted)

    def test_unaligned_two_buffers_or_alias_observe_every_write(self):
        source="""@1(iiiii)i{
 ~$2<$3{$5:=$2*24;
   x8($0,$5+3,x7($0,$5+3)+$4);
   x8($1,$5+3,x7($0,$5+3)*2);
   x17($1,$5+12,d(x7($0,$5+3))/-2.0);
   $2=$2+1;}!$2;^0;}
@0()i{$0:=x5(x11(1));$1:=x0(96);$2:=x0(96);$3:=$2;
 ?x7($0,24)!=0{$3=$1;}
 @1($1,$3,x7($0,0),x7($0,8),x7($0,16));
 !x7($1,3);!x7($2,3);!x7($1,27);!x7($2,27);!x16($1,12);!x16($2,12);^0;}"""
        self.compare(source,[
            ((0,4,9,0),(0,"4\n9\n18\n9\n18\n0\n-4.5\n","")),
            ((0,4,9,1),(0,"4\n18\n0\n18\n0\n-9\n0\n","")),
            ((1,4,-4,0),(0,"4\n0\n0\n-4\n-8\n0\n0\n","")),
            ((2,1,7,1),(0,"2\n0\n0\n0\n0\n0\n0\n","")),
            ((-1,1,9,0),(70,"",OOB)),
            ((0,5,9,0),(70,"",OOB)),
        ])

    def test_short_guard_preserves_skips_and_terminal_effects(self):
        source="""@9()i{x14(23);^0;}
@1(iiiii)i{~$2<$3{$5:=24*$2;
 ?$4==1{@9();} ?$4==2{x3($0,$5+7,251);x3($1,$5+8,252);}
 $2=$2+1;}!$2;^0;}
@0()i{$0:=x5(x11(1));$1:=x0(24);$2:=x0(24);
 ?x7($0,24)==1{$2=0;}
 @1($1,$2,x7($0,0),x7($0,8),x7($0,16));!x2($1,7);^0;}"""
        self.compare(source,[
            ((0,1,2,0),(0,"1\n251\n","")),
            ((4,2,2,1),(0,"4\n0\n","")),
            ((0,2,0,1),(0,"2\n0\n","")),
            ((-1,0,0,1),(0,"0\n0\n","")),
            ((0,1,1,1),(23,"","")),
            ((0,1,2,1),(70,"",HANDLE)),
            ((0,2,2,0),(70,"",OOB)),
            (((1<<63)-2,(1<<63)-1,0,1),(0,str((1<<63)-1)+"\n0\n","")),
        ])

    def test_bad_byte_and_trap_precedence(self):
        source="""@0()i{$0:=x5(x11(1));$1:=x0(16);$2:=0;$3:=x7($0,0);$4:=x7($0,8);
 ~$2<$3{$5:=$2*8;x3($1,$5,x2($1,$5+1)+$4);
 $2=$2+1;}!$2;^0;}"""
        self.compare(source,[
            ((2,1),(0,"2\n","")),
            ((2,256),(70,"","Niral trap: byte out of range\n")),
            ((3,256),(70,"","Niral trap: byte out of range\n")), # earlier than late OOB
            ((3,1),(70,"",OOB)),
        ])

    def test_unsupported_mutation_mixed_cursor_and_calls_do_not_prove(self):
        for snippet in ("x13($0,24);","$3=$3+1;","$1=$1+1;","x2($0,$3+$2);","!$1;"):
            source=("@0()i{$0:=x0(24);$1:=0;$2:=x10();~$1<$2{$3:=$1*8;"
                    "x2($0,$3);"+snippet+"x2($0,$3+2);$1=$1+1;}^0;}")
            with self.subTest(snippet=snippet):
                self.compare(source,[],accepts=False,check_modes=False)
