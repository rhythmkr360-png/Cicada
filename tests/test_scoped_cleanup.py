"""Checked lexical using: normal exits, return evaluation, transfer and borrow safeguards."""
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
CLI=ROOT/'niral.py'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')

def parse(src,ownership='checked'):
    fs=nr.Parser(src).program();nr.Checker(fs).check(ownership);return fs

class CleanupFrontend(unittest.TestCase):
    def test_exact_generated_ast_and_reverse_order(self):
        src=':names @1(n:i)i{using left:=I(n);using right:=I(n);^l(left)+l(right);}'
        manual='@1(i)i{$1:=I($0);$2:=I($0);$3:i=l($1)+l($2);f($2);f($1);^$3;}'
        f=parse(src)[0];self.assertEqual(f.managed,(1,2))
        self.assertEqual(nr.pack([f]),nr.pack(parse(manual)))
        self.assertEqual(nr.parse_bytes(nr.pack([f]))[0][0].managed,())
        direct=':names @1(n:i)I{using arr:=I(n);using tmp:=I(2);^arr;}'
        manual='@1(i)I{$1:=I($0);$2:=I(2);$3:I=$1;f($2);^$3;}'
        self.assertEqual(nr.pack(parse(direct)),nr.pack(parse(manual)))

    def test_contextual_identifier_and_generic_family(self):
        old=':names @1:using(using:i)i=using+1 @0()i{using:=2;!using(using);^0;}'
        self.assertTrue(all(not f.managed for f in parse(old)))
        s=':names @<i:1,d:2,b:3>:copy(v:a)a{using result:a=map j in l(v):v[j];^result;}'
        fs=parse(s)
        self.assertEqual([f.ret for f in fs],['I','D','B'])
        self.assertTrue(all(len(f.managed)==1 for f in fs))
        self.assertEqual(nr.pack(fs),nr.pack(parse('\n'.join(nr.fmtfn(f) for f in fs))))

    def test_manual_checked_scope_move_and_rebind_rejections(self):
        cases=(
            ('using x:=1;!x;','using requires'),
            ('using x:=1;^x;','using requires'),
            ('using x:i=fold sum=0,j in 2:sum+j;^x;','using requires'),
            ('using x:=I(1);x=I(2);','cannot be rebound'),
            ('using x:=I(1);f(x);','automatically released'),
            ('using x:=I(1);f((x));','automatically released'),
            ('using x:=I(1);y:=x;f(y);','moved or released'),
            ('using x:=I(1);using y:=x;','moved or released'),
            ('using x:=I(1);?T{y:=x;f(y);}','incompatible ownership'),
            ('{using x:=I(1);}!l(x);','unknown local'),
            ('using x:=I(1);y:=I(1);^0;','live owner'),
            ('using x:=I(1);y:=x;^0;','moved or released'),
            ('using x:=I(1);using x:=I(1);','already declared'),
        )
        for s,why in cases:
            with self.subTest(src=s),self.assertRaisesRegex(nr.Error,why):parse(s)
        with self.assertRaisesRegex(nr.Error,'borrowed parameter'):
            parse(':names @1(v:I)i{using x:=v;^0;}')
        with self.assertRaisesRegex(nr.Error,'using source requires'):
            parse('using x:=I(1);','manual')
        with self.assertRaisesRegex(nr.Error,'using requires'):
            nr.pack(nr.Parser('using x:=1;^x;').program())
        # An ordinary owner may be explicitly moved into a lexical owner.
        parse('original:=I(1);using moved:=original;moved[0]=4;!moved[0];')
        # Checked callee borrow analysis still rejects overlapped writers.
        s=':names @1:write(x:I,y:I)i{x[0]=y[0];^0;} using x:=I(1);!write(x,x);'
        with self.assertRaisesRegex(nr.Error,'overlapping borrows'):parse(s)
        parse(':names @1:read(x:I,y:I)i=x[0]+y[0] using x:=I(1);!read(x,x);')
        with self.assertRaisesRegex(nr.Error,'using source requires'):
            parse(':names @1(n:i)I{using x:=I(n);^x;}','manual')

@unittest.skipUnless(HOST,'direct native Linux x86-64')
class CleanupRuntime(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def cli(self,*args,code=0):
        p=subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,timeout=30)
        self.assertEqual(p.returncode,code,(p.args,p.stdout,p.stderr));return p
    def native(self,src,want,code=0,modes=('0','2','3','s'),c=True):
        p=self.d/'script.nr';wire=self.d/'script.nb';p.write_text(src)
        self.cli('pack',p,'--ownership','checked','-o',wire)
        for opt in modes:
            images=[]
            for file in (p,wire):
                exe=self.d/'native';self.cli('build',file,'--ownership','checked','-O'+opt,'-o',exe)
                images.append(exe.read_bytes())
                q=subprocess.run([exe],capture_output=True,timeout=5)
                self.assertEqual((q.stdout,q.returncode),(want,code),q.stderr)
            self.assertEqual(*images)
        if c:
            exe=self.d/'capp';self.cli('build',p,'--ownership','checked','--backend','c','-O2','-o',exe)
            q=subprocess.run([exe],capture_output=True,timeout=5)
            self.assertEqual((q.stdout,q.returncode),(want,code),q.stderr)

    def test_normal_nested_and_loop_cleanup_with_explicit_owners(self):
        # Multiple lexical scopes, reverse releases, ordinary owner unaffected.
        src='''using first:=I(1);
first[0]=5;
manual:=I(1);manual[0]=8;
for j in 6{
 using item:=r(id)(j,d(j)*0.5);
 ?j%2==0{using inner:=I(1);inner[0]=j+10;!inner[0];}
 :{using other:=B(1);other[0]=T;!i(other[0]);}
 !item[0];
}
!first[0];!manual[0];f(manual);'''
        self.native(src,b'10\n0\n1\n1\n12\n2\n1\n3\n14\n4\n1\n5\n5\n8\n')
        managed='for j in 1000{using temp:=I(1);temp[0]=j;}!42;'
        explicit='for j in 1000{temp:=I(1);temp[0]=j;f(temp);}!42;'
        self.assertEqual(nr.pack(parse(managed)),nr.pack(parse(explicit)))
        self.native(managed,b'42\n',modes=('2',),c=False)

    def test_actual_memory_release_each_iteration(self):
        import resource
        limit=128*1024*1024
        def cap():
            resource.setrlimit(resource.RLIMIT_AS,(limit,limit))
        # Each iteration allocates ~8 MB. Without releasing, the cumulative
        # ~640 MB exceeds 128 MiB virtual-memory limit. Handle IDs are still
        # monotonic, so this remains below the existing count limit.
        for using,expected in ((True,0),(False,70)):
            src='for j in 80{'+('using ' if using else '')+'temp:=I(1000000);temp[0]=j;}!42;'
            p=self.d/'pressure.nr';exe=self.d/'pressure';p.write_text(src)
            self.cli('build',p,'--ownership','checked' if using else 'manual','-O2','-o',exe)
            r=subprocess.run([exe],capture_output=True,timeout=10,preexec_fn=cap)
            self.assertEqual(r.returncode,expected,r.stderr)
            if using:self.assertEqual(r.stdout,b'42\n')
            else:self.assertIn(b'allocation failed',r.stderr)
        # The old non-recycling handle limit is deliberately unchanged.
        p=self.d/'handles.nr';p.write_text('for j in 66000{using temp:=I(0);}!42;')
        self.assertIn(b'buffer handle limit',self.cli('run',p,'--ownership','checked',code=70).stderr)

    def test_return_evaluated_once_before_cleanup_and_direct_transfer(self):
        src=''' :names
@1:mark(v:I)i{!v[0];^v[0]+1;}
@2:choose(n:i)i{
 using a:=I(1);a[0]=n;
 ?n>0{using b:=I(1);b[0]=n+2;^mark(a)+mark(b);}
 ^mark(a);
}
@3:owned(n:i)I{using out:=I(1);out[0]=n;using scratch:=I(2);^out;}
@4:mapcopy(n:i)I{using a:I=map j in n:j*j;^map k in n:a[k]+1;}
@5:foldcopy(n:i)i{using a:I=map j in n:j+1;^fold s=0,j in n:s+a[j];}
!choose(3);!choose(-2);
using x:=owned(7);!x[0];
using y:=mapcopy(3);!y[2];!foldcopy(4);
'''
        self.native(src,b'3\n5\n10\n-2\n-1\n7\n5\n10\n')

    def test_both_branches_return_and_generic_record(self):
        src=''' :names
@<i:1,d:2,b:3>:clone(v:a)a{
 using out:a=map j in l(v):v[j];
 ?l(v)==0{^out;}
 :{using scratch:=r(it)(l(v),v[0]);out[0]=scratch[1];^out;}
}
@4()r(id){using rec:=r(id)(4,2.5);^rec;}
@5(n:i)i{for j in n{using v:=I(1);v[0]=j;?j==2{^v[0];}}^-1;}
using in1:I=map j in 2:j+4;
using out1:=clone.i(in1);!out1[0];
using in2:D=map j in 1:d(j)+1.5;
using out2:=clone.d(in2);!out2[0];
using empty:=B(0);using out3:=clone.b(empty);!l(out3);
using rec:=@4();!rec[0];!rec[1];
!@5(5);!@5(1);
'''
        self.native(src,b'4\n1.5\n0\n4\n2.5\n2\n-1\n')

    def test_bounds_trap_and_no_manual_compile(self):
        src='using a:=I(1);!a[0];!a[2];'
        self.native(src,b'0\n',70,modes=('2',))
        p=self.d/'script.nr';p.write_text('using a:=I(1);!a[0];')
        self.assertIn(b'using source requires',self.cli('build',p,'-o',self.d/'fail',code=2).stderr)
        self.cli('pack',p,'-o',self.d/'fail.nb',code=2)
        self.assertFalse((self.d/'fail.nb').exists())

    def test_project_guarded_patch_and_context_card(self):
        lib=self.d/'lib.nr';lib.write_text(':names @1:make(n:i)I{using a:I=map j in n:j+1;^a;}')
        for name,n in (('report',3),('calibrate',2)):
            (self.d/(name+'.nr')).write_text(f':use lib;using out:=lib.make({n});!out[0];')
            (self.d/(name+'.nproj')).write_text(json.dumps({'format':1,'modules':{name:{'id':0,'file':name+'.nr'},'lib':{'id':3,'file':'lib.nr','exports':{'make':1}}}}))
        a,b=self.d/'report.nproj',self.d/'calibrate.nproj'
        q=json.loads(self.cli('ai-context',a,'--also',b,'--ownership','checked','--target','lib.make','--mode','slice','--json').stdout)
        self.assertIn('using name:=owned',q['model_text'])
        flags=['--ownership','checked','--also',b,'--expect-context',q['snapshot_sha256'],'--expect',q['targets'][0]['sha256']]
        self.cli('patch',a,'lib.make','--replace','["j+1","j+2"]',*flags)
        for p in (a,b):self.assertEqual(self.cli('run',p,'--ownership','checked').stdout,b'2\n')
        self.cli('patch',a,'lib.make','--replace','["j+2","j+3"]',*flags,code=2)
        self.cli('check',a,code=2)
        self.cli('ai-context',a,'--also',b,'--target','lib.make','--json',code=2)

if __name__=='__main__':unittest.main()
