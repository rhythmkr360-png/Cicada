"""Exact signed/unsigned interval proof and x64 lowering of short reciprocals."""
import json
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
from optimizer import walk,wrap,optimize,INT_MIN,INT_MAX
from bounded_reciprocals import plan,annotate,counted_range,I32_MAX,U64_MAX
from native_x64 import generate


def quotient(n,d):
    return (abs(n)//abs(d))*(-1 if (n<0)!=(d<0) else 1)


def parse(source):
    fs=nr.Parser(source).program();nr.Checker(fs).check();return fs


class ReciprocalProof(unittest.TestCase):
    def assert_plan(self,p,values):
        for n in values:
            if p.multiplier:
                product=n*p.multiplier
                if p.signed:
                    self.assertTrue(INT_MIN<=product<=INT_MAX)
                    actual=(wrap(product)>>p.shift)+(n<0)
                else:
                    self.assertTrue(0<=product<=U64_MAX)
                    actual=(product&U64_MAX)>>p.shift
            else:actual=0
            q=quotient(n,p.divisor)
            self.assertEqual(actual,q,(p,n))
            self.assertEqual(wrap(n-actual*p.divisor),n-q*p.divisor,(p,n))

    def test_exhaustive_small_ranges_and_quotient_boundaries(self):
        got=0
        for d in range(3,80):
            for b in (0,1,d-1,d,d+1,2*d-1,2*d,2*d+1,127,256):
                for a in (0,-b,-b//2):
                    p=plan(d,a,b)
                    if p is None:continue
                    got+=1;self.assert_plan(p,range(a,b+1))
        self.assertGreater(got,1800)

    def test_random_wide_ranges_and_no_truncation_at_boundaries(self):
        rng=random.Random(17171224);got=signed=0
        for i in range(2400):
            d=rng.choice((3,5,7,97,101,255,I32_MAX-1,I32_MAX,I32_MAX+1,
                          rng.randrange(3,1<<31)))
            b=rng.randrange(0,1<<rng.randrange(1,63))
            a=rng.choice((0,-b,rng.randrange(-b,b+1)))
            p=plan(d,a,b)
            if p is None:continue
            got+=1;signed+=p.signed
            vals=[a,b,0,rng.randrange(a,b+1)]
            for q in (a//d,b//d,a//d+1,b//d-1,rng.randrange(a//d,b//d+1)):
                vals += [q*d-1,q*d,q*d+1]
            self.assert_plan(p,(n for n in vals if a<=n<=b))
        self.assertGreater(got,700);self.assertGreater(signed,200)
        for d in (0,-1,1,2,4,256,INT_MIN,INT_MAX+1):
            self.assertIsNone(plan(d,-200,200))
        for d in (3,7,97,101):
            self.assertIsNone(plan(d,INT_MIN,INT_MAX))
            self.assertIsNone(plan(d,INT_MIN,0))
            self.assertIsNone(plan(d,0,INT_MAX))
        self.assertEqual(plan(INT_MAX,-13,97).multiplier,0)

    def test_counted_header_includes_zero_trip_and_final_update(self):
        cases=[
            ('@1()i{$0:=0;~$0<100{$0=$0+1;}^$0;}',(0,100),(0,0)),
            ('@1()i{$0:=3;~101>=$0{$0=7+$0;}^$0;}',(3,108),(3,3)),
            ('@1()i{$0:=100;~$0>=-100{$0=$0-5;}^$0;}',(-105,100),(100,100)),
            ('@1()i{$0:=-2;~$0> -100{$0=$0+-3;}^$0;}',(-102,-2),(-2,-2)),
            ('@1()i{$0:=0;~$0<9223372036854775807{$0=$0+1;}^$0;}',(0,INT_MAX),(0,0)),
            ('@1()i{$0:=0;~$0<=9223372036854775807{$0=$0+1;}^$0;}',None,(0,0)),
            ('@1()i{$0:=0;~$0>=-9223372036854775808{$0=$0-1;}^$0;}',None,(0,0)),
            ('@1()i{$0:=0;~$0<100{?$0<5{$0=$0+1;}}^$0;}',None,(0,0)),
            ('@1()i{$0:=0;~$0<100{$0=$0+9;$0=$0-8;}^$0;}',None,(0,0)),
            ('@1()i{$0:=0;$1:=100;~$0<$1{$1=$1-1;$0=$0+1;}^$0;}',None,(0,0)),
            ('@1()i{$0:=0;~$0<100{$0=$0-1;}^$0;}',None,(0,0)),
        ]
        for src,expected,initial in cases:
            with self.subTest(src=src):
                loop=next(x for x in walk(optimize(parse(src),'2')[0].body) if x.op=='while')
                out=counted_range(*loop.a,{0:initial,1:(100,100)})
                self.assertEqual(out,(0,expected) if expected is not None else None)

    def test_use_site_only_metadata_and_conservative_wrap(self):
        f=optimize(parse('@1(i)i{?$0>=-500{?$0<=500{!$0/97;!$0%97;}}!$0/97;^0;}'),'2')[0]
        report={};g=annotate(f,report)
        self.assertFalse(any(hasattr(n,'_bounded_reciprocal') for n in walk(f.body)))
        divs=[n for n in walk(g.body) if n.op in ('/','%')]
        self.assertEqual([hasattr(n,'_bounded_reciprocal') for n in divs],[True,True,False])
        self.assertEqual(report['bounded_reciprocal_proofs'],2)
        a=parse('@1(i)i{?$0>=9223372036854775806{!($0+4)/97;}^0;}')[0]
        report={};self.assertIs(annotate(a,report),a)
        a=parse('@1(i)i{$1:=0;~$1<100{?$0>0{$1=9223372036854775807;}!$1/97;$1=$1+1;}^0;}')[0]
        report={};self.assertIs(annotate(a,report),a)


@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64'),
                     'Linux x64 runtime required')
class ReciprocalRuntime(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)

    def native(self,src,want,trap=None,check_packed=True):
        # CLI source and packed builds at every level and a direct ablation.
        s=self.d/'input.cicada';s.write_text(src);p=self.d/'input.nb';out=self.d/'app'
        cli=lambda *args:subprocess.run([sys.executable,str(ROOT/'cicada.py'),*map(str,args)],capture_output=True,timeout=60)
        result=cli('pack',s,'-o',p);self.assertEqual(result.returncode,0,result.stderr)
        desired=(70 if trap else 0,want.encode(),('Niral trap: '+trap+'\n').encode() if trap else b'')
        reports={}
        for level in ('0','1','2','3','s'):
            for path in (s,p) if check_packed and level in ('2','3') else (s,):
                result=cli('build',path,'-O'+level,'-o',out)
                self.assertEqual(result.returncode,0,result.stderr)
                r=subprocess.run([out],capture_output=True,timeout=8)
                self.assertEqual((r.returncode,r.stdout,r.stderr),desired,(level,path))
                if path==p:self.assertEqual(out.read_bytes(),image)
                else:image=out.read_bytes()
            j=cli('opt-report',s,'-O'+level)
            self.assertEqual(j.returncode,0,j.stderr)
            reports[level]=json.loads(j.stdout)['counts']
            result=cli('build',s,'-O'+level,'--no-bounded-reciprocals','-o',out)
            self.assertEqual(result.returncode,0,result.stderr)
            r=subprocess.run([out],capture_output=True,timeout=8)
            self.assertEqual((r.returncode,r.stdout,r.stderr),desired,'ablation '+level)
            if level not in ('2','3'):
                self.assertEqual(image,out.read_bytes())
                self.assertNotIn('bounded_reciprocal_operations',reports[level])
        return reports

    def test_inductions_signed_positive_division_remainder_and_inline_arguments(self):
        src=''' :names
@1:pair(x){?x>=-500{?x<=500{!x/97,x%97;}}^0;}
for j in 0,1024{!j*j%97,(j*17+j*j%97)/101;}
for j in 0,12{pair(j*83-500);}
'''
        expected=[]
        for j in range(1024):expected.extend((j*j%97,(j*17+j*j%97)//101))
        for j in range(12):
            x=j*83-500;q=quotient(x,97);expected.extend((q,x-q*97))
        reports=self.native(src,''.join(f'{x}\n' for x in expected))
        for level in ('2','3'):
            self.assertGreaterEqual(reports[level].get('bounded_reciprocal_operations',0),3)
            self.assertGreaterEqual(reports[level].get('bounded_signed_reciprocals',0),2)
            self.assertGreaterEqual(reports[level].get('bounded_inductions_proven',0),1)

    def test_deep_pure_arithmetic_actual_machine_bits_and_guarded_wide_values(self):
        terms=['(j*37+5)%97','(j*109+7)/101','(j*j+13)%101','(j*67+2)%29','(j*29+17)/31','(j*47+3)%103','(j*73+9)%107']
        expr=terms[0]
        for t in terms[1:]:expr=f'{t}-({expr})'
        # Nest repeated remainder subtrees to exceed caller scratch registers.
        for t in terms:expr=f'({t}+({t}*2))-({expr})'
        src='for j in 128{!'+expr+';}'
        expected=''.join(str(wrap(eval(expr.replace('/','//'),{'j':j})))+'\n' for j in range(128))
        r=self.native(src,expected)
        self.assertGreater(r['3'].get('bounded_reciprocal_operations',0),10)
        self.assertGreater(r['3'].get('scheduled_integer_expressions',0),0)
        # The low product crosses the signed bit even though the original
        # input is nonnegative; SHR (not SAR) must recover the quotient.
        d,b=1391527150,8245177761
        p=plan(d,0,b)
        self.assertGreater(p.multiplier*b,INT_MAX)
        self.assertLessEqual(p.multiplier*b,U64_MAX)
        values=[0,1,d-1,d,d+1,5*d-1,5*d,5*d+1,b-1,b]
        wide=':names @1:probe(v){?v>=0{?v<='+str(b)+'{!v/'+str(d)+',v%'+str(d)+';}}^0;}a:=x10()-1;'
        wide+=''.join(f'probe({v}+a);' for v in values)
        rr=self.native(wide,''.join(f'{v//d}\n{v%d}\n' for v in values))
        self.assertGreater(rr['3'].get('bounded_reciprocal_operations',0),0)

    def test_mutation_bound_and_wrapping_paths(self):
        src=''' :names
@1:probe(x){?x>=9223372036854775806{! (x+4)/97,(x+4)%97;}^0;}
a:=x10()-1;
probe(9223372036854775807+a);
j:=0;limit:=10;
~j<limit{!j/97,j%97;j+=3;limit-=1;}
j=-11;
~j>=-41{!j/7,j%7;j-=3;}
!j/7,j%7;
'''
        want=[]
        x=wrap(INT_MAX+4);q=quotient(x,97);want.extend((q,x-q*97))
        j,limit=0,10
        while j<limit:
            q=quotient(j,97);want.extend((q,j-q*97));j+=3;limit-=1
        j=-11
        while j>=-41:
            q=quotient(j,7);want.extend((q,j-q*7));j-=3
        q=quotient(j,7);want.extend((q,j-q*7))
        r=self.native(src,''.join(f'{v}\n' for v in want))
        self.assertGreater(r['3'].get('bounded_signed_reciprocals',0),0)

    def test_effectful_dividend_not_elided_and_trap_order(self):
        # Inner mod bounds an effectful value. The outer trivial quotient
        # must still evaluate the checked load or the logging operand once.
        src=':names @1:mark(x){!x;^x;}!((mark(12)%17)/29),((mark(-12)%17)%29);'
        self.native(src,'12\n0\n-12\n-12\n')
        self.native('!77;!(x2(0,0)%17)/29;', '77\n','invalid buffer handle',False)
        self.native('!77;!(-9223372036854775808/(x10()-2));','77\n','division overflow',False)
        self.native('!77;!11%(x10()-1);','77\n','remainder by zero',False)

    def test_disabled_register_scheduler_and_windows_determinism(self):
        src='for j in 256{!j*j%97, (j*17+j*j%97)/101;}'
        fs=parse(src);r={}
        code=generate(fs,opt='3',target='linux-x64',report=r,register_arithmetic=False)
        out=self.d/'out';out.write_bytes(code);out.chmod(0o755)
        expected=''.join(f'{j*j%97}\n{(j*17+j*j%97)//101}\n' for j in range(256)).encode()
        self.assertEqual(subprocess.check_output([out]),expected)
        self.assertGreater(r.get('bounded_reciprocal_operations',0),0)
        self.assertEqual(generate(parse(src),target='windows-x64',opt='3'),
                         generate(parse(src),target='windows-x64',opt='3'))
        self.assertNotEqual(generate(parse(src),target='windows-x64',opt='3'),
                            generate(parse(src),target='windows-x64',opt='3',bounded_reciprocals=False))

if __name__=='__main__':unittest.main()
