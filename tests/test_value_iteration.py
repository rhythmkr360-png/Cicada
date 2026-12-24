"""Value/window iteration: exact bounds, snapshots, reducers and checked ownership."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
import ai_context as ac
import niral as nr
import test_reductions as r

CLI=r.ROOT/'cicada.py'
OWN=('--ownership','checked')
def wire(src):return nr.pack(r.parse(src))

class ArrayOfFrontend(unittest.TestCase):
    def test_identity_and_leading_projection_pack_identical(self):
        fixtures=[
            ('using a:=I(3);s:i=sum of a;!s;', 'using a:=I(3);s:i=sum j in l(a):a[j];!s;'),
            ('using a:=I(5);s:i=sum of a[1:4];!s;', 'using a:=I(5);s:i=sum j in 1,4:a[j];!s;'),
            ('using a:=I(5);s:=top of a[1:4];t:=bottom of a;!s,t;',
             'using a:=I(5);s:=top j in 1,4:a[j];t:=bottom j in l(a):a[j];!s,t;'),
            ('using a:=I(4);s:i=sum j,x of a:x*j;z:=5;!s,z;',
             'using a:=I(4);s:i=sum j in l(a):a[j]*j;z:=5;!s,z;'),
            ('using of:=I(2);x:i=sum of of;y:i=sum j,z of of:z*j;v:=3;!x,y,v;',
             'using of:=I(2);x:i=sum j in l(of):of[j];y:i=sum j in l(of):of[j]*j;v:=3;!x,y,v;'),
            ('using a:=I(3);using b:D=map x of a:d(x)*0.5;z:=3;!l(b),z;',
             'using a:=I(3);using b:D=map j in l(a):d(a[j])*0.5;z:=3;!l(b),z;'),
            ('using a:=I(3);x:=find j,v of a:v>0;y:=any v of a:v<0;!x,y;',
             'using a:=I(3);x:=find j in l(a):a[j]>0;y:=any j in l(a):a[j]<0;!x,y;'),
            ('using a:=I(3);for j,x of a{!j,x;}','using a:=I(3);for j in l(a){x:=a[j];!j,x;}'),
            ('using a:=I(3);for j,x of a[1:3]:!j,x;','using a:=I(3);for j in 1,3{x:=a[j];!j,x;}'),
            ('using a:=I(3);using b:I=map j,x of a{yield x+j;};!b[0];',
             'using a:=I(3);using b:I=map j in l(a){x:=a[j];yield x+j;};!b[0];'),
        ]
        for short,explicit in fixtures:
            with self.subTest(short=short):self.assertEqual(wire(short),wire(explicit))
        r.parse('s:i=sum of in 5:of;for of in 3:!of;!s;')
        r.parse(':names @1:sum(x)i=x @2:top(x)i=x+1 sum:=3;!sum(sum),top(sum);')
        r.parse('using a:=I(3);for of of a:!of;')
        r.parse(':names @<i:1,d:2>:total(v:a)t=sum of v')
        r.parse(':names @<i:1,d:2,b:3>:copy(v:a)a=map x of v:x')

    def test_types_scopes_and_stable_source_bindings(self):
        bad=[
            'using a:=D(2);s:i=sum of a;',
            'using a:=B(2);s:i=sum of a;',
            'using a:=I(2);s:=sum of a;', # no new guessing of numeric types
            'using a:=r(ii)(1,2);s:i=sum of a;',
            'using a:=I(3);using b:I=map x of a[0:2]:x;',
            'using a:=I(3);using b:I=filter x of a[0:2]:T:x;',
            'using a:=I(3);using b:I=scan acc=0,x of a[0:2]:acc+x;',
            'using a:=I(3);for j,x of a{j+=1;}',
            'using a:=I(3);for j,x of a{x+=1;}',
            'using a:=I(3);for j,x of a{!j;}!x;',
            'using a:=I(3);s:i=sum j,x of a[j:2]:x;',
            'using a:=I(3);s:i=sum j,x of a:x;!j;',
            'using a:=I(3);s:i=sum x,x of a:x;',
            'using a:=I(3);using b:I=map x of a{x+=1;yield x;};',
            'using a:=I(3);using b:I=map j,x of a{j+=1;yield x;};',
            'a:=I(3);for x of a{a=I(1);}f(a);',
            'a:=I(3);for x of a{for y of a{!y;}f(a);a=I(1);}f(a);',
            'a:=I(3);using b:I=map x of a{f(a);a=I(1);yield x;};f(a);',
            'a:=I(3);for x of a{f(a);}f(a);',
            'using a:=I(3);using b:I=map x of a{^0;yield x;};',
            'using a:=I(3);s:i=sum of a[:2];',
            'using a:=I(3);s:i=sum of a[0:];',
            'using a:=I(3);s:i=sum of a[0.0:2];',
        ]
        for text in bad:
            with self.subTest(text=text),self.assertRaises(nr.Error):r.parse(text)

    def test_literal_context_keeps_source_and_guarded_patch(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'app.cicada'
            src=':names\n@1:report(v:I)i{cut:=2;^count x of v[0:l(v)]:x>=cut;}\n'
            p.write_text(src)
            q=json.loads(subprocess.check_output([sys.executable,CLI,'ai-context',p,*OWN,'--target','report','--mode','literal','--json','--model-payload']))
            self.assertTrue(q['literal_only'])
            self.assertIn('array_of',q['units'][0]['shortcuts'])
            ctx=ac.Context(nr,[p],'checked');whole=ctx.packet('whole',ctx.targets(['report']),'interface',guide='compact')
            for model in (q['model_text'],whole['model_text']):
                self.assertIn('A[lo:hi]',model);self.assertIn('no clip/copy',model);self.assertIn('scalar once/visit',model)
                self.assertIn('count x of v[0:l(v)]',model)
            args=[sys.executable,CLI,'patch',p,'report',*OWN,'--expect-context',q['snapshot_sha256'],'--expect',
                  q['targets'][0]['sha256'],'--literal-only','--replace']
            bad=subprocess.run(args+['["of v","in v"]'],capture_output=True)
            self.assertNotEqual(bad.returncode,0);self.assertEqual(p.read_text(),src)
            good=subprocess.run(args+['["cut:=2","cut:=3"]'],capture_output=True)
            self.assertEqual(good.returncode,0,good.stderr);self.assertEqual(p.read_text(),src.replace('cut:=2','cut:=3'))
            self.assertNotEqual(subprocess.run(args+['["cut:=3","cut:=4"]'],capture_output=True).returncode,0)

@unittest.skipUnless(r.HOST,'direct Linux x86-64')
class ArrayOfRuntime(unittest.TestCase):
    setUp,cli,native=r.ReductionRuntime.setUp,r.ReductionRuntime.cli,r.ReductionRuntime.native

    def test_bounds_order_windows_absolute_indices_short_circuit_and_traps(self):
        src=''' :names
@1:mark(x){!x;^x;}
using a:I=map j in 5:j-2;
s:i=sum of a[mark(1):mark(4)];!s;
first:=top of a[1:4];least:=bottom of a[1:4];!first,least;
empty:i=sum of a[mark(8):mark(3)];!empty;
miss:=find j,x of a[3:1]:1/0==0;!miss;
for j,x of a[1:4]:!j,x;
for x of a[4:5]:!x;
using one:=I(1);one[0]=1;
hit:=find j,x of one[0:2]:x>0;
safeAny:=any x of one[0:2]:x>0;
safeAll:=all x of one[0:2]:x==0;
!hit,safeAny,safeAll;
'''
        self.native(src,b'1\n4\n0\n3\n1\n8\n3\n0\n-1\n1\n-1\n2\n0\n3\n1\n2\n0\ntrue\nfalse\n')
        self.native('using a:=I(1);x:=count v of a[0:2]:v==0;!x;',b'',70,modes=('2',))
        self.native('using a:=I(1);x:i=sum of a[-1:0];!x;',b'',70,modes=('2',))
        self.native('using a:=I(1);x:i=sum of a[-9:-10];!x;',b'0\n',modes=('2',))

    def test_snapshot_before_effects_and_statement_writes(self):
        src=''' :names
@1:change(a:I,j){!100+j;a[j]=a[j]+10;^a[j];}
using a:I=map j in 3:j+1;
first:i=sum j,x of a:change(a,j)+x;!first,a[0],a[2];
second:i=sum j,x of a:x+change(a,j)+x;!second,a[0],a[2];
for j,x of a{?j<2:a[j+1]=x+1;!x;}
using b:I=map j,x of a{x2:=x+1;?j<2:a[j+1]=x2+1;yield x;};
!b[0],b[1],b[2],a[2];
using c:I=filter j,x of a:change(a,j)>0:x;!c[0],c[1],c[2],a[0];
'''
        self.native(src,b'100\n101\n102\n42\n11\n13\n100\n101\n102\n138\n21\n23\n21\n22\n23\n21\n23\n25\n25\n100\n101\n102\n21\n23\n25\n31\n')

    def test_projected_extrema_ties_float_and_generic(self):
        src=''' :names
@1:score(x){!x;^x%2;}
@<i:2,d:3>:total(v:a)t=sum x of v:x
@<i:4,d:5,b:6>:copy(v:a)a=map x of v:x
using a:I=map j in 4:j;
best:=top x of a:score(x);worst:=bottom j,x of a[1:4]:score(x);!best,worst;
using d1:=D(5);d1[0]=-0.0;d1[1]=0.0;d1[2]=0.0/0.0;d1[3]=1.0/0.0;d1[4]=-1.0/0.0;
b:=bottom of d1[0:2];t:=top of d1[2:5];p:=top x of d1:x;!b,t,p;
using x:=copy.d(d1);!1.0/x[0]<0.0,x[2]!=x[2];
using flags:=B(2);flags[0]=T;using f2:=copy.b(flags);allTrue:=all flag of f2:flag;!allTrue,total.i(a);
'''
        self.native(src,b'0\n1\n2\n3\n1\n2\n3\n1\n2\n0\n2\n3\ntrue\ntrue\nfalse\n6\n')

    def test_fold_scan_filter_map_project_and_return(self):
        src=''' :names
@1:mark(x){!x;^x;}
@2:first(a:I){for x of a:^x;^-1;}
@3:own(a:I)I=map j,x of a{using t:=I(1);t[0]=x+j;yield t[0];}
using a:I=map j in 5:j+1;
s:i=fold acc=mark(10),j,x of a[mark(1):mark(4)]:acc+x+j;!s;
using running:I=scan acc=0,x of a:acc+x;!running[0],running[4];
using filtered:I=filter j,x of a:x%2==0:x+j;!l(filtered),filtered[0],filtered[1];
using b:=own(a);!b[0],b[4],first(a);
using nested:I=map x of a:sum of a[0:x];!nested[0],nested[4];
using v:=I(0);!first(v);
'''
        self.native(src,b'10\n1\n4\n25\n1\n15\n2\n3\n7\n1\n9\n1\n1\n15\n-1\n')

    def test_project_old_source_suffix_and_manual_mode(self):
        (self.d/'app.cicada').write_text(':names\n:use util;\nusing a:I=map j in 3:j;!util.total(a);')
        (self.d/'util.nr').write_text(':names @1:total(v:I)i=sum x of v:x')
        p=self.d/'app.nproj';p.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.cicada'},
            'util':{'id':1,'file':'util.nr','exports':{'total':1}}}}))
        wire=self.d/'app.nb';self.cli('pack',p,*OWN,'-o',wire)
        for opt in ('0','2','3','s'):
            images=[]
            for src in (p,wire):
                exe=self.d/'app';self.cli('build',src,*OWN,'-O'+opt,'-o',exe)
                self.assertEqual(subprocess.check_output([exe]),b'3\n');images.append(exe.read_bytes())
            self.assertEqual(*images)
        manual=self.d/'manual.cicada';manual.write_text('a:I=map j in 4:j;for j,x of a:a[j]=x+1;s:i=sum of a;!s;f(a);')
        for mode in ('manual','checked'):
            self.assertEqual(self.cli('run',manual,'--ownership',mode).stdout,b'10\n')

if __name__=='__main__':unittest.main()

