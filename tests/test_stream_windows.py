"""Complete blocks, adjacent snapshots and quotient/remainder declaration."""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

import ai_context as ac
import declarative
import niral as nr
import test_reductions as r

CLI=r.ROOT/'cicada.py'
OWN=('--ownership','checked')


def wire(src):return nr.pack(r.parse(src))


class StreamFrontend(unittest.TestCase):
    def test_divmod_lowers_to_one_integer_quotient(self):
        a='a:=19;b:=4;q,r:=divmod of a,b;!q,r;'
        b='a:=19;b:=4;q:i=a/b;r:i=a-q*b;!q,r;'
        self.assertEqual(wire(a),wire(b))
        a=':names @1:mark(x)i=x q,r:=divmod of mark(19),mark(4);!q,r;'
        b=':names @1:mark(x)i=x x:i=mark(19);y:i=mark(4);q:i=x/y;r:i=x-q*y;!q,r;'
        self.assertEqual(wire(a),wire(b))
        self.assertEqual(wire('q,r:i=divmod of 19,4;!q,r;'),wire('q,r:=divmod of 19,4;!q,r;'))

    def test_contextual_old_names_and_malformed_forms(self):
        src=''' :names
@1:adjacent(x)i=x+1
@2:blocks(x,y)i=x+y
@3:divmod(x)i=x-1
adjacent,blocks:=2;divmod:=3;
for j in adjacent(2):!j;
using a:I=map j in blocks(2,3):divmod(j);
!divmod(adjacent),l(a);
'''
        fs=r.parse(src);self.assertNotIn('divmod',fs[-1].shortcuts)
        self.assertEqual(declarative.used_forms(nr.Parser(src).ts),['for','map'])
        bad=[
            'q,r,s:=divmod of 5,2;', 'q,r:d=divmod of 5,2;',
            'q,r:=divmod of 5.0,2;', 'q,r:=divmod of 5,T;',
            'q,q:=divmod of 5,2;', 'q,r:=divmod of 5;',
            'q,r:=divmod of 5,2,3;', 'q:=divmod of 5,2;',
            'using a:=I(2);for p,x in adjacent(a){p=0;}',
            'using a:=I(2);for j,p,x in adjacent(a){j=1;}',
            'using a:=I(2);for j,p,x in adjacent(a){x=1;}',
            'a:=I(2);for p,x in adjacent(a){a=I(1);}f(a);',
            'using a:=I(2);for p,p in adjacent(a){!p;}',
            'using a:=I(2);for p,x in adjacent(a){!p;}!x;',
            'using a:=r(ii)(1,2);for p,x in adjacent(a){!p,x;}',
            'x:=3;for p,x in adjacent(x){!p;}',
            'using a:=I(2);for lo,hi in blocks(a,2.5){!lo,hi;}',
            'using a:=I(2);for lo,hi in blocks(a,2){hi=3;}',
            'a:=I(2);for lo,hi in blocks(a,2){a=I(1);}f(a);',
            'using a:=I(2);for lo,hi in blocks(a,2){!lo;}!hi;',
            'using a:=I(3);using b:=map p,x in adjacent(a):x;',
            'using a:=I(3);using b:D=map p,x in adjacent(a):x;',
            'using a:=I(3);using b:I=map lo,hi in blocks(a,2){^0;yield hi-lo;};',
            'using a:=I(3);using b:I=map p,x in adjacent(a){p=0;yield x;};',
            'using a:=I(3);using b:I=map j,lo,hi in blocks(a,2){j=2;yield hi;};',
            'using a:=I(3);using b:I=map p,x in adjacent(a){f(a);yield x;};',
            'using a:=I(3);for p,x in adjacent(a){f(a);}',
        ]
        for text in bad:
            with self.subTest(text=text),self.assertRaises(nr.Error):r.parse(text)

    def test_precise_used_form_context_and_literal_patch(self):
        src=''' :names
@1:report(v:I){width:=2;using a:I=map lo,hi in blocks(v,width):sum of v[lo:hi];^l(a);}
@2:change(v:I){total:=0;for p,x in adjacent(v){total+=x-p;}^total;}
@3:split(n){q,r:=divmod of n,3;^q+r;}
'''
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'app.cicada';p.write_text(src)
            for guide in ('compact','full'):
                q=json.loads(subprocess.check_output([sys.executable,CLI,'ai-context',p,*OWN,'--target','report','--mode','literal','--json','--model-payload','--guide',guide]))
                self.assertIn('blocks(A,w)',q['model_text'])
                self.assertIn('Stream map',q['model_text'])
                self.assertIn('stream_map',q['units'][0]['shortcuts'])
                self.assertNotIn('adjacent(A)',q['model_text'])
                self.assertNotIn('divmod of a,b',q['model_text'])
            args=[sys.executable,CLI,'patch',p,'report',*OWN,'--expect-context',q['snapshot_sha256'],'--expect',q['targets'][0]['sha256'],'--literal-only','--replace']
            self.assertNotEqual(subprocess.run(args+['["blocks","adjacent"]'],capture_output=True).returncode,0)
            self.assertEqual(p.read_text(),src)
            self.assertEqual(subprocess.run(args+['["width:=2","width:=3"]'],capture_output=True).returncode,0)
            self.assertEqual(p.read_text(),src.replace('width:=2','width:=3'))
            c=ac.Context(nr,[p],'checked')
            for target,present,absent in [('change','adjacent(A)','blocks(A,w)'),('split','divmod of a,b','adjacent(A)')]:
                q=c.packet('slice',c.targets([target]),'interface',guide='compact')['model_text']
                self.assertIn(present,q);self.assertNotIn(absent,q)


@unittest.skipUnless(r.HOST,'direct Linux x86-64')
class StreamRuntime(unittest.TestCase):
    setUp,cli,native=r.ReductionRuntime.setUp,r.ReductionRuntime.cli,r.ReductionRuntime.native

    def test_signed_divmod_once_and_traps(self):
        src=''' :names
@1:mark(x){!x;^x;}
@2:pair(a,b){q,r:=divmod of a,b;!q,r;^0;}
q,r:=divmod of mark(-19),mark(4);!q,r;
'''
        want=[-19,4,-4,-3]
        limit=1<<63
        vals=[(-limit,1),(-limit,2),(-limit,limit-1),(-limit,-limit),(limit-1,-limit),(limit-1,-1),(0,-1),(-1,-limit),(-19,-4),(19,-4)]
        rng=random.Random(261225)
        vals += [(rng.randrange(-limit,limit),rng.choice([-1,1])*rng.randrange(1,limit)) for _ in range(80)]
        for a,b in vals:
            q=abs(a)//abs(b)*(-1 if (a<0)!=(b<0) else 1);rr=a-q*b
            src+=f'pair({a},{b});\n';want.extend((q,rr))
        self.native(src,''.join(f'{x}\n' for x in want).encode())
        self.native(':names @1:mark(x){!x;^x;}q,r:=divmod of mark(7),mark(0);!q,r;',b'7\n0\n',70,modes=('0','2','3','s'))
        self.native(':names @1:mark(x){!x;^x;}q,r:=divmod of mark(-9223372036854775808),mark(-1);!q,r;',b'-9223372036854775808\n-1\n',70,modes=('0','2','3','s'))

    def test_adjacent_mutation_once_empty_and_generics(self):
        src=''' :names
@<i:1,d:2,b:3>:right(v:a)a=map p,x in adjacent(v):x
using a:I=map j in 5:j;
for j,p,x in adjacent(a){
 !j,p,x;
 ?j<4:a[j+1]=x+10;
 a[j]=x+100;
}
for x of a:!x;
using b:I=map j,p,x in adjacent(a):x-p;
for x of b:!x;
using c:I=map j,p,x in adjacent(a){using z:=I(1);z[0]=x-p+j;yield z[0];};
for x of c:!x;
using d:=D(2);d[0]=-0.0;d[1]=3.5;
for p,x in adjacent(d){!1.0/p<0.0,x;}
using dd:=right.d(d);!l(dd),dd[0];
using bools:=B(2);bools[0]=T;bools[1]=F;
using bb:=right.b(bools);!l(bb),bb[0];
using empty:=I(0);using single:=I(1);for p,x in adjacent(empty){!1/0;}for p,x in adjacent(single){!1/0;}
using ee:I=map p,x in adjacent(empty):1/0;using one:=right.i(single);!l(ee),l(one);
'''
        expected=[1,0,1,2,1,11,3,11,21,4,21,31,0,101,111,121,131,101,10,10,10,102,12,13,14,'true','3.5',1,'3.5',1,'false',0,0]
        self.native(src,''.join(f'{x}\n' for x in expected).encode())

    def test_blocks_width_once_tail_nested_map_and_aggregate(self):
        src=''' :names
@1:mark(x){!x;^x;}
@<i:2,d:3,b:4>:first(v:a)a=map lo,hi in blocks(v,2):v[lo]
using a:I=map j in 8:j;
for j,lo,hi in blocks(a,mark(3)){!j,lo,hi;}
for lo,hi in blocks(a,mark(0)){!1/0;}
for lo,hi in blocks(a,mark(-1)){!1/0;}
for lo,hi in blocks(a,mark(9223372036854775807)){!1/0;}
using sums:I=map lo,hi in blocks(a,mark(3)):sum of a[lo:hi];!l(sums),sums[0],sums[1];
using b:I=map j,lo,hi in blocks(a,3){using t:=I(1);t[0]=j+hi-lo;yield t[0];};!b[0],b[1];
using d:=D(3);d[0]=1.5;d[1]=2.5;d[2]=3.5;using dd:=first.d(d);!l(dd),dd[0];
using bools:=B(3);bools[0]=T;using bb:=first.b(bools);!l(bb),bb[0];
using ii:=first.i(a);!l(ii),ii[3];
using rec:=r(idb)(7,1.5,T);for j,lo,hi in blocks(rec,2){!j,lo,hi;}
using empty:=I(0);using e:I=map lo,hi in blocks(empty,2):1/0;
using z:I=map lo,hi in blocks(a,-1):1/0;!l(e),l(z);
'''
        expected=[3,0,0,3,1,3,6,0,-1,9223372036854775807,3,2,3,12,3,4,1,'1.5',1,'true',4,6,0,0,2,0,0]
        self.native(src,''.join(f'{x}\n' for x in expected).encode())

    def test_early_return_and_modules(self):
        self.native(''' :names
@1:adj(v:I){using scratch:=I(1);for j,p,x in adjacent(v){using local:=I(1);local[0]=p+x+j;^local[0];}^scratch[0];}
@2:part(v:I){using scratch:=I(1);for lo,hi in blocks(v,2){using local:=I(1);local[0]=hi-lo;^local[0];}^scratch[0];}
using values:I=map j in 5:j;using empty:=I(0);!adj(values),part(values),adj(empty),part(empty);
''',b'2\n2\n0\n0\n')
        (self.d/'main.cicada').write_text(':names\n:use lib;\n!lib.report(7);')
        (self.d/'lib.cicada').write_text(':names\n@1:report(n){using a:I=map j in n:j;total:=0;for p,x in adjacent(a){q,r:=divmod of x,2;total+=q+r+p;}using b:I=map lo,hi in blocks(a,2):sum of a[lo:hi];^total+b[2];}')
        proj=self.d/'app.nproj';proj.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'main.cicada'},'lib':{'id':1,'file':'lib.cicada','exports':{'report':1}}}}))
        packed=self.d/'app.nb';self.cli('pack',proj,*OWN,'-o',packed)
        for opt in '023s':
            images=[]
            for f in (proj,packed):
                exe=self.d/'app';self.cli('build',f,*OWN,'-O'+opt,'-o',exe)
                self.assertEqual(subprocess.check_output([exe]),b'36\n')
                images.append(exe.read_bytes())
            self.assertEqual(*images)


if __name__=='__main__':unittest.main()
