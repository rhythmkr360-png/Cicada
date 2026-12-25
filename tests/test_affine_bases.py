"""Correctness boundaries for residual integer literals and shared affine bases."""
import json
import platform
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral
from native_x64 import generate
from optimizer import walk,wrap
from affine_bases import apply
from small_select_loops import apply as specialize

CLI=ROOT/'cicada.py'
OFF='--no-integer-affine-sharing'
SHARED='shared_affine_bases'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64')

WRAP=''' :names
@0(){
 a:=9223372036854775807-x10();b:=-9223372036854775808+x10();
 for j in 4{
  !(a+3)*7+b*3;
  !(a-2)*7+b*3;
  !a*7+b*3+1;
  !(a+1)*7+b*3-3;
 }
 ^0;
}
'''
TRAPS=''' :names
@0(){
 a:=x10()-1;b:=x10()-1;
 h:=x0(12);
 for j in 2{
  !j;
  !x2(h,(a+1)*3+b*2-3);
  ?b==0||x2(h,a*3+b*2+2)==0{!20;}
  !x2(h,(a+1)*3+b*2);
  !x2(h,a*3+(b+1)*2+4);
 }
 x4(h);^0;
}
'''
RESIDUAL=''' :names
@1(a:i,b:i)i{!a;^a+b;}
@0(){
 seed:=x10();total:=0;
 for j in 4{
  k:=j-2;w:=k;
  ?j%2==0{w+=3;}
  ?j>=2{w-=2;}
  ?seed>1{w+=seed;}
  z:=j+4;total+=w*seed+z*seed;
  !@1(j,seed*k);
  ?seed>2&&j==1{!j/(j-1);}
  !total;
 }
 ^0;
}
'''

def parsed(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs

def run(*args):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=90)

class AffineProof(unittest.TestCase):
    def test_budget_pure_inputs_and_non_candidates(self):
        f=parsed(WRAP)[0];original=niral.pack([f])
        for budget in ([0,10000],[8,0],[8,4]):
            r={};self.assertIs(apply(f,r,budget),f);self.assertFalse(r)
        r={};out=apply(f,r,[8,10000]);self.assertEqual(r[SHARED],1)
        self.assertEqual(r['shared_affine_expressions'],4)
        self.assertEqual(niral.pack([f]),original)
        self.assertIsNot(out,f)
        for src in (
            WRAP.replace('!a*7+b*3+1;', 'a+=1;!a*7+b*3+1;'),
            WRAP.replace('!(a+3)*7+b*3;', 'a+=x10();!(a+3)*7+b*3;'),
            WRAP.replace('a*7+b*3+1','a*b+1').replace('(a+3)*7+b*3','(a+3)*b').replace('(a-2)*7+b*3','(a-2)*b').replace('(a+1)*7+b*3-3','(a+1)*b'),
            WRAP.replace('!(a+3)*7+b*3;', '!a/7+b*3;').replace('!(a-2)*7+b*3;', '!a/7+b*3;'),
        ):
            with self.subTest(src=src):
                f=parsed(src)[0];r={};self.assertIs(apply(f,r,[8,10000]),f);self.assertFalse(r)
        # A local established inside the region cannot be loaded at entry.
        f=parsed(WRAP.replace('for j in 4{','for j in 4{c:=x10()+j;').replace('b*3','c*3'))[0]
        r={};self.assertIs(apply(f,r,[8,10000]),f);self.assertFalse(r)
 
    def test_gate_and_source_identity(self):
        for target,opt,free,workers in [('windows-x64','3',False,1),('linux-x64','0',False,1),('linux-x64','2',False,1),('linux-x64','3',True,1),('linux-x64','3',False,8)]:
            src=WRAP.replace('x10()','1') if target=='windows-x64' or free else WRAP
            if free:src=src.replace('for j in 4{','total:=0;for j in 4{').replace('!','total+=').replace('^0;','^total;')
            a=generate(parsed(src),target=target,opt=opt,freestanding=free,batch_workers=workers,integer_affine_sharing=False)
            r={};b=generate(parsed(src),target=target,opt=opt,freestanding=free,batch_workers=workers,report=r)
            self.assertEqual(a,b);self.assertNotIn(SHARED,r)

@unittest.skipUnless(HOST,'native Linux x64')
class AffineNative(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'program.cicada';self.off=self.d/'off';self.on=self.d/'on'
    def cli(self,*args):
        p=run(sys.executable,CLI,*args);self.assertEqual(p.returncode,0,p.stderr);return p
    def build(self,src,expect=SHARED):
        self.src.write_text(src)
        for exe,flags in ((self.off,(OFF,)),(self.on,())):
            self.cli('build',self.src,'-O3',*flags,'-o',exe)
        count=json.loads(self.cli('opt-report',self.src,'-O3').stdout)['counts']
        self.assertGreater(count.get(expect,0),0,count)
        self.assertNotEqual(self.on.read_bytes(),self.off.read_bytes())
    def compare(self,*args):
        a,b=(run(exe,*args) for exe in (self.off,self.on))
        self.assertEqual((a.returncode,a.stdout,a.stderr),(b.returncode,b.stdout,b.stderr))
        return a
    def test_signed_wrap_outputs_and_packed_parity(self):
        self.build(WRAP)
        for n in range(1,5):
            a=9223372036854775807-n;b=-9223372036854775808+n
            expected=[wrap((a+3)*7+b*3),wrap((a-2)*7+b*3),wrap(a*7+b*3+1),wrap((a+1)*7+b*3-3)]*4
            res=self.compare(*(['a']*(n-1)));self.assertEqual(res.returncode,0);self.assertEqual(list(map(int,res.stdout.split())),expected)
        p=self.d/'packed.nb';q=self.d/'packed-bin';self.cli('pack',self.src,'-o',p)
        for exe,flags in ((self.on,()),(self.off,(OFF,))):
            self.cli('build',p,'-O3',*flags,'-o',q);self.assertEqual(exe.read_bytes(),q.read_bytes())
        fail=run(sys.executable,CLI,'build',self.src,'--backend','c',OFF,'-o',q)
        self.assertNotEqual(fail.returncode,0);self.assertIn(b'direct native backend only',fail.stderr)
    def test_bounds_short_circuit_first_fault_and_print_order(self):
        self.build(TRAPS)
        for n,expected in ((0,[0,0,20,0,0,1,0,20,0,0]),(1,[0,0,20,0,0,1,0,20,0,0]),(2,[0,0])):
            # n=2 makes first read index 10 valid then the optional next
            # read out-of-bounds. Its position after printed prefix matters.
            res=self.compare(*(['a']*n))
            if n==2:
                self.assertEqual(res.returncode,70);self.assertIn(b'buffer access out of bounds',res.stderr)
                self.assertEqual(list(map(int,res.stdout.split())),expected)
            else:
                # n=1 index=5, last index=11—all valid.
                self.assertEqual(res.returncode,0);self.assertEqual(list(map(int,res.stdout.split())),expected)
        self.build(TRAPS.replace('h:=x0(12);','h:=x0(12);x4(h);'))
        r=self.compare();self.assertEqual(r.returncode,70)
        self.assertIn(b'invalid buffer handle',r.stderr);self.assertEqual(r.stdout,b'0\n')
        self.build(TRAPS.replace('a:=x10()-1','a:=-x10()'))
        r=self.compare();self.assertEqual(r.returncode,70)
        self.assertIn(b'buffer access out of bounds',r.stderr);self.assertEqual(r.stdout,b'0\n')
        self.build(TRAPS.replace('a*3+b*2+2','a*3+b*2+200'))
        r=self.compare();self.assertEqual(r.returncode,0)
        self.assertEqual(list(map(int,r.stdout.split())),[0,0,20,0,0,1,0,20,0,0])
    def test_literal_substitution_retains_effects_dynamic_assignment_and_traps(self):
        self.build(RESIDUAL,'removed_residual_literal_nodes')
        for n in range(3):
            seed=n+1;total=0;expected=[]
            for j in range(4):
                k=j-2;w=k+3*(j%2==0)-2*(j>=2)+seed*(seed>1)
                total+=(w+j+4)*seed;expected.extend((j,j+seed*k))
                if seed>2 and j==1:break
                expected.append(total)
            r=self.compare(*(['a']*n));self.assertEqual(list(map(int,r.stdout.split())),expected)
            self.assertEqual(r.returncode,70 if seed>2 else 0)
            if seed>2:self.assertIn(b'division by zero',r.stderr)

if __name__=='__main__':unittest.main()
