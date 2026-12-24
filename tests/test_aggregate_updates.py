"""Seeded extrema and predicate runs: ordered side effects, packed AST, ownership."""
import json
from pathlib import Path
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


class UpdateFrontend(unittest.TestCase):
    def test_equivalent_lowering_and_contextual_names(self):
        prefix='best,idx,streak,events,longest:=0;for j in 8{'
        suffix='}!best,idx,streak,events,longest;'
        pairs=[
            ('top best:j;', '?j>best{best=j;}'),
            ('bottom best:j;', '?j<best{best=j;}'),
            ('top best,idx:j,j+1;', '?j>best{best=j;idx=j+1+0;}'),
            ('bottom best,idx:3-j,j;','{score:=3-j;?score<best{best=score;idx=j+0;}}'),
            ('runs streak,events,longest:j%3!=0;',
             '?j%3!=0{events+=i(streak==0);streak+=1;?streak>longest{longest=streak;}}:{streak=0;}'),
            ('runs streak,events,longest:0<j<4{!events,streak,longest;}',
             '?0<j<4{events+=i(streak==0);streak+=1;?streak>longest{longest=streak;}!events,streak,longest;}:{streak=0;}'),
        ]
        for short,long in pairs:
            with self.subTest(short=short):self.assertEqual(wire(prefix+short+suffix),wire(prefix+long+suffix))
        for kw in ('top','bottom','runs'):
            old=f':names @1:{kw}(x)i=x+1 {kw}:=3;{kw}+=1;!{kw}({kw});'
            fs=r.parse(old);self.assertFalse(set(fs[-1].shortcuts)&{kw+'_update','runs_update'})
            self.assertEqual(declarative.used_forms(nr.Parser(old).ts),[])
        r.parse(':names @<i:1,d:2>:seeded(base:t,xs:a)t{for v of xs{top base:v;}^base;}')

    def test_wrong_types_distinct_targets_and_ownership(self):
        bad=[
            'best:=0;top best:1.0;', 'best:=F;top best:T;',
            'best:=0;idx:=0.0;top best,idx:1,2;',
            'best:=0;idx:=0;top best,idx:1,2.0;',
            'best:=0;top best,best:1,0;',
            'best:=0;top best,missing:1,0;',
            'best,idx:=0;top best,idx:1;',
            'best:=0;top best:1,2;',
            'best,idx:=0;top best,idx:1,2,3;',
            'using a:=I(1);top a:0;',
            'best:=0;for j in 3{top j:best;}',
            'best:=0;for j in 3{top best,j:2,0;}',
            's,n,m:=0;runs s,n,m:1;',
            's:=0.0;n,m:=0;runs s,n,m:T;',
            's,m:=0;n:=0.0;runs s,n,m:F;',
            's,n:=0;m:=0.0;runs s,n,m:T;',
            's,n:=0;runs s,n,s:T;',
            's,n:=0;runs s,n:T;',
            's,n,m:=0;runs s,n,m,n:T;',
            's,n,m:=0;for j in 2{runs s,n,j:T;}',
            'using a:=I(3);s,n,m:=0;for j,x in rolling(a,2){runs s,n,m:x>0{a[0]=1;}}',
            'using a:=I(3);s,n,m:=0;for j,x in rolling(a,2){runs s,n,m:x>0{f(a);}}',
            's,n,m:=0;runs s,n,m:T{z:=1;}!z;',
            's,n,m:=0;runs s,n,m:T{using a:=I(1);}!a[0];',
        ]
        for src in bad:
            with self.subTest(src=src),self.assertRaises(nr.Error):r.parse(src)

    def test_used_cards_and_guarded_literal_patch(self):
        src=''' :names
@1:report(v:I){cut:=2;best,idx,streak,events,longest:=0;for j,x of v{top best,idx:x,j;runs streak,events,longest:x>cut;}^events;}
@2:old(v:I)i=bottom of v
'''
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'report.cicada';p.write_text(src)
            for guide in ('compact','full'):
                q=json.loads(subprocess.check_output([sys.executable,CLI,'ai-context',p,*OWN,'--target','report','--mode','literal','--json','--model-payload','--guide',guide]))
                self.assertTrue(q['literal_only'])
                self.assertIn('top_update',q['units'][0]['shortcuts'])
                self.assertIn('runs_update',q['units'][0]['shortcuts'])
                self.assertIn('top best,idx:E,J',q['model_text'])
                self.assertIn('runs streak,events,longest:P;',q['model_text'])
                self.assertNotIn('bottom of',q['model_text'])
                self.assertNotIn('top j in',q['model_text'])
                self.assertNotIn('bottom best',q['model_text'])
            args=[sys.executable,CLI,'patch',p,'report',*OWN,'--expect-context',q['snapshot_sha256'],'--expect',q['targets'][0]['sha256'],'--literal-only','--replace']
            self.assertNotEqual(subprocess.run(args+['["top","bottom"]'],capture_output=True).returncode,0)
            self.assertEqual(p.read_text(),src)
            self.assertEqual(subprocess.run(args+['["cut:=2","cut:=3"]'],capture_output=True).returncode,0)
            self.assertEqual(p.read_text(),src.replace('cut:=2','cut:=3'))
            c=ac.Context(nr,[p],'checked')
            old=c.packet('slice',c.targets(['old']),'interface',guide='compact')['model_text']
            self.assertNotIn('runs streak',old);self.assertNotIn('top best',old)


@unittest.skipUnless(r.HOST,'direct Linux x86-64')
class UpdateRuntime(unittest.TestCase):
    setUp,cli,native=r.ReductionRuntime.setUp,r.ReductionRuntime.cli,r.ReductionRuntime.native

    def test_extrema_once_strict_late_index_and_seed(self):
        src=''' :names
@1:score(j){!10+j;^j%3;}
@2:tag(j,best){!20+j,best;^100+j;}
best:=-1;idx:=-10;
for j in 6{top best,idx:score(j),tag(j,best);}
!best,idx;
low:=4;where:=999;for j in 4{bottom low,where:score(j),tag(j,low);}
!low,where;
top best,idx:2,1/0;bottom low,where:0,1/0;
!best,idx,low,where;
for j in -1{top best,idx:1/0,1/0;}
!best,idx;
'''
        want=[10,20,0,11,21,1,12,22,2,13,14,15,2,102,
              10,20,0,11,12,13,0,100,2,102,0,100,2,102]
        self.native(src,''.join(f'{x}\n' for x in want).encode())

    def test_run_once_short_circuit_updates_and_overflow(self):
        src=''' :names
@1:mark(j){!10+j;^j;}
s,n,m:=0;for j in 9{runs s,n,m:mark(j)%4!=0{!s,n,m;}}
!s,n,m;
s=2;n=5;m=4;runs s,n,m:T;runs s,n,m:T;!s,n,m;
runs s,n,m:F;runs s,n,m:T;!s,n,m;
runs s,n,m:0<mark(2)<3{!99;}
runs s,n,m:0<mark(-1)<1/0{!98;}
s=9223372036854775807;n=9223372036854775807;m=0;runs s,n,m:T;!s,n,m;
s=0;runs s,n,m:T;!s,n,m;
'''
        want=[10,11,1,1,1,12,2,1,2,13,3,1,3,14,15,1,2,3,16,2,2,3,17,3,2,3,18,0,2,3,
              4,5,4,1,6,4,12,99,9,-9223372036854775808,9223372036854775807,0,1,-9223372036854775808,1]
        self.native(src,''.join(f'{x}\n' for x in want).encode())
        self.native('using a:=I(1);v:=0;top v:a[1];',b'',70,modes=('2',))
        self.native('using a:=I(1);s,n,m:=0;runs s,n,m:a[1]>0;',b'',70,modes=('2',))

    def test_float_nan_signed_zero_and_generic(self):
        src=''' :names
@<i:1,d:2>:seeded(best:t,v:a)t{for x of v{top best:x;}^best;}
best:=-0.0;idx:=99;top best,idx:0.0,1;!1.0/best<0.0,idx;
low:=0.0;where:=99;bottom low,where:-0.0,1;!1.0/low>0.0,where;
nan:=0.0/0.0;top best,idx:nan,1/0;bottom low,where:nan,1/0;!idx,where;
top nan:4.0;!nan!=nan;bottom nan:-4.0;!nan!=nan;
using data:=D(3);data[0]=1.0;data[1]=0.0/0.0;data[2]=3.5;!seeded.d(2.0,data);
using ints:=I(2);ints[0]=-1;ints[1]=2;!seeded.i(0,ints);
'''
        self.native(src,b'true\n99\ntrue\n99\n99\n99\ntrue\ntrue\n3.5\n2\n')

    def test_using_and_module_source_packed_all_modes(self):
        self.native(''' :names
@1:owned(flag:b){s,n,m:=0;using a:=I(1);runs s,n,m:flag{using b:=I(4);b[0]=7;^b[0]+s;}^a[0];}
!owned(T),owned(F);''',b'8\n0\n')
        (self.d/'main.cicada').write_text(':names\n:use lib;\n!lib.report(6);')
        (self.d/'lib.cicada').write_text(':names\n@1:report(n){best,idx,s,c,m:=0;for j in n{top best,idx:j,j;runs s,c,m:j>2;}^best+idx+s+c+m;}')
        proj=self.d/'app.nproj';proj.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'main.cicada'},'lib':{'id':1,'file':'lib.cicada','exports':{'report':1}}}}))
        wire=self.d/'app.nb';self.cli('pack',proj,*OWN,'-o',wire)
        for opt in '023s':
            images=[]
            for f in (proj,wire):
                exe=self.d/'app';self.cli('build',f,*OWN,'-O'+opt,'-o',exe)
                self.assertEqual(subprocess.check_output([exe]),b'17\n')
                images.append(exe.read_bytes())
            self.assertEqual(*images)


if __name__=='__main__':unittest.main()
