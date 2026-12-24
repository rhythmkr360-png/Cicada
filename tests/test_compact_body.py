"""Compact signatures, scoped statement bodies and owned block maps."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import ai_context as ac
import compact_guide as cg
import niral as nr
import test_reductions as r

CLI=r.ROOT/'cicada.py'
OWN=('--ownership','checked')
def wire(src):return nr.pack(r.parse(src))

class CompactBodyFrontend(unittest.TestCase):
    def test_default_signatures_preserve_types_ids_and_wire(self):
        short=':names @1:step(x,y){^x+y;} @2:read(v:D,j)d=v[j] @<i:3,d:4>:get(v:a,j)t=v[j] @0(){!step(3,7);^0;}'
        full=':names @1:step(x:i,y:i)i{^x+y;} @2:read(v:D,j:i)d=v[j] @<i:3,d:4>:get(v:a,j:i)t=v[j] @0()i{!step(3,7);^0;}'
        self.assertEqual(wire(short),wire(full))
        by={f.id:f for f in r.parse(short)}
        self.assertEqual((by[1].args,by[1].ret),('ii','i'))
        self.assertEqual((by[2].args,by[2].ret),(('D','i'),'d'))
        self.assertEqual((by[4].args,by[4].ret),(('D','i'),'d'))
        # A previous shorthand declaration must not carry its source-card
        # marker into a following fully annotated foreign declaration.
        defs=nr.Parser(':names @1:first(x){^x;} @2:absval(x:i)i=extern("libc.so.6","labs")').program()
        self.assertIn('default_i',defs[0].shortcuts)
        self.assertNotIn('default_i',defs[1].shortcuts)
        self.assertEqual(defs[1].body.op,'foreign')
        for src in ('@0(){^0;}','@1(i)i=$0 @0(){^0;}',
                    ':names @1:bad(x)=extern("libc.so.6","labs")',
                    ':names @1:bad(x:i)=extern("libc.so.6","labs")',
                    ':names @1:bad(x){^x+1.0;}',
                    ':names @1:bad(x:d){^x;}',
                    ':names @1:bad(x){^T;}',
                    ':names @1:bad(x)I=I(x) using a:=bad(2.0);'):
            with self.subTest(src=src),self.assertRaises(nr.Error):r.parse(src)

    def test_single_statement_scopes_else_and_rolling_pack_identity(self):
        pairs=(
            ('?T:!1;:!2;','?T{!1;}:{!2;}'),
            ('?T{!1;}:!2;','?T{!1;}:{!2;}'),
            ('?T:!1;:{!2;}','?T{!1;}:{!2;}'),
            ('x:=0;~x<2:x+=1;!x;','x:=0;~x<2{x+=1;}!x;'),
            ('for j in 2:!j;','for j in 2{!j;}'),
            ('using a:=I(4);for j,total in rolling(a,2):!total;',
             'using a:=I(4);for j,total in rolling(a,2){!total;}'),
            ('?T:using a:=I(1);','?T{using a:=I(1);}'),
            ('?T:?F:!1;:!2;','?T{?F{!1;}:{!2;}}'),
            (':names @1(x){?0<=x<3:^x;:^-1;}',':names @1(x:i)i{?0<=x<3{^x;}:{^-1;}}'),
        )
        for short,full in pairs:
            with self.subTest(short=short):self.assertEqual(wire(short),wire(full))
        for src in ('?T:a:=1;!a;', '~F:using a:=I(1);!a[0];',
                    'for j in 2:x:=j;!x;', 'for j in 2:j=1;',
                    '?T:{!1;}', '@0()i{?T:^0;^0;}',
                    'using a:=I(1);for j,total in rolling(a,1):a[0]=1;'):
            with self.subTest(src=src),self.assertRaises(nr.Error):r.parse(src)

    def test_map_block_scope_returns_ownership_and_type_rejections(self):
        good=(
            ':names @1(n)I=map j in n{a:=j+1;yield a;}',
            ':names @1(n)I{^map j in n{yield j;};}',
            ':names @<i:1,d:2,b:3>:copy(v:a)a=map j in l(v){using tmp:a=map k in 1:v[j];yield tmp[0];}',
            'using a:I=map j in 2{using local:=I(1);local[0]=j;yield local[0];};',
            'using a:I=map j in 2{using b:I=map k in 2{yield k+j;};yield b[1];};',
        )
        for src in good:r.parse(src)
        bad=(
            'using a:=map j in 2{yield j;};',
            'using a:I=map j in 2{yield T;};',
            'using a:I=map j in 2{yield I(1);};',
            'using a:I=map j in 2{j+=1;yield j;};',
            'using a:I=map j in j{yield j;};',
            'using a:I=map j in 2{!j;};',
            'using a:I=map j in 2{yield j;!j;};',
            'using a:I=map j in 2{yield a[j];};',
            'using a:I=map j in 0{yield j;};!j;',
            'using a:I=map j in 2{x:=j;yield x;};!x;',
            'using a:I=map j in 2{?T:^0;yield j;};',
            ':names @1(n)I=map j in n{?j>0{^I(1);}yield j;}',
            'using v:=I(2);using a:I=map j in 2{f(v);yield j;};',
            'using a:I=map j in 2{local:=I(1);yield j;};',
            'using a:I=map j in 2{using local:=I(1);f(local);yield j;};',
            'a:I=map j in 1{yield j;};',
            'using a:I=map j in 2.0{yield j;};',
            'using a:I=map j in 1,2{yield j;};',
        )
        for src in bad:
            with self.subTest(src=src),self.assertRaises(nr.Error):r.parse(src)
        # The word yield remains an ordinary function/variable outside
        # the new block body's terminal statement.
        r.parse(':names @1:yield(x)i=x+1 yield:=3;!yield(yield);')
        # Captured names and aliases named yield remain valid in the yielded
        # expression. At the top level of the new map body, yield is the
        # terminal keyword; a direct alias statement uses its numeric ID.
        r.parse(':names @1:yield(x)i=x+1 yield:=3;using a:I=map j in 2{@1(j);yield yield(j)+yield;};')
        r.parse('using a:I=map j in 2{yield (j+1)*2;};')

    def test_guide_used_forms_and_guarded_patch(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'edit.cicada'
            p.write_text(':names\n@1:build(n)I=map j in n{?j>2:!j;yield j+1;}\n')
            ctx=ac.Context(nr,[p],'checked')
            for guide in ('full','compact'):
                packet=ctx.packet('slice',ctx.targets(['build']),'interface',guide=guide)
                model=packet['model_text']
                for term in ('yield','readonly j','no return','scoped','foreign explicit'):
                    self.assertIn(term,model)
                self.assertIn('map j in n{?j>2:!j;yield j+1;}',model)
                self.assertIn('default_i',packet['units'][0]['shortcuts'])
            args=[sys.executable,CLI,'patch',p,'build',*OWN,'--expect-context',ctx.snapshot_sha,
                  '--expect',packet['targets'][0]['sha256'],'--replace','["yield j+1","yield j+2"]']
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,0)
            self.assertIn('yield j+2',p.read_text())
            self.assertNotEqual(subprocess.run(args,capture_output=True).returncode,0)

@unittest.skipUnless(r.HOST,'direct Linux x86-64')
class CompactBodyRuntime(unittest.TestCase):
    setUp,cli,native=r.ReductionRuntime.setUp,r.ReductionRuntime.cli,r.ReductionRuntime.native

    def test_compact_control_and_defaults_all_build_levels(self):
        src=''' :names
@1:classify(x){?x>0:^x;:^-1;}
@2:early(n){~0<=n<4:^n;^-2;}
@3:mark(x){!x;^x;}
!classify(2),classify(-1),early(3),early(5);
x:=0;~x<3:x+=1;!x;
?T:?F:!1;:!2;
?F:!3;:!4;
for j in mark(3):!10+j;
using a:I=map j in 4:j+1;
for j,s in rolling(a,2):!s;
?T:using temp:=I(2);
'''
        self.native(src,b'2\n-1\n3\n-2\n3\n2\n4\n3\n10\n11\n12\n3\n5\n7\n')

    def test_map_block_count_order_effects_cleanup_and_empty(self):
        src=''' :names
@1:mark(x){!x;^x;}
@2:read(v:I,j){!100+j;v[j]=v[j]+1;^v[j];}
using input:I=map j in 3:j;total:=0;
using a:I=map j in mark(3){
 using temp:=I(1);temp[0]=read(input,j);
 total+=temp[0];
 ?temp[0]>1:!200+j;
 yield mark(total+temp[0]);
};
!l(a),a[0],a[1],a[2],total,input[0],input[2];
using empty:I=map j in mark(0){!99;yield 1/0;};!l(empty);
using nested:I=map j in 2{using inner:I=map k in 2{yield j+k;};yield inner[1];};
!nested[0],nested[1];
'''
        self.native(src,b'3\n100\n2\n101\n201\n5\n102\n202\n9\n3\n2\n5\n9\n6\n1\n3\n0\n0\n1\n2\n')
        self.native(':names @1:mark(x){!x;^x;} using a:I=map j in mark(-1){!99;yield 1/0;};',
                    b'-1\n',70,modes=('2',),c=False)
        self.native('using a:I=map j in 9223372036854775807{!99;yield 1/0;};',b'',70,modes=('2',),c=False)

    def test_generic_and_owner_return_paths_manual_and_project(self):
        src=''' :names
@<i:1,d:2,b:3>:copy(v:a)a=map j in l(v){using temp:a=map k in 1:v[j];yield temp[0];}
@4:collect(n)I{
 using x:I=map j in n{yield j*j;};
 ?n>1:^map j in l(x){yield x[j]+1;};
 ^x;
}
using i1:=I(2);i1[1]=4;using d1:=D(2);d1[1]=-0.0;using flags:=B(2);flags[0]=T;
using ia:=copy.i(i1);using da:=copy.d(d1);using ba:=copy.b(flags);
!ia[1],1.0/da[1]<0.0,ba[0],ba[1];
using a:=collect(3);using b:=collect(1);!a[2],b[0];
'''
        self.native(src,b'4\ntrue\ntrue\nfalse\n5\n0\n')
        p=self.d/'manual.cicada';p.write_text('a:I=map j in 3{temp:=I(1);temp[0]=j;z:=temp[0];f(temp);yield z;};!a[2];f(a);')
        for ownership in ('manual','checked'):
            wire=self.d/'app.nb';self.cli('pack',p,'--ownership',ownership,'-o',wire)
            self.assertEqual(self.cli('run',wire,'--ownership',ownership).stdout,b'2\n')
        (self.d/'app.cicada').write_text(':names\n:use util;\nusing a:=util.copy(4);!a[3];')
        (self.d/'util.nr').write_text(':names @1:copy(n)I=map j in n{v:=j*2;yield v;}')
        project=self.d/'app.nproj';project.write_text(json.dumps({'format':1,'modules':{
            'app':{'id':0,'file':'app.cicada'},'util':{'id':1,'file':'util.nr','exports':{'copy':1}}}}))
        wire=self.d/'proj.nb';self.cli('pack',project,*OWN,'-o',wire)
        for opt in ('0','2','3','s'):
            images=[]
            for src in (project,wire):
                exe=self.d/'app';self.cli('build',src,*OWN,'-O'+opt,'-o',exe)
                self.assertEqual(subprocess.check_output([exe]),b'6\n');images.append(exe.read_bytes())
            self.assertEqual(*images)

if __name__=='__main__':unittest.main()

