"""Direct comparison chains must match normal short-circuit semantics exactly."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

import ai_context as ac
import niral as nr
import test_reductions as common
from aggregate_types import walk

def wire(src):return nr.pack(common.parse(src))

class ChainFrontend(unittest.TestCase):
    def test_plain_conjunction_pack_identity(self):
        fixtures=(
            ('?0<=x<4','?0<=x&&x<4'),
            ('?x<2<=8>x','?x<2&&2<=8&&8>x'), 
            ('?!(0<=x<4)||1.0<=y<2.0','?!(0<=x&&x<4)||1.0<=y&&y<2.0'),
            ('?mark(0)<=x<mark(4)','?mark(0)<=x&&x<mark(4)'),
            ('?0<=x<4&&mark(x)>0','?0<=x&&x<4&&mark(x)>0'),
            ('?mark(1)>0||0<=x<4','?mark(1)>0||0<=x&&x<4'),
        )
        prefix=':names @1:mark(x:i)i{!x;^x;} @0()i{x:=2;y:=1.0;'
        for old,new in fixtures:
            # Explicit logical grouping mirrors the existing chain atom
            # in both branch and loop, preserving source-order evaluation.
            with self.subTest(old=old):
                a=prefix+old+'{!1;}^0;}'
                b=prefix+new+'{!1;}^0;}'
                self.assertEqual(wire(a),wire(b))
        self.assertEqual(wire('x:=0;~0<=x<4{!x;x+=1;}'),
                         wire('x:=0;~0<=x&&x<4{!x;x+=1;}'))
        self.assertEqual(wire(':names @1(x:i)i{~0<=x<4{^x;}^-1;}'),
                         wire(':names @1(x:i)i{~0<=x&&x<4{^x;}^-1;}'))

    def test_compound_middle_keeps_fallback_and_invalid_chains_stay_invalid(self):
        for middle in ('mark(x)','x+1','x/2','a[x]','d(x)','-x'):
            cast=middle=='d(x)'
            lo,hi=('0.0','8.0') if cast else ('0','8')
            prefix=':names @1:mark(x:i)i=x @0()i{x:=1;using a:=I(3);'
            a=prefix+f'?{lo}<={middle}<{hi}{{!1;}}^0;}}'
            b=prefix+f'?{lo}<={middle}&&{middle}<{hi}{{!1;}}^0;}}'
            with self.subTest(middle=middle):
                self.assertNotEqual(wire(a),wire(b))
        for bad in ('?1<T<2{!1;}','using a:=I(2);?0<a<3{!1;}',
                    'x:=1;?(0<x<3)==T{!1;}','x:=1;?0<(1<x<3)<8{!1;}',
                    'x:=1;?0<x<3.0{!1;}','x:=0<x<3;','?0<1<(2<3<4){!1;}'):
            with self.subTest(bad=bad),self.assertRaises(nr.Error):common.parse(bad)

    def test_source_metadata_and_exact_patch(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'chain.cicada'
            p.write_text(':names\n@1:range(x:i)b{?0<=x<5{^T;}^F;}\n')
            ctx=ac.Context(nr,[p],'checked')
            q=ctx.packet('slice',ctx.targets(['range']),'interface')
            self.assertIn('0<=x<5',q['model_text'])
            self.assertIn('middle once',q['model_text'])
            args=[sys.executable,common.ROOT/'cicada.py','patch',p,'range','--ownership','checked',
                  '--expect-context',ctx.snapshot_sha,'--expect',q['targets'][0]['sha256'],
                  '--replace','["0<=x<5","0<=x<6"]']
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,0)
            self.assertIn('0<=x<6',p.read_text())
            self.assertNotEqual(subprocess.run(args,capture_output=True).returncode,0)
            self.assertEqual(wire(p.read_text()),wire(p.read_text().replace('0<=x<6','0<=x&&x<6')))

@unittest.skipUnless(common.HOST,'direct Linux x86-64')
class ChainRuntime(unittest.TestCase):
    setUp,cli,native=(common.ReductionRuntime.setUp,common.ReductionRuntime.cli,
                      common.ReductionRuntime.native)

    def test_effectful_endpoints_laziness_and_loop(self):
        src=''' :names
@1:mark(v:i)i{!v;^v;}
@2:markf(v:d)d{!v;^v;}
x:=2;
?mark(0)<=x<mark(3){!10;}
?mark(4)<=x<mark(99){!11;}
?F&&mark(96)<x<mark(97){!12;}
?T||mark(98)<x<mark(99){!13;}
?!(mark(3)<=x<mark(7)){!14;}
?mark(0)<=x<mark(4)&&mark(5)>0{!15;}
q:=0;~mark(0)<=q<mark(2){!20+q;q+=1;}
using a:=I(1);y:=0;?1<=y<a[1]{!90;}
'''
        self.native(src,b'0\n3\n10\n4\n13\n3\n14\n0\n4\n5\n15\n0\n2\n20\n0\n2\n21\n0\n2\n')
        self.native('using a:=I(1);y:=1;?1<=y<a[1]{!90;}',b'',70,modes=('2',))
        self.native('x:=0;?1<=x<1/0{!90;}',b'',modes=('2',))
        self.native('x:=1;?1<=x<1/0{!90;}',b'',70,modes=('2',))

    def test_fallback_evaluates_exactly_once_and_mixed_lazy_chains(self):
        src=''' :names
@1:mutate(v:I)i{v[0]=v[0]+1;!v[0];^v[0];}
@2:mark(v:i)i{!v;^v;}
using a:=I(1);a[0]=1;
?0<mutate(a)<4{!10;}
?mark(8)<mutate(a)<mark(9){!11;}
?0<a[0]<4{!12;}
?8<a[0]<a[5]{!13;}
x:=2;
?0<=x<4&&0<mutate(a)<5{!14;}
?9<=x<12&&0<mutate(a)<5{!15;}
?9<=x<12||0<mutate(a)<6{!16;}
!a[0];
'''
        self.native(src,b'2\n10\n8\n3\n12\n4\n14\n5\n16\n5\n')

    def test_floating_order_nan_infinity_signed_zero_all_modes(self):
        src=''' :names
@1:ordered(x:d)i{
 ?-0.0<=x<=0.0{!1;}
 ?-1.0<x<1.0{!2;}
 ?x<0.0<1.0{!3;}
 ?0.0<x<1.0/0.0{!4;}
 ?!(0.0<=x<1.0){!5;}
 ^0;
}
ordered(-0.0);!71;ordered(0.0);!72;ordered(0.0/0.0);!73;
ordered(1.0/0.0);!74;ordered(-1.0/0.0);!75;ordered(0.5);
'''
        self.native(src,b'1\n2\n71\n1\n2\n72\n5\n73\n5\n74\n3\n5\n75\n2\n4\n')

if __name__=='__main__':unittest.main()

