"""Contextual Cicada scalar queries: frontend, ordered effects, native and packets."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

import ai_context as ac
import declarative as dc
import niral as nr
import test_reductions as common

EXAMPLE=common.ROOT/'examples'/'readings.cicada'
OWN=('--ownership','checked')

class QueryFrontend(unittest.TestCase):
    def test_canonical_extrema_identical_wire_and_ordinary_names(self):
        for new,old in (('top','argmax'),('bottom','argmin')):
            for src in (':names @<i:1,d:2>:pick(a:a)i=KEY j in l(a):a[j]',
                        ':names @1(n:i)i{^KEY j in -3,n:j;}',
                        'x:=KEY j in 3:j;!x;'):
                self.assertEqual(nr.pack(common.parse(src.replace('KEY',new))),
                                 nr.pack(common.parse(src.replace('KEY',old))))
        for word in ('top','bottom','count','any','all','clamp','argmax','argmin'):
            src=f':names @1:{word}(x:i)i=x+1 @0()i{{{word}:=3;^{word}({word});}}'
            common.parse(src)
            self.assertEqual(dc.used_forms(nr.Parser(src).ts),[])
        for word in ('top','bottom','count','any','all'):
            with self.subTest(word=word),self.assertRaises(nr.Error):
                common.parse(f'x:={word} j in 2.5:j;')
        for src in ('x:=count j in 5:j;', 'x:=any j in 5:j;',
                    'x:=all j in 4:0;', 'x:b=count j in 3:T;',
                    'x:i=any j in 0:T;', 'x:d=all j in 4:T;',
                    'x:=top j in 1:T;', 'x:d=bottom j in 1:j;',
                    'x:=clamp of 0,1.0,3;', 'x:=clamp of T,F,T;',
                    'x:=count j in 3:T;!j;', 'x:=any j in j:T;',
                    'x:=0;x:=count j in 3:T;',
                    'x:=count j in 1:top j in 2:j;'):
            with self.subTest(src=src),self.assertRaises(nr.Error):common.parse(src)

    def test_precise_edit_guidance_and_stale_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'edit.cicada'
            p.write_text(':names\n@1:pick(n:i)i=top j in n:j\n@2:older(n:i)i=argmin j in n:j\n')
            c=ac.Context(nr,[p],'checked')
            for mode in ('slice','focused','whole'):
                q=c.packet(mode,c.targets(['pick']),'interface')
                card=q['model_text']
                self.assertIn('index, not the value',card)
                self.assertNotIn('argmax',card);self.assertNotIn('bottom',card)
                if mode=='slice':self.assertNotIn('argmin',card)
            q=c.packet('slice',c.targets(['pick']),'interface')
            args=[sys.executable,common.ROOT/'cicada.py','patch',p,'pick',*OWN,
                  '--expect-context',c.snapshot_sha,'--expect',q['targets'][0]['sha256'],
                  '--replace','["top","bottom"]']
            first=subprocess.run(args,capture_output=True);self.assertEqual(first.returncode,0,first.stderr)
            self.assertNotEqual(subprocess.run(args,capture_output=True).returncode,0)
            c=ac.Context(nr,[p],'checked');text=c.packet('slice',c.targets(['pick']),'interface')['model_text']
            self.assertIn('bottom j in [lo,]hi:E',text);self.assertNotIn('top j in',text)
            for w in ('count','any','all','clamp'):
                x=f'{w} j in 3:T' if w!='clamp' else 'clamp of 0,1,2'
                card=dc.card(dc.used_forms(nr.Parser('x:='+x+';').ts))
                self.assertIn(w,card);self.assertNotIn('argmax',card);self.assertNotIn('top j in',card)

@unittest.skipUnless(common.HOST,'direct Linux x86-64')
class QueryRuntime(unittest.TestCase):
    setUp,cli,native=(common.ReductionRuntime.setUp,common.ReductionRuntime.cli,
                      common.ReductionRuntime.native)

    def test_queries_short_circuit_visits_bounds_once_and_empties(self):
        src=''' :names
@1:bound(x:i)i{!100+x;^x;}
@2:pos(x:i)b{!x;^x>0;}
total:=count j in bound(-1),bound(3):pos(j);!total;
found:=any j in bound(-1),bound(3):pos(j);!found;
ok:=all j in bound(-1),bound(3):pos(j);!ok;
empty:=count j in bound(3),bound(2):pos(j);!empty;
emptyAny:=any j in bound(2),bound(2):pos(j);!emptyAny;
emptyAll:=all j in bound(3),bound(-1):pos(j);!emptyAll;
using a:=I(1);a[0]=1;
safeAny:=any j in 2:a[j]>0;safeAll:=all j in 2:a[j]<0;!safeAny,safeAll;
high:=count j in 9223372036854775805,9223372036854775807:T;!high;
'''
        self.native(src,b'99\n103\n-1\n0\n1\n2\n2\n99\n103\n-1\n0\n1\ntrue\n99\n103\n-1\nfalse\n103\n102\n0\n102\n102\nfalse\n103\n99\ntrue\ntrue\nfalse\n2\n')
        for q,op in (('count','>'),('any','<'),('all','>')):
            self.native(f'using a:=I(1);a[0]=1;x:={q} j in 2:a[j]{op}0;!x;',b'',70,modes=('2',))

    def test_scalar_clamp_evaluation_signed_zero_nan_and_generics(self):
        src=''' :names
@1:mark(x:i)i{!x;^x;}
@<i:2,d:3>:cap(x:t,lo:t,hi:t)t=clamp of x,lo,hi;
z:=clamp of mark(4),mark(0),mark(3);!z,cap.i(-3,-1,4),cap.i(2,4,1);
a:=cap.d(-0.0,0.0,2.0);!1.0/a<0.0;
b:=cap.d(0.0,-1.0,-0.0);!1.0/b>0.0;
nan:=0.0/0.0;c:=cap.d(nan,1.0,2.0);!c!=c,cap.d(0.0,nan,2.0),cap.d(3.0,-1.0,nan);
'''
        self.native(src,b'4\n0\n3\n3\n-1\n1\ntrue\ntrue\ntrue\n0\n3\n')

    def test_example_and_project_new_old_byte_identity(self):
        self.native(EXAMPLE.read_text(),b'2\n0\n3\ntrue\nfalse\n8\n')
        mod=self.d/'util.cicada';proj=self.d/'readings.nproj'
        (self.d/'main.cicada').write_text(':names\n:use util;\n!util.best(4),util.worst(4),util.test(3);')
        proj.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'main.cicada'},
            'util':{'id':1,'file':'util.cicada','exports':{'best':1,'worst':2,'test':3}}}}))
        outputs=[]
        for high,low in (('top','bottom'),('argmax','argmin')):
            mod.write_text(f':names @1:best(n:i)i={high} j in n:j%2 @2:worst(n:i)i={low} j in n:j%2 @3:test(n:i)b{{^any j in n:j>1;}}')
            wire=self.d/'project.nb';self.cli('pack',proj,*OWN,'-o',wire)
            row=[wire.read_bytes()]
            for flag in ('-O0','-O2','-O3','-Os'):
                for f in (proj,wire):
                    exe=self.d/'project';self.cli('build',f,*OWN,flag,'-o',exe)
                    row.append(exe.read_bytes());self.assertEqual(subprocess.check_output([exe]),b'1\n0\ntrue\n')
                self.assertEqual(row[-1],row[-2])
            outputs.append(row)
        self.assertEqual(*outputs)

if __name__=='__main__':unittest.main()

