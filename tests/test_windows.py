"""Reusable rolling windows, scalar extrema and condition comparisons."""
import json
from pathlib import Path
import tempfile
import unittest
import niral as nr
import ai_context as ac
import test_reductions as reductions
parse=reductions.parse
HOST=reductions.HOST

class WindowFrontend(unittest.TestCase):
    def test_contextual_and_old_behavior(self):
        parse(':names @1:min(x:i)i=x @2:max(x:i)i=min(x) @3:rolling(x:i)i=max(x) !rolling(3);')
        parse('min:=3;max:=min;rolling:=max;!rolling;')
        # Numeric grammar remains unchanged; named chain expression lifting
        # is deliberately limited to if/while conditions.
        for src in ('@0()i{?1<2<3{!1;}^0;}','v:=1<2<3;','?i(1<2<3)==1{!1;}'):
            with self.subTest(src=src),self.assertRaises(nr.Error):parse(src)
        self.assertEqual(nr.pack(parse('a:=3;?1<a{!a;}')),nr.pack(parse('@0()i{$0:=3;?1<$0{!$0;}^0;}')))
        parse(':names @<i:1>:w(v:a,take:t)i{for j,s in rolling(v,take){^s;}^-1;}')
        with self.assertRaises(nr.Error):parse(':names @<d:1>:w(v:a,take:i)i{for j,s in rolling(v,take){^s;}^-1;}')
    def test_checked_mode_and_loop_freeze(self):
        simple=':names @1(v:I)i{for j,s in rolling(v,1){!s;}^0;}'
        fs=nr.Parser(simple).program()
        with self.assertRaisesRegex(nr.Error,'rolling source requires'):nr.Checker(fs).check()
        nr.Checker(fs).check('checked')
        self.assertTrue(nr.pack(fs))
        bad=[
         ':names @1(v:I)i{for j,s in rolling(v,2){v[j]=0;}^0;}',
         ':names @1(w:I)i{w[0]=5;^0;} @2(v:I)i{for j,s in rolling(v,2){@1(v);}^0;}',
         ':names @1(w:I)i{w[0]=5;^0;} @2(w:I)i=@1(w) @3(v:I)i{for j,s in rolling(v,2){?@2(v)>0{!s;}}^0;}',
         ':names @1(v:I,u:I)i{for j,s in rolling(v,1){u[j]=0;}^0;} using a:=I(2);@1(a,a);',
         'v:=I(2);for j,s in rolling(v,1){f(v);}f(v);',
         'v:=I(2);for j,s in rolling(v,1){tmp:=v;v=tmp;}f(v);',
         'v:=I(2);for j,s in rolling(v,1){j+=1;}f(v);',
         'v:=I(2);for j,s in rolling(v,1){s=3;}f(v);',
         'v:=I(2);for j,s in rolling(v,1){!s;}!j;f(v);',
         'v:=D(2);for j,s in rolling(v,1){!s;}f(v);',
         'v:=B(2);for j,s in rolling(v,1){!s;}f(v);',
         'v:=r(ii)(1,2);for j,s in rolling(v,1){!s;}f(v);',
         'v:=I(2);for j,s in rolling(v,1.0){!s;}f(v);',
         'v:=I(2);for j,s in rolling(v,j){!s;}f(v);',
         'x:=min of T,F;', 'x:=max of 1,2.0;', 'x:b=min of T,F;',
         '?T<F<T{!1;}',
        ]
        for src in bad:
            with self.subTest(src=src),self.assertRaises(nr.Error):parse(src)
        parse(':names @1(v:I)i=v[0] @2(v:I,u:I)i{for j,s in rolling(v,1){!@1(v),u[0];}^0;} using v:=I(2);@2(v,v);')
        parse(':names @1(v:I,u:I)i{for j,s in rolling(v,1){u[j]=0;}^0;} using a:=I(2);using b:=I(2);@1(a,b);')
        parse(':names @1()i{using a:=I(2);for j,s in rolling(a,1){^s;}^-1;}')
    def test_context_and_fragment(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'source.nr'
            p.write_text(':names\n@1:scan(v:I)i{for j,s in rolling(v,2){?0<=s<9{!s;}}^0;}\n@2:best(v:i)i=min of v,3;\n')
            c=ac.Context(nr,[p],'checked')
            q=c.packet('slice',c.targets(['scan']),'interface')
            self.assertIn('rolling(A,width)',q['model_text'])
            self.assertIn('middle once',q['model_text'])
            self.assertNotIn('min/max of a,b',q['model_text'])
            self.assertIn('min/max of a,b',c.packet('whole',c.targets(['scan']),'interface')['model_text'])
            import named_source
            fs=nr.Parser(p.read_text()).program()
            source,*_=named_source.patch_fragment(fs[0],p.read_text(),json.dumps(['rolling(v,2)','rolling(v,1)']),
                    fs[0].named[2],nr.Parser,nr.Error)
            parse(source)
            self.assertIn('rolling(v,1)',source)

# Reuse the same source/packed native -O0/-O2/-O3/-Os and C comparison helper,
# without inheriting the earlier test suite's test methods.
@unittest.skipUnless(HOST,'direct Linux x86-64')
class WindowRuntime(unittest.TestCase):
    setUp=reductions.ReductionRuntime.setUp
    cli=reductions.ReductionRuntime.cli
    native=reductions.ReductionRuntime.native

    def test_all_small_windows_overflow_and_early_return(self):
        src=''' :names
@1:width(w:i)i{!w;^w;}
@2:report(v:I,w:i)i{for j,total in rolling(v,width(w)){!j,total;}^0;}
@3:first(v:I)i{for j,total in rolling(v,2){^total;}^-1;}
@4:owned()i{using v:I=map j in 4:j+1;for j,total in rolling(v,2){^total;}^-1;}
using v:I=map j in 4:j+1;
report(v,2);report(v,1);report(v,4);report(v,0);report(v,-1);report(v,5);
report(v,9223372036854775807);
using empty:=I(0);report(empty,1);report(empty,-1);
!first(v),first(empty),owned();
using wrap:=I(4);wrap[0]=9223372036854775807;wrap[1]=1;wrap[2]=2;wrap[3]=-9223372036854775807-1;
report(wrap,2);
'''
        want=[2,0,3,1,5,2,7,1,0,1,1,2,2,3,3,4,4,0,10,0,-1,5,9223372036854775807,1,-1,3,-1,3,2,0,-9223372036854775808,1,3,2,-9223372036854775806]
        self.native(src,(''.join(f'{x}\n' for x in want)).encode())
    def test_nested_rolling_readonly_calls_and_width_side_effect(self):
        src=''' :names
@1:read(v:I)i=v[0]
@2:init(v:I)i{v[0]=9;^1;}
using a:I=map j in 3:j+1;using b:I=map j in 2:5+j;
for before,amount in rolling(a,init(a)){
 for j,total in rolling(b,2){!before,amount,j,total,read(a);}
}
'''
        self.native(src,b'0\n9\n0\n11\n9\n1\n2\n0\n11\n9\n2\n3\n0\n11\n9\n',modes=('2','3'))
    def test_chain_exact_short_circuit_and_minmax(self):
        src=''' :names
@1:mark(v:i)i{!v;^v;}
@2:side(v:d)d{!v;^v;}
?mark(1)<mark(2)<=mark(2){!9;}
?mark(3)<mark(2)<mark(0){!11;}
?F&&mark(1)<mark(2)<mark(3){!12;}
?T||mark(1)<mark(2)<mark(3){!13;}
?!(mark(4)<mark(3)<mark(2)){!14;}
?mark(5)<mark(6)<mark(7)&&mark(8)>0{!15;}
x:=0;~mark(0)<=mark(x)<mark(2){!10+x;x+=1;}
a:=min of mark(5),mark(4);b:=max of mark(1),mark(3);!a,b;
z:=min of -0.0,0.0;w:=max of 0.0,-0.0;!z,w;
nan:=0.0/0.0;first:=min of nan,1.0;later:=max of 2.0,nan;!first!=first,later;
'''
        want=b'1\n2\n2\n9\n3\n2\n13\n4\n3\n14\n5\n6\n7\n8\n15\n0\n0\n2\n10\n0\n1\n2\n11\n0\n2\n2\n5\n4\n1\n3\n4\n3\n-0\n0\ntrue\n2\n'
        self.native(src,want)
    def test_project_transitive_writers_and_two_root_guard(self):
        lib=self.d/'lib.nr'
        lib.write_text(':names @1:scan(v:I)i{for j,s in rolling(v,2){?0<=s<9{!s;}}^0;}')
        for name,n in (('report',3),('audit',2)):
            (self.d/(name+'.nr')).write_text(f':use lib;using a:I=map j in {n}:j+1;lib.scan(a);')
            (self.d/(name+'.nproj')).write_text(json.dumps({'format':1,'modules':{
              name:{'id':0,'file':name+'.nr'},'lib':{'id':3,'file':'lib.nr','exports':{'scan':1}}}}))
        a,b=self.d/'report.nproj',self.d/'audit.nproj'
        q=json.loads(self.cli('ai-context',a,'--also',b,'--ownership','checked','--target','lib.scan','--mode','slice','--json').stdout)
        self.assertIn('rolling(A,width)',q['model_text'])
        flags=['--ownership','checked','--also',b,'--expect-context',q['snapshot_sha256'],'--expect',q['targets'][0]['sha256']]
        self.cli('patch',a,'lib.scan','--replace','["rolling(v,2)","rolling(v,1)"]',*flags)
        self.assertEqual(self.cli('run',a,'--ownership','checked').stdout,b'1\n2\n3\n')
        self.assertEqual(self.cli('run',b,'--ownership','checked').stdout,b'1\n2\n')
        self.cli('patch',a,'lib.scan','--replace','["rolling(v,1)","rolling(v,2)"]',*flags,code=2)
        self.cli('check',a,code=2)
        # Imported transitive writer is rejected after whole graph linking.
        lib.write_text(':use mutate; @1:scan(v:I)i{for j,s in rolling(v,1){mutate.write(v);}^0;}')
        (self.d/'mutate.nr').write_text(':names @1:touch(v:I)i{v[0]=1;^0;} @2:write(v:I)i=touch(v)')
        doc=json.loads(a.read_text());doc['modules']['mutate']={'id':4,'file':'mutate.nr','exports':{'write':2}};a.write_text(json.dumps(doc))
        self.assertIn(b'cannot be passed to a writer',self.cli('check',a,'--ownership','checked',code=2).stderr)

    def test_guard_rejects_invalid_index_or_shortcircuit(self):
        self.native('using a:=I(1);?0<1<2||a[5]>0{!1;}',b'1\n',modes=('2',))
        self.native('using a:=I(1);?0<1<a[5]{!1;}',b'',70,modes=('2',))

if __name__=='__main__':unittest.main()
