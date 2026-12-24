"""Fresh array transformations: stable sorting, exact unique, zip and ownership."""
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

class TransformFrontend(unittest.TestCase):
    def test_contextual_names_generic_types_and_invalid_sources(self):
        for word in ('sort','reverse','unique','zip'):
            src=f':names @1:{word}(x:i)i=x+1 @0()i{{{word}:=5;^{word}({word});}}'
            r.parse(src);self.assertEqual(dc.used_forms(nr.Parser(src).ts),[])
        for src in (':names @<i:1,d:2>:sorted(v:a)a=sort of v',
                    ':names @<i:1,d:2>:distinct(v:a)a=unique of v',
                    ':names @<i:1,d:2,b:3>:rev(v:a)a=reverse of v',
                    ':names @<i:1,d:2,b:3>:right(a1:a,b1:a)a=zip x,y in a1,b1:y',
                    ':names @1(a1:I,b1:D)D=zip x,y in a1,b1:d(x)+y'):
            r.parse(src)
        failures=[
            'using a:=I(0);using b:=sort of a;',
            'using a:=I(0);using b:D=sort of a;',
            'using a:=B(0);using b:B=sort of a;',
            'using a:=B(0);using b:B=unique of a;',
            ':names @<b:1>:bad(v:a)a=sort of v',
            ':names @<b:1>:bad(v:a)a=unique of v',
            'using a:=I(1);using b:B=reverse of a;',
            'using a:=r(ii)(1,2);using b:I=reverse of a;',
            'using a:=r(ii)(1,2);using b:I=sort of a;',
            'using a:=r(ii)(1,2);using b:I=unique of a;',
            'a:=3;using b:I=sort of a;',
            'using b:I=reverse of missing;',
            'using a:=I(1);using b:I=zip x,x in a,a:x;',
            'using a:=I(1);using b:I=zip x,y in a,missing:x;',
            'using a:=I(1);using b:I=zip x,y in a,a:T;',
            'using a:=I(1);using b:I=zip x,y in a,a:x;!x;',
            'using a:=I(1);using z:=r(ii)(1,2);using b:I=zip x,y in a,z:x;',
            'using a:=I(1);using b:I=zip x,y in a,a:x;f(b);',
            'using a:=I(1);b:I=unique of a;'
        ]
        for src in failures:
            with self.subTest(src=src),self.assertRaises(nr.Error):r.parse(src)

    def test_context_cards_and_guarded_change(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'edit.cicada'
            p.write_text(':names\n@1:sorted(v:I)I=sort of v\n@2:rev(v:I)I=reverse of v\n@3:distinct(v:I)I=unique of v\n@4:pair(a1:I,b1:I)I=zip x,y in a1,b1:x+y\n')
            ctx=ac.Context(nr,[p],'checked')
            for sym,form in (('sorted','sort of'),('rev','reverse of'),('distinct','unique of'),('pair','zip x,y in')):
                q=ctx.packet('slice',ctx.targets([sym]),'interface')
                self.assertIn(form,q['model_text'])
                self.assertEqual(q['units'][0]['forms'],[form.split()[0]])
                for other in ('sort of','reverse of','unique of','zip x,y in'):
                    if other!=form:self.assertNotIn(other,q['model_text'])
            q=ctx.packet('slice',ctx.targets(['sorted']),'interface')
            args=[sys.executable,CLI,'patch',p,'sorted',*OWN,'--expect-context',ctx.snapshot_sha,
                  '--expect',q['targets'][0]['sha256'],'--replace','["sort of","unique of"]']
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,0)
            self.assertNotEqual(subprocess.run(args,capture_output=True).returncode,0)
            ctx=ac.Context(nr,[p],'checked')
            q=ctx.packet('whole',ctx.targets(['sorted']),'interface')
            self.assertIn('unique of',q['model_text']);self.assertNotIn('sort of',q['model_text'])

@unittest.skipUnless(r.HOST,'direct Linux x86-64')
class TransformRuntime(unittest.TestCase):
    setUp,cli,native=r.ReductionRuntime.setUp,r.ReductionRuntime.cli,r.ReductionRuntime.native

    def test_independent_integer_oracles_and_source_preservation(self):
        samples=[[],[0],[3,3],[-5,2,-5,0],[9223372036854775807,-9223372036854775807-1,0],
                 list(range(25)),list(range(24,-1,-1)),[4]*39]
        samples += [[((j*j+11*j*n+3*n)%97)-48 for j in range(n)] for n in (3,5,17,31,65,127,4097)]
        # Data created by ordered map/case assignments, independent Python
        # oracle checks each output and original input, including odd runs.
        src=':names\n@1:report(v:I)i{using a:I=sort of v;using b:I=unique of v;using c:I=reverse of v;using z:I=zip x,y in b,c:x+y;!l(a),l(b),l(c),l(z);for j in l(a){!a[j],c[j],v[j];}for j in l(b){!b[j],z[j];}^0;}\n@0()i{\n'
        expected=[]
        for v in samples:
            n=len(v);s=sorted(v);u=sorted(set(v));rev=v[::-1]
            z=[x+y for x,y in zip(u,rev)]
            # Cicada integer arithmetic wraps.
            z=[(x+(1<<63))%(1<<64)-(1<<63) for x in z]
            expected += [len(s),len(u),len(rev),len(z),*[x for row in zip(s,rev,v) for x in row],*[x for row in zip(u,z) for x in row]]
            if n==4097:
                setup=f'using v:I=map j in {n}:(j*j+11*j*{n}+3*{n})%97-48;'
            else:
                setup='using v:=I('+str(n)+');'+''.join(f'v[{j}]={("-9223372036854775807-1" if x==-(1<<63) else x)};' for j,x in enumerate(v))
            src+='{'+setup+'report(v);}\n'
        src+='^0;}'
        self.native(src,(''.join(f'{x}\n' for x in expected)).encode())

    def test_float_sort_nan_policy_stable_zero_and_generics(self):
        src=''' :names
@<i:1,d:2>:ordered(v:a)a=sort of v
@<i:3,d:4>:dedup(v:a)a=unique of v
@<i:5,d:6,b:7>:flip(v:a)a=reverse of v
@<i:8,d:9,b:10>:second(v:a,w:a)a=zip x,y in v,w:y
using v:=D(7);v[0]=-0.0;v[1]=0.0/0.0;v[2]=0.0;v[3]=1.0/0.0;v[4]=-1.0/0.0;v[5]=2.0;v[6]=0.0/0.0;
using a:=ordered.d(v);using b:=dedup.d(v);
!l(a),a[0]<-1.0e100,1.0/a[1]<0.0,1.0/a[2]>0.0,a[3],a[4]>1.0e100,a[5]!=a[5],a[6]!=a[6];
!l(b),b[0]<-1.0e100,1.0/b[1]<0.0,b[2],b[3]>1.0e100,b[4]!=b[4],v[1]!=v[1],1.0/v[0]<0.0;
using d:=flip.d(v);!d[0]!=d[0],1.0/d[6]<0.0;
using b1:=B(2);b1[0]=T;using b2:=flip.b(b1);using b3:=second.b(b1,b2);
!b3[0],b3[1],b1[0];
using i1:I=map j in 3:2-j;using i2:=ordered.i(i1);using i3:=dedup.i(i2);!i3[0],i3[2];
using mixed:D=zip x,y in i1,a:d(x)+y;!l(mixed),mixed[1];
'''
        src=src.replace('1.0e100','100000000000000000000.0')
        self.native(src,b'7\ntrue\ntrue\ntrue\n2\ntrue\ntrue\ntrue\n5\ntrue\ntrue\n2\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\nfalse\ntrue\ntrue\n0\n2\n3\n1\n')

    def test_zip_once_per_pair_short_circuit_and_fresh_owners(self):
        src=''' :names
@1:pair(a:I,x:i,y:i)i{!100+x,200+y;a[0]=99;^x+y;}
@2:ordered(v:I)I=sort of v
@3:distinct(v:I)I{using a:I=unique of v;^a;}
using v:=I(3);v[0]=1;v[1]=2;v[2]=1;
using w:=I(2);w[0]=10;w[1]=20;
using z:I=zip x,y in v,w:pair(v,x,y);!l(z),z[0],z[1],v[0],w[0];
using a:=ordered(v);using b:=distinct(v);using c:I=reverse of v;v[0]=7;a[0]=8;!a[1],b[0],c[2],v[0],v[2];
using empty:=I(0);using safe:I=zip x,y in v,empty:1/0;!l(safe);
using flags:=B(2);using safeFlags:B=zip x,y in flags,flags:x&&1/0==0;!l(safeFlags),safeFlags[0],safeFlags[1];
'''
        self.native(src,b'101\n210\n102\n220\n2\n11\n22\n99\n10\n2\n1\n99\n7\n1\n0\n2\nfalse\nfalse\n')
        self.native('using a:=I(9223372036854775807);using b:I=reverse of a;',b'',70,modes=('2',),c=False)

    def test_return_cleanup_manual_and_module(self):
        src=''' :names
@1:result(v:I)I{
 using all:I=sort of v;
 ?l(v)>2{^unique of all;}
 ^reverse of all;
}
using a:I=map j in 4:j%2;using b:=result(a);!l(b),b[0],b[1];
using c:=I(0);using d:=result(c);!l(d);
'''
        self.native(src,b'2\n0\n1\n0\n')
        manual='v:I=map j in 5:4-j;a:I=sort of v;b:I=unique of a;c:I=reverse of b;u:I=zip x,y in c,c:x+y;!u[0];f(u);f(c);f(b);f(a);f(v);'
        p=self.d/'manual.cicada';p.write_text(manual)
        for mode in ('manual','checked'):
            wire=self.d/'manual.nb';self.cli('pack',p,'--ownership',mode,'-o',wire)
            self.assertEqual(self.cli('run',wire,'--ownership',mode).stdout,b'8\n')
        (self.d/'app.cicada').write_text(':names\n:use util;\nusing a:I=map j in 4:j%2;using b:=util.distinct(a);using c:I=reverse of b;!l(c),c[0];')
        (self.d/'util.nr').write_text(':names @1:distinct(v:I)I=unique of v')
        project=self.d/'app.nproj';project.write_text(json.dumps(
            {'format':1,'modules':{'app':{'id':0,'file':'app.cicada'},
            'util':{'id':1,'file':'util.nr','exports':{'distinct':1}}}}))
        wire=self.d/'app.nb';self.cli('pack',project,*OWN,'-o',wire)
        for opt in ('0','2','3','s'):
            images=[]
            for src in (project,wire):
                exe=self.d/'app';self.cli('build',src,*OWN,'-O'+opt,'-o',exe)
                self.assertEqual(subprocess.check_output([exe]),b'2\n1\n');images.append(exe.read_bytes())
            self.assertEqual(*images)

if __name__=='__main__':unittest.main()

