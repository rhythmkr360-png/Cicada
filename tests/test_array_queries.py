"""Find, scan, filter: ordered effects, exact owned length and compatibility."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
import ai_context as ac
import declarative as dc
import niral as nr
import test_reductions as r

CLI=r.ROOT/'cicada.py'
OWN=('--ownership','checked')

class ArrayQueryFrontend(unittest.TestCase):
    def test_contextual_words_and_types(self):
        for word in ('find','scan','filter'):
            text=f':names @1:{word}(x:i)i=x+1 @0()i{{{word}:=3;^{word}({word});}}'
            r.parse(text)
            self.assertEqual(dc.used_forms(nr.Parser(text).ts),[])
        for good in (':names @<i:1,d:2,b:3>:pick(v:a,seed:t)a=scan acc=seed,j in l(v):v[j]',
                     ':names @<i:1,d:2,b:3>:pick(v:a)a=filter j in l(v):T:v[j]',
                     ':names @1(n:i)i=find j in n:j%2==0',
                     ':names @1(n:i)I=filter j in n:j>0:j',
                     ':names @1(n:i)I{^scan acc=0,j in n:acc+j;}'):
            r.parse(good)
        bad=[
            'x:b=find j in 3:T;', 'x:=find j in 3:j;', 'x:=find j in 1.0:T;',
            'x:=find j in 2:j==0;!j;', 'x:=find j in j:T;',
            'a:=scan acc=0,j in 3:acc+j;', 'a:=filter j in 3:T:j;',
            'a:i=scan acc=0,j in 3:acc+j;', 'a:i=filter j in 3:T:j;',
            'using a:D=scan acc=0,j in 3:acc;', 'using a:D=scan acc=0.0,j in 3:j;',
            'using a:I=scan acc=0,j in 1,3:acc+j;', 'using a:I=scan acc=0,acc in 3:acc;',
            'using a:I=scan acc=j,j in 3:acc;', 'using a:I=scan acc=0,j in acc:acc;',
            'using a:I=scan acc=0,j in 3:acc;!acc;', 'using a:I=scan acc=0,j in 3:acc;!j;',
            'using a:I=filter j in 3:j:j;', 'using a:D=filter j in 3:T:j;',
            'using a:I=filter j in 3:T:I(1);','using a:I=filter j in 1,2:T:j;',
            'using a:I=filter j in 2:T:j;!j;', 'a:I=filter j in 3:T:j;',
            'using a:I=filter j in 3:T:j;f(a);',
            'using a:I=scan acc=0,j in 3:acc;^a;' # script returns i, not array
        ]
        for text in bad:
            with self.subTest(text=text),self.assertRaises(nr.Error):r.parse(text)

    def test_context_cards_and_patch_snapshot(self):
        samples={
            'find':('i','find j in n:j>2'),
            'scan':('I','scan acc=0,j in n:acc+j'),
            'filter':('I','filter j in n:j>2:j')
        }
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'main.cicada'
            p.write_text(':names\n'+''.join(
                f'@{i+1}:{word}(n:i){ty}={form}\n'
                for i,(word,(ty,form)) in enumerate(samples.items())))
            c=ac.Context(nr,[p],'checked')
            for word in samples:
                target=c.targets([word])
                for mode in ('slice','focused','whole'):
                    packet=c.packet(mode,target,'interface')
                    self.assertIn(samples[word][1],packet['model_text'])
                    if mode=='slice':
                        for other in samples:
                            if other!=word:self.assertNotIn(samples[other][1],packet['model_text'])
            packet=c.packet('slice',c.targets(['filter']),'interface')
            args=[sys.executable,CLI,'patch',p,'filter',*OWN,'--expect-context',c.snapshot_sha,
                  '--expect',packet['targets'][0]['sha256'],'--replace','["j>2:j","j>3:j"]']
            q=subprocess.run(args,capture_output=True)
            self.assertEqual(q.returncode,0,q.stderr)
            self.assertIn('filter j in n:j>3:j',p.read_text())
            self.assertNotEqual(subprocess.run(args,capture_output=True).returncode,0)
            for word,(ty,form) in samples.items():
                forms=dc.used_forms(nr.Parser(':names @1(n:i)'+ty+'='+form).ts)
                self.assertEqual(forms,[word]);self.assertIn(word,dc.card(forms))

@unittest.skipUnless(r.HOST,'direct Linux x86-64')
class ArrayQueryRuntime(unittest.TestCase):
    setUp,cli,native=r.ReductionRuntime.setUp,r.ReductionRuntime.cli,r.ReductionRuntime.native

    def test_find_bounds_order_short_circuit_and_minus_one(self):
        src=''' :names
@1:bound(x:i)i{!100+x;^x;}
@2:pred(x:i)b{!x;^x==-1;}
q:=find j in bound(-2),bound(3):pred(j);!q;
q2:=find j in bound(0),bound(3):pred(j);!q2;
q3:=find j in bound(3),bound(2):pred(j);!q3;
edge:=find j in 9223372036854775806,9223372036854775807:T;!edge;
using v:=I(1);v[0]=1;r:=find j in 2:v[j]>0;!r;
'''
        self.native(src,b'98\n103\n-2\n-1\n-1\n100\n103\n0\n1\n2\n-1\n103\n102\n-1\n9223372036854775806\n0\n')
        self.native('using a:=I(1);x:=find j in 2:a[j]>0;!x;',b'',70,modes=('2',))

    def test_scan_seed_order_empty_bool_float_generic_and_wrap(self):
        src=''' :names
@1:mark(x:i)i{!x;^x;}
@2:term(acc:i,j:i)i{!100+j;^acc+j;}
@<i:3,d:4,b:5>:values(v:a,seed:t)a=scan acc=seed,j in l(v):v[j]
using v:I=scan acc=mark(2),j in mark(3):term(acc,j);
!l(v),v[0],v[1],v[2];
using empty:I=scan acc=mark(8),j in mark(0):1/0;
!l(empty);
using b:B=scan acc=F,j in 3:!acc;!b[0],b[1],b[2];
using wrapped:I=scan acc=9223372036854775807,j in 2:acc+1;
!wrapped[0],wrapped[1];
using floats:=D(3);floats[0]=1e16;floats[1]=1.0;floats[2]=-1e16;
using sums:D=scan acc=0.0,j in 3:acc+floats[j];!sums[2]==0.0;
using a:=values.i(v,0);using z:=values.b(b,T);
using w:=values.d(floats,0.0);!a[2],z[1],w[2]==floats[2];
'''
        # Decimal spelling avoids relying on host scientific literal syntax.
        src=src.replace('1e16','10000000000000000.0')
        self.native(src,b'2\n3\n100\n101\n102\n3\n2\n3\n5\n8\n0\n0\ntrue\nfalse\ntrue\n-9223372036854775808\n-9223372036854775807\ntrue\n5\nfalse\ntrue\n')
        self.native(':names @1:mark(x:i)i{!x;^x;} using a:I=scan acc=mark(7),j in mark(-1):1/0;',
                    b'7\n-1\n',70,modes=('2',),c=False)
        self.native('using a:I=scan acc=0,j in 9223372036854775807:1/0;',b'',70,modes=('2',),c=False)

    def test_filter_once_mutation_stable_order_empty_and_traps(self):
        src=''' :names
@1:n(x:i)i{!x;^x;}
@2:pred(a:I,j:i)b{!100+j;a[j]=a[j]+10;^j%2==0;}
@3:val(a:I,j:i)i{!200+j;a[j]=a[j]+100;^a[j];}
using a:I=map j in 4:j;
using v:I=filter j in n(l(a)):pred(a,j):val(a,j);
!l(v),v[0],v[1],a[0],a[1],a[2],a[3];
using rejected:I=filter j in 3:F:1/0;!l(rejected);
using empty:I=filter j in 0:1/0==0:1/0;!l(empty);
using bs:B=filter j in 4:j%2==0:j==0;!l(bs),bs[0],bs[1];
using ds:D=filter j in 3:T:d(j)/2.0;!l(ds),ds[0],ds[1],ds[2];
'''
        self.native(src,b'4\n100\n200\n101\n102\n202\n103\n2\n110\n112\n110\n11\n112\n13\n0\n0\n2\ntrue\nfalse\n3\n0\n0.5\n1\n')
        self.native('using a:I=filter j in -1:1/0==0:1/0;',b'',70,modes=('2',),c=False)
        self.native('using a:I=filter j in 9223372036854775807:1/0==0:1/0;',b'',70,modes=('2',),c=False)
        self.native('using a:=I(1);using b:I=filter j in 2:T:a[j];',b'',70,modes=('2',))

    def test_return_owner_and_loop_scope_cleanup(self):
        src=''' :names
@1:keep(v:I)I{using a:I=filter j in l(v):v[j]>0:v[j];^a;}
@2:running(v:I)I=scan acc=0,j in l(v):acc+v[j]
@3:chain(n:i)I{
 using a:I=map j in n:j-1;
 using good:=keep(a);
 ?n>2{^running(good);}
 ^filter j in l(good):T:good[j];
}
using a:=chain(4);using b:=chain(2);!l(a),a[0],a[1],l(b);
for k in 4{using v:I=filter j in k:j%2==0:j;!l(v);}
'''
        self.native(src,b'2\n1\n3\n0\n0\n1\n1\n2\n')
        manual=':names @1(n:i)I=filter j in n:j>0:j; a:=@1(4);b:I=scan acc=0,j in l(a):acc+a[j];!b[2];f(a);f(b);'
        p=self.d/'manual.cicada';p.write_text(manual)
        for mode in ('manual','checked'):
            p.write_text(manual)
            wire=self.d/'manual.nb';self.cli('pack',p,'--ownership',mode,'-o',wire)
            self.assertEqual(self.cli('run',wire,'--ownership',mode).stdout,b'6\n')
        self.assertEqual(self.cli('run',r.ROOT/'examples'/'array-pipeline.cicada',*OWN).stdout,b'1\n4\n4\n4\n8\n12\n2\n14\n3\n17\n')

    def test_module_source_and_packed(self):
        (self.d/'app.cicada').write_text(':names\n:use util;\nusing a:=util.clean(5);using b:I=scan acc=0,j in l(a):acc+a[j];!l(a),b[2];')
        (self.d/'util.nr').write_text(':names @1:clean(n:i)I=filter j in n:j%2==0:j;')
        proj=self.d/'app.nproj';proj.write_text(json.dumps(
            {'format':1,'modules':{'app':{'id':0,'file':'app.cicada'},
            'util':{'id':1,'file':'util.nr','exports':{'clean':1}}}}))
        wire=self.d/'app.nb';self.cli('pack',proj,*OWN,'-o',wire)
        for opt in ('0','2','3','s'):
            images=[]
            for p in (proj,wire):
                exe=self.d/'app';self.cli('build',p,*OWN,'-O'+opt,'-o',exe)
                self.assertEqual(subprocess.check_output([exe]),b'3\n6\n')
                images.append(exe.read_bytes())
            self.assertEqual(*images)

if __name__=='__main__':unittest.main()

