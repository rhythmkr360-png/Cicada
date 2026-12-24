"""Independent value-vector lowering and reflective-room regression."""
import importlib.util
import json
import math
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/"cicada.py"
HOST=sys.platform.startswith("linux") and platform.machine().lower() in ("x86_64","amd64")
OWN=("--ownership","checked")


def cli(*args,ok=True):
    q=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,timeout=90)
    if ok and q.returncode:raise AssertionError(q.stderr.decode())
    if not ok and not q.returncode:raise AssertionError(f"unexpected success: {args}")
    return q


def values(seq):
    return "v"+str(len(seq))+"("+",".join(repr(float(v)) for v in seq)+")"


class VectorIndependent(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        self.src=self.d/"a.cicada";self.packed=self.d/"a.nb";self.exe=self.d/"app"
    def programs(self,text,levels=("0","3"),c=True):
        self.src.write_text(text)
        cli("pack",self.src,*OWN,"-o",self.packed)
        # Existing packed representation is sufficient for the scalar lowering.
        from niral import Reader,Checker
        from optimizer import walk
        fs=Reader(self.packed.read_bytes()).program();Checker(fs).check()
        result=[]
        for level in levels:
            cli("build",self.src,*OWN,"-O"+level,"-o",self.exe);before=self.exe.read_bytes()
            out=subprocess.check_output([self.exe],timeout=45)
            cli("build",self.packed,*OWN,"-O"+level,"-o",self.exe)
            self.assertEqual(self.exe.read_bytes(),before)
            self.assertEqual(subprocess.check_output([self.exe],timeout=45),out)
            result.append(out.decode().splitlines())
        if c and shutil.which("cc"):
            cli("build",self.src,*OWN,"--backend","c","-O3","-o",self.exe)
            result.append(subprocess.check_output([self.exe],timeout=45).decode().splitlines())
        return result,fs
    def assert_floats(self,actual,expected):
        self.assertEqual(len(actual),len(expected))
        for j,(a,b) in enumerate(zip(actual,expected)):
            a=float(a)
            if math.isnan(b):self.assertTrue(math.isnan(a),(j,a,b))
            elif b==0.0:self.assertEqual((a,math.copysign(1.0,a)),(b,math.copysign(1.0,b)),j)
            else:self.assertTrue(math.isclose(a,b,rel_tol=2e-15,abs_tol=2e-15),(j,a,b))
    @unittest.skipUnless(HOST,"Linux x64 native execution")
    def test_vector_arithmetic_dot_cross_normalize_no_aggregate_ops(self):
        rng=random.Random(15512);body=[];expected=[]
        fields="xyzw"
        for n in (2,3,4):
            for case in range(5):
                a=[rng.randrange(-100,101)/8 for _ in range(n)]
                b=[rng.randrange(1,101)/8 for _ in range(n)]
                body.append("{a:="+values(a)+";b:="+values(b)+";")
                for name,expr,ans in [
                    ("plus","a+b",[x+y for x,y in zip(a,b)]),
                    ("minus","a-b",[x-y for x,y in zip(a,b)]),
                    ("negative","-a",[-x for x in a]),
                    ("scale","a*2.5",[x*2.5 for x in a]),
                    ("left","2.5*a",[2.5*x for x in a]),
                    ("div","a/2.5",[x/2.5 for x in a]),
                    ("prod","a*b",[x*y for x,y in zip(a,b)]),
                    ("quot","a/b",[x/y for x,y in zip(a,b)]),
                    ("unit","normalize(b)",[y/math.sqrt(sum(z*z for z in b)) for y in b]),
                ]:
                    body.append(name+":="+expr+";!"+",".join(name+"."+f for f in fields[:n])+";")
                    expected.extend(ans)
                body.append("!dot(a,b),length(b);")
                expected.extend((sum(x*y for x,y in zip(a,b)),math.sqrt(sum(y*y for y in b))))
                if n==3:
                    cross=[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
                    body.append("c:=cross(a,b);!c.x,c.y,c.z;");expected.extend(cross)
                body.append("}")
        text=":names\n@0()i{\n"+"\n".join(body)+"^0;}"
        outs,fs=self.programs(text,levels=("0","1","2","3","s"))
        for out in outs:self.assert_floats(out,expected)
        # No typed/record allocation may be needed to represent local vectors.
        from optimizer import walk
        for f in fs:
            self.assertFalse(any(n.op in ("array_new","record_new","arr_new","rec_new","record","alloc") for n in walk(f.body)))
            self.assertFalse(any(n.op=="sys" for n in walk(f.body)))
    @unittest.skipUnless(HOST,"Linux x64 native execution")
    def test_lane_snapshot_effect_order_and_ieee_values(self):
        text=""":names
@8:tick(count:I,x:d)d{count[0]=count[0]+1;!count[0],x;^x;}
@0()i{
 using count:=I(1);
 a:=v3(tick(count,1.0),tick(count,2.0),tick(count,3.0));
 b:=a*tick(count,4.0);!b.x,b.y,b.z,count[0];
 a=v3(a.z,a.x,a.y);!a.x,a.y,a.z;
 a=a+v3(a.z,a.y,a.x);!a.x,a.y,a.z;
 c:=cross(v3(tick(count,1.0),tick(count,0.0),tick(count,0.0)),v3(tick(count,0.0),tick(count,1.0),tick(count,0.0)));
 !c.x,c.y,c.z,count[0];
 !dot(v3(1.0e16,1.0,-1.0e16),v3(1.0,1.0,1.0)),
  dot(v4(1.0e16,1.0,-1.0e16,1.0),v4(1.0,1.0,1.0,1.0));
 z:=v3(0.0,-0.0,1.0);m:=-z;!m.x,m.y,m.z;
 u:=normalize(v2(0.0,0.0));!u.x,u.y;
 zero:=v4(1.0,-1.0,0.0,-0.0)/0.0;!zero.x,zero.y,zero.z,zero.w;
 splat:=v4(tick(count,7.0));!splat.x,splat.y,splat.z,splat.w,count[0];
 ^0;
}
"""
        outs,_=self.programs(text)
        expected=[1,1,2,2,3,3,4,4,4,8,12,4,3,1,2,5,2,5,
            5,1,6,0,7,0,8,0,9,1,10,0,0,0,1,10,0,1,-0.0,0.0,-1.0,
            math.nan,math.nan,math.inf,-math.inf,math.nan,math.nan,11,7,7,7,7,7,11]
        for out in outs:self.assert_floats(out,expected)
    @unittest.skipUnless(HOST,"Linux x64 native execution")
    def test_vector_parameter_flattening_value_copy_and_control_flow(self):
        text=""":names
@9:mix(a:v2,b:v3,c:v4,k:d)d{
 a=v2(a.y,a.x);b.z=b.x+b.y;c.w=c.x+c.z;
 ^dot(a,v2(1.0,10.0))+dot(b,v3(1.0,10.0,100.0))+dot(c,v4(1.0,10.0,100.0,1000.0))+k;
}
@8:tick(count:I,x:d)d{count[0]=count[0]+1;^x;}
@0()i{
 a:v2=v2(2.0,3.0);b:=v3(5.0,7.0,11.0);c:=v4(13.0,17.0,19.0,23.0);
 !mix(a,b,c,29.0),a.x,a.y,b.z,c.w;
 a.x+=1.0;!a.x,a.y;
 using count:=I(1);
 ?F&&dot(v2(tick(count,1.0),tick(count,2.0)),a)>0.0{!999;}
 ?T||dot(v2(tick(count,1.0),tick(count,2.0)),a)>0.0{!count[0];}
 j:=0;~dot(v2(tick(count,d(j)),0.0),v2(1.0,0.0))<3.0{j+=1;}
 !j,count[0];
 ^0;
}
"""
        outs,fs=self.programs(text)
        expected=[35410.,2.,3.,11.,23.,3.,3.,0.,3.,4.]
        for out in outs:self.assert_floats(out,expected)
        f=next(f for f in fs if f.id==9)
        self.assertEqual(tuple(f.args),tuple("d"*10))
    def test_invalid_vector_programs_fail_before_output(self):
        bad=[
            "a:=v2(1.0,2.0);!a.z;",
            "a:=v3(1.0,2.0);",
            "a:=v2(1.0,2.0);b:=v3(1.0,2.0,3.0);q:=a+b;",
            "a:=v2(1.0,2.0);q:=cross(a,a);",
            "a:=v3(1.0,2.0,3.0);!dot(a,v2(1.0,2.0));",
            "a:=v2(1.0,2.0);a=v3(1.0,2.0,3.0);",
            "a:=v2(1.0,2.0);a=3.0;",
            "a:=v2(1.0,2.0);!i(a);",
            "a:=v3(1.0,2.0,3.0);f(a);",
            "a:=v2(1.0,2.0);!a[2];",
        ]
        self.exe.write_bytes(b"prior")
        for body in bad:
            self.src.write_text(":names\n@0()i{"+body+"^0;}")
            with self.subTest(body=body):
                cli("build",self.src,*OWN,"-o",self.exe,ok=False)
                self.assertEqual(self.exe.read_bytes(),b"prior")
    def test_prior_aliases_are_not_reserved(self):
        # New contextual names must not steal existing user-defined scalar aliases.
        text=""":names
@1:dot(a:d,b:d)d=a-b
@2:length(a:d)d=a+1.0
@3:v3(a:d)d=a*2.0
@0()i{!dot(7.0,3.0),length(2.0),v3(4.0);^0;}
"""
        self.src.write_text(text)
        cli("check",self.src,*OWN)

    @unittest.skipUnless(HOST and shutil.which("g++"),"native x64/C++ room comparison")
    def test_reflective_room_vector_exact_pixel_stream(self):
        tool=ROOT/"benchmarks/reflective-room/verify_vector.py"
        q=subprocess.check_output([sys.executable,str(tool),"--verify-only"],cwd=ROOT,text=True,timeout=90)
        r=json.loads(q)
        self.assertTrue(r["identical_rgb"]);self.assertEqual(r["pixel_count"],64000)
        self.assertEqual(r["rgb_sha256"],"0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87")
