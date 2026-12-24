"""General named reductions and scalar/print shortcuts: exact ordered semantics."""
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
def parse(text):
    fs=nr.Parser(text).program();nr.Checker(fs).check('checked');return fs

class ReductionFrontend(unittest.TestCase):
    def test_sum_lowers_exact_ordered_fold(self):
        for ty,zero in (('i','0'),('d','0.0')):
            arr=ty.upper()
            a=f':names @1(v:{arr}){ty}=sum j in l(v):v[j]'
            b=f':names @1(v:{arr}){ty}=fold acc={zero},j in l(v):acc+v[j]'
            self.assertEqual(nr.pack(parse(a)),nr.pack(parse(b)))
        self.assertEqual(nr.pack(parse('a,b,c:=0;!a,b,c;')),nr.pack(parse('a:=0;b:=a;c:=a;!a;!b;!c;')))
        old=':names @1:sum(v:i)i=v+1 @2:argmin(v:i)i=sum(v) @3:argmax(v:i)i=argmin(v)'
        parse(old)

    def test_type_scope_and_ownership_failures(self):
        bad=[
            ':names @1(n:i)d=sum j in n:j',
            ':names @1(n:i)b=sum j in n:T',
            'x:=sum j in 2:j;',
            'x:i=sum j in 2.5:j;',
            'x:i=sum j in 2:T;',
            'x:i=sum j in j:j;',
            'x:i=sum j in 2:j;!j;',
            'using a:I=map j in 2:sum k in 3:d(k);',
            'x:d=argmax j in 3:j;',
            'x:=argmin j in 3:T;',
            'x:=argmax j in 3:I(1);',
            'x:=argmax j in 3:j;!j;',
            'x,y:=I(1);',
            'x,y:I=I(1);',
            'x,y:=x+1;',
            'x,y:i=I(1);',
            'x,x:=0;',
            'x:=0;x,y:=0;',
            'using a:=I(1);!0,a;',
            ':names @1(v:I)I{using a:=v;^a;}',
        ]
        for text in bad:
            with self.subTest(text=text),self.assertRaises(nr.Error):parse(text)
        parse(':names @<i:1,d:2>:sumAll(v:a)t=sum j in l(v):v[j]')
        parse(':names @<i:3,d:4>:index(v:a)i=argmin j in l(v):v[j]')
        with self.assertRaises(nr.Error):parse(':names @<b:1>:sumAll(v:a)t=sum j in l(v):v[j]')

    def test_context_adds_only_used_forms_and_guarded_fragment(self):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/'r.nr'
            p.write_text(':names\n@1:best(v:I)i=argmax j in l(v):v[j]\na,b:=0;!a,b;\n')
            c=ac.Context(nr,[p],'checked');q=c.packet('slice',c.targets(['best']),'interface')
            self.assertIn('argmax j in [lo,]hi:E',q['model_text']);self.assertNotIn('argmin',q['model_text'])
            self.assertNotIn('a,b:=scalar literal',q['model_text'])
            whole=c.packet('whole',c.targets(['best']),'interface')
            self.assertIn('a,b:=scalar literal',whole['model_text']);self.assertIn('prints each sequentially',whole['model_text'])
            args=[sys.executable,CLI,'patch',p,'best','--ownership','checked','--expect-context',c.snapshot_sha,
                  '--expect',q['targets'][0]['sha256'],'--replace','["argmax","argmin"]']
            r=subprocess.run(list(map(str,args)),capture_output=True)
            self.assertEqual(r.returncode,0,r.stderr);self.assertIn('argmin j in',p.read_text())

@unittest.skipUnless(HOST,'direct Linux x86-64')
class ReductionRuntime(unittest.TestCase):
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
            for f in (p,wire):
                exe=self.d/'app';self.cli('build',f,'--ownership','checked','-O'+opt,'-o',exe)
                images.append(exe.read_bytes())
                q=subprocess.run([exe],capture_output=True,timeout=5)
                self.assertEqual((q.stdout,q.returncode),(want,code),q.stderr)
            self.assertEqual(*images)
        if c:
            exe=self.d/'capp';self.cli('build',p,'--ownership','checked','--backend','c','-O2','-o',exe)
            q=subprocess.run([exe],capture_output=True,timeout=5)
            self.assertEqual((q.stdout,q.returncode),(want,code),q.stderr)

    def test_bounds_empty_ties_exact_score_once_and_group_once(self):
        s=''' :names
@1:mark(x:i)i{!x;^x;}
@2:score(j:i)i{!j;^j%2;}
x:i=sum j in mark(3),mark(1):mark(j);
!x;
y:i=sum j in mark(1),mark(3):mark(j);
!y;
best:=argmax j in mark(2),mark(6):score(j);
!best;
worst:=argmin j in mark(2),mark(6):score(j);
!worst;
empty:=argmax j in mark(9),mark(8):score(j);
!empty;
edge:=argmin j in 9223372036854775806,9223372036854775807:j;
!edge;
a,b,c:i=mark(7);!a,b,c;
a+=2;!a,b,c;
!mark(11)+1,mark(12)+2;
'''
        self.native(s,b'3\n1\n0\n1\n3\n1\n2\n3\n2\n6\n2\n3\n4\n5\n3\n2\n6\n2\n3\n4\n5\n2\n9\n8\n-1\n9223372036854775806\n7\n7\n7\n7\n9\n7\n7\n11\n12\n12\n14\n')

    def test_exact_float_order_nan_infinity_and_negative_zero(self):
        src=''' :names
@1:total(v:D)d=sum j in l(v):v[j]
@2:best(v:D)i=argmax j in l(v):v[j]
@3:worst(v:D)i=argmin j in l(v):v[j]
using v:=D(3);v[0]=10000000000000000.0;v[1]=1.0;v[2]=-10000000000000000.0;
!total(v),best(v),worst(v);
using empty:=D(0);z:=total(empty);!(1.0/z>0.0),best(empty),worst(empty);
using zeros:=D(2);zeros[0]=-0.0;zeros[1]=0.0;
!best(zeros),worst(zeros),1.0/total(zeros)>0.0;
using first:=D(3);first[0]=0.0/0.0;first[1]=9.0;first[2]=-8.0;
!best(first),worst(first),total(first)!=total(first);
using later:=D(4);later[0]=1.0;later[1]=0.0/0.0;later[2]=1.0/0.0;later[3]=-1.0/0.0;
!best(later),worst(later),total(later)!=total(later);
'''
        self.native(src,b'0\n0\n2\ntrue\n-1\n-1\n0\n0\ntrue\n0\n0\ntrue\n2\n3\ntrue\n')

    def test_nested_sum_map_and_using_return(self):
        src=''' :names
@1:rowTotal(row:i)i=sum col in row,row+3:col;
@2:grid(rows:i)I{using result:I=map row in rows:sum col in row,row+3:col;^result;}
@3:matrix(rows:i)i=sum row in rows:sum col in row,row+3:col;
@4:resultDifference(n:i)i{using v:I=map j in n:j*j;^sum j in l(v):v[j];}
@<i:5,d:6>:generic(v:a)t=sum j in l(v):v[j]
using a:=grid(3);!a[0],a[1],a[2],matrix(3),resultDifference(4);
using d:D=map row in 2:sum col in 3:d(row+col)*0.5;
!d[0],d[1],generic.d(d),generic.i(a),rowTotal(2);
'''
        self.native(src,b'3\n6\n9\n18\n14\n1.5\n3\n4.5\n18\n9\n')
        # No nested evaluation on an empty outer or inner range.
        self.native('using v:I=map j in 0:sum k in 1:1/0;!l(v);x:i=sum j in -1:sum k in 1:1/0;!x;',b'0\n0\n',modes=('2',))

    def test_checked_traps_survive_ordered_reductions(self):
        self.native('using v:=I(1);x:i=sum j in 2:v[j];!x;',b'',70,modes=('2',))
        self.native('using v:=I(1);x:=argmax j in 2:v[j];!x;',b'',70,modes=('2',))
        self.native('using v:=I(0);x:=argmin j in 0:v[j];!x;',b'-1\n',modes=('2',))

if __name__=='__main__':unittest.main()
