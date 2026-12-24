"""Independent recurrence oracle for proved, parallel integer reductions."""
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
MASK = (1 << 64) - 1

def signed(n):
    return ((n+(1<<63)) & MASK) - (1<<63)

@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine().lower() in ("amd64","x86_64"),
                     "requires native Linux checked buffers")
class AffineReductions(unittest.TestCase):
    def check(self, src, data, cases, *, minimum=1, excluded=False):
        with tempfile.TemporaryDirectory() as d:
            td=Path(d); nr=td/"test.nr"; inp=td/"buffer.bin"; exe=td/"run"
            nr.write_text(src); inp.write_bytes(data)
            def cli(*args):
                p=subprocess.run([sys.executable,ROOT/"niral.py",*args],capture_output=True,text=True,timeout=30)
                self.assertEqual(p.returncode,0,p.stderr); return p.stdout
            count=json.loads(cli("opt-report",nr))["counts"].get("proved_affine_reductions",0)
            if excluded:self.assertEqual(count,0)
            else:self.assertGreaterEqual(count,minimum)
            modes=[("-O","3"),("-O","0"),("--no-hoist-buffer-ranges",)]
            if shutil.which("cc"):modes.append(("--backend","c"))
            for mode in modes:
                cli("build",nr,"-o",exe,*mode)
                for args,expected in cases:
                    with self.subTest(mode=mode,args=args):
                        p=subprocess.run([exe,inp,*args],capture_output=True,text=True,timeout=6)
                        self.assertEqual((p.returncode,p.stdout,p.stderr),expected)

    def test_wrapping_lanes_strides_seeds_and_all_tail_sizes(self):
        rng=random.Random(771213)
        data=bytes(rng.randrange(256) for _ in range(1025))
        # (scale, subtract, scalar width, record stride, member offset)
        specs=[(1,False,8,8,0),(1,True,1,2,1),(-1,True,8,16,3),
               (31,False,8,8,0),(7,True,1,4,2),(-37,False,1,16,15),
               (4294967297,False,8,16,8),(-(1<<63),True,8,16,7),
               (65536,True,1,4,2),(-2147483649,False,8,8,0)]
        f=[]; calls=[]; expected=[]
        seed=-674345121687654321
        for n,(k,sub,width,step,disp) in enumerate(specs,1):
            op='-' if sub else '+'
            kexpr='('+str(k)+')'
            read=f"x{7 if width==8 else 2}($0,$3+{disp})" if disp else f"x{7 if width==8 else 2}($0,$3)"
            # Cover both commutative spellings, width/offset/step choices and
            # positive, negative or full-width factors.
            term=f"{kexpr}*$4" if n%2 else f"$4*{kexpr}"
            update=f"{read}+{term}" if not sub and n%3==0 else f"{term}{op}{read}"
            f.append(f"@{n}(iiiii)i{{~$1<$2{{$4={update};$3=$3+{step};$1=$1+1;}}^$4;}}")
            calls.append(f"!@{n}($0,0,$1,1,{seed});")
        src="".join(f)+"@0()i{$0:=x5(x11(1));$1:=0;~$1<34{"+"".join(calls)+"$1=$1+1;}^0;}"
        for count in range(34):
            for k,sub,width,step,disp in specs:
                a=seed
                for i in range(count):
                    start=1+i*step+disp
                    value=int.from_bytes(data[start:start+width],"little")
                    a=signed(k*a + (-value if sub else value))
                expected.append(str(a))
        self.check(src,data,[([], (0,"\n".join(expected)+"\n",""))], minimum=8)

    def test_single_offset_unaligned_inclusive_and_bad_handle(self):
        # Returns both live induction and reduction; a short tail must not
        # overread. The invalid last record must take the checked fallback.
        src="""@1(iiii)i{~$1<$2{$3=$3*3-x7($0,$1);$1=$1+8;}!$1;!$3;^0;}
@2(iiiii)i{~$1<=$2{$4=-7*$4+x2($0,$3+1);$1=$1+1;$3=$3+2;}!$1;!$3;!$4;^0;}
@0()i{$0:=x5(x11(1));$1:=x2(x11(2),0);
 ?$1==97{@1($0,1,41,19);}
 ?$1==98{@1($0,1,42,19);}
 ?$1==99{@1(0,7,7,19);}
 ?$1==100{@1(0,7,15,19);}
 ?$1==101{@2($0,3,8,2,17);}
 ^0;}"""
        data=bytes(range(41)); a=19
        for i in range(1,41,8):a=signed(a*3-int.from_bytes(data[i:i+8],"little"))
        v=17
        for i in range(6):v=signed(-7*v+data[3+2*i])
        self.check(src,data,[
            (["a"],(0,f"41\n{a}\n","")),
            (["b"],(70,"","Niral trap: buffer access out of bounds\n")),
            (["c"],(0,"7\n19\n","")), (["d"],(70,"","Niral trap: invalid buffer handle\n")),
            (["e"],(0,f"9\n14\n{v}\n",""))])

    def test_effectful_operands_and_intermediate_observer_are_not_regrouped(self):
        # A write followed by a read, and a print of the intermediate state,
        # are observable. Neither loop can be regrouped into four lanes.
        src="""@0()i{$0:=x5(x11(1));$1:=0;$2:=0;
 ~$1<8{$2=$2*3+x3($0,$1,1+x2($0,$1));$1=$1+1;}
 !$2;$1=0;$2=0;
 ~$1<5{$2=$2*3+x2($0,$1);!$2;$1=$1+1;}
 ^0;}"""
        self.check(src,bytes(8),[([], (0,"3280\n1\n4\n13\n40\n121\n",""))],excluded=True)
