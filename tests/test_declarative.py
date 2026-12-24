"""Checked, ordered source-level iteration: type/scope, observable sequencing and native entry points."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest
import niral as nr
import ai_context as ac

ROOT=Path(__file__).resolve().parents[1]
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')

def check(s,own='checked'):
    fs=nr.Parser(':names '+s).program();nr.Checker(fs).check(own);return fs

class IterationFrontend(unittest.TestCase):
    def test_canonical_packed_and_contextual_keywords(self):
        a=check('@1(v:I)i=fold sum=0,j in l(v):sum+v[j]')
        b=nr.Parser('@1(I)i{$1:i=0;$2:i=0;$3:i=l($0);~$2<$3{$1=$1+$0[$2];$2=$2+1;}^$1;}').program()
        self.assertEqual(nr.pack(a),nr.pack(b))
        check('@1:map(for:i)i=for+1 @2:fold(map:i)i=map(map) @3:for(fold:i)i=fold(fold)')
        self.assertFalse(any(n.op not in nr.OPCODE for f in a for n in nr.walk(f.body)))

    def test_types_scopes_and_diagnostics(self):
        cases=(
            '@1(n:d)i=fold s=0,j in n:s+j','@1(n:i)i=fold s=0.0,j in n:s+j',
            '@1(n:i)i=fold s=0,j in n:0.0','@1(n:i)i=map j in n:j',
            '@1(n:i)I=map j in n,2:j','@1(n:i)I=map j in n:d(j)',
            '@1(n:i)i{q:=fold s=0,j in n:s+j;^q;}','@1(n:i)i{v:=map j in n:j;f(v);^0;}',
            '@1(n:i)i=fold n=0,j in n:n+j','@1(n:i)i=fold s=j,j in n:s+j',
            '@1(n:i)i=fold s=0,j in s:s+j','@1(n:i)i=fold s=0,s in n:s',
            '@1(n:i)i{for j in n{j+=1;}^0;}','@1(n:i)i{for j in n{{j=0;}}^0;}',
            '@1(n:i)i{for j in n{for j in n{!j;}}^0;}','@1(n:i)i{for j in n{}^j;}',
            '@1(n:i)i{q:i=fold s=0,j in n:s+j;^s;}','@1(n:i)i{return=1;^0;}'
        )
        for body in cases:
            with self.subTest(body=body),self.assertRaises(nr.Error):check(body)

    def test_normal_ownership_and_alias_effects(self):
        check('@1:copy(v:I)I=map j in l(v):v[j] @2(v:I)i{out:=copy(v);out[0]=2;f(out);^v[0];}')
        for body in ('@1(v:I)i{out:I=map j in l(v):v[j];^0;}',
                     '@1(v:I)i{out:I=map j in l(v):v[j];f(out);^out[0];}',
                     '@1:bad(x:I)i{f(x);^0;} @2(v:I)I=map j in l(v):bad(v)',
                     '@1:write(x:I,y:I)i{x[0]=y[0];^0;} @2(v:I)i=fold s=0,j in l(v):s+write(v,v)'):
            with self.subTest(body=body),self.assertRaises(nr.Error):check(body)
        with self.assertRaises(nr.Error):check('@1(v:I)i=fold s=0,j in l(v):s+x7(9,j)')

    def test_generic_maps_and_folds_roundtrip(self):
        fs=check('@<i:1,d:2,b:3>:copy(v:a)a=map j in l(v):v[j] '
                 '@<i:4,d:5,b:6>:last(v:a,seed:t)t=fold acc=seed,j in l(v):v[j]')
        self.assertEqual([f.ret for f in fs],['I','D','B','i','d','b'])
        wire=nr.pack(fs);back=nr.parse_bytes(wire)[0];nr.Checker(back).check('checked')
        self.assertEqual(nr.pack(back),wire)

    def test_project_card_uses_actual_tokens_not_comments_or_strings(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'f.nr';p.write_text(':names\n# fold s=0,j in n:1\n@1(n:i)I=map # gap\n j in n:j\n@2:plain(n:i)i=n+1\n')
            ctx=ac.Context(nr,[p]);q=ctx.packet('whole',set(),'interface')
            self.assertEqual(q['units'][0]['forms'],['map'])
            self.assertIn('negative n traps',q['model_text'])
            focus=ctx.packet('focused',ctx.targets(['plain']),'interface')
            self.assertNotIn('negative n traps',focus['model_text'])
            self.assertNotIn('forms',focus['units'][0])

@unittest.skipUnless(HOST,'Linux x86-64 direct executable')
class IterationRuntime(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
    def run_cli(self,*args):
        return subprocess.run([sys.executable,ROOT/'niral.py',*map(str,args)],capture_output=True,timeout=30,check=True)
    def native(self,source,expected,code=0,error=None,modes=('0','3'),c=True):
        p=self.d/'app.nr';wire=self.d/'app.nb';p.write_text(':names\n'+source)
        self.run_cli('pack',p,'--ownership','checked','-o',wire)
        for opt in modes:
            bodies=[]
            for path in (p,wire):
                exe=self.d/'app'
                self.run_cli('build',path,'--ownership','checked','-O'+opt,'-o',exe);bodies.append(exe.read_bytes())
                r=subprocess.run([exe],capture_output=True,timeout=5)
                self.assertEqual((r.stdout,r.returncode),(expected,code),r.stderr)
                if error:self.assertIn(error,r.stderr)
            self.assertEqual(*bodies)
        if c:
            exe=self.d/'cexe'
            self.run_cli('build',p,'--ownership','checked','--backend','c','-O2','-o',exe)
            r=subprocess.run([exe],capture_output=True,timeout=5)
            self.assertEqual((r.stdout,r.returncode),(expected,code),r.stderr)
            if error:self.assertIn(error,r.stderr)

    def test_seed_bounds_once_order_and_empty(self):
        s="""@1:mark(x:i)i{!x;^x;}
@2:test()i=fold acc=mark(10),j in mark(1),mark(3):acc*2+mark(j)
@0()i{!test(); out:I=map j in mark(2):mark(j+5);!out[1];f(out);
v:I=map j in mark(0):mark(88);!l(v);f(v);
z:i=fold a=mark(11),j in mark(5),mark(-2):mark(j);!z;
for j in mark(-2),mark(0){!j;} ^0;}"""
        self.native(s,b'10\n1\n3\n1\n2\n44\n2\n5\n6\n6\n0\n0\n11\n5\n-2\n11\n-2\n0\n-2\n-1\n')

    def test_signed_boundary_nested_and_early_return(self):
        self.native("""@1:fnd(n:i)i{for j in n{^j+9;}^-1;}
@0()i{!fnd(2);!fnd(0);for hi in 9223372036854775806,9223372036854775807{
p:i=fold a=0,k in -2,1:a+k;!hi;!p;} ^0;}""",b'9\n-1\n9223372036854775806\n-3\n')

    def test_traps_and_first_observable_effect(self):
        for n in ('-1','9223372036854775807'):
            self.native('@1:tick(n:i)i{!n;^n;} @0()i{out:I=map j in tick('+n+'):tick(7);f(out);^0;}',
                        (n+'\n').encode(),70,b'size out of range',modes=('2',))
        self.native('@1:tick(n:i)i{!n;^n;} @0()i{v:=I(1);out:I=map j in 2:tick(j)+v[j];f(out);f(v);^0;}',
                    b'0\n1\n',70,b'access out of bounds',modes=('2',))

    def test_ordered_float_and_fresh_output(self):
        self.native("""@1:sum(v:D,seed:d)d=fold acc=seed,j in l(v):acc+v[j]
@<i:10,d:11,b:12>:copy(v:a)a=map j in l(v):v[j]
@0()i{v:=D(3);v[0]=10000000000000000.0;v[1]=1.0;v[2]=-10000000000000000.0;
out:=copy.d(v);out[0]=9.0;!sum(v,0.0);!v[0];f(out);f(v);
empty:=D(0);neg:=sum(empty,-0.0);!((1.0/neg)<0.0);f(empty);
n:=D(1);n[0]=0.0/0.0;val:=sum(n,0.0);!(val!=val);f(n);^0;}""",
            b'0\n10000000000000000\ntrue\ntrue\n',modes=('0','2','3','s'))

    def test_literal_named_edit_keeps_caller_and_oracle(self):
        p=self.d/'a.nr';p.write_text(':names\n@1:ramp(n:i)I=map j in n:j\n@0()i{v:=ramp(4);!v[3];f(v);^0;}\n')
        before=p.read_text();r=json.loads(self.run_cli('ai-context',p,'--ownership','checked','--target','ramp','--json').stdout)
        self.run_cli('patch',p,'ramp','--expect-context',r['snapshot_sha256'],'--expect',r['targets'][0]['sha256'],
                     '--ownership','checked','--definition','@1:ramp(n:i)I=map j in n:j+1')
        self.assertEqual(p.read_text(),before.replace(' in n:j\n',' in n:j+1\n'))
        self.assertEqual(self.run_cli('run',p,'--ownership','checked').stdout,b'4\n')
