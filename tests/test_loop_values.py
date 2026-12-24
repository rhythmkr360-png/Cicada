"""Check the native loop preheader proof, both through the IR and its CLI."""
from pathlib import Path
import json, platform, random, struct, subprocess, sys, tempfile, unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import niral, native_x64
from loop_values import hoist_loop_values
from optimizer import walk, wrap

def parse(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs

def move(src,fid=1):
    f=next(f for f in parse(src) if f.id==fid);report={}
    return f,hoist_loop_values(f,report),report

def run(*args):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=60)

class LoopValueProof(unittest.TestCase):
    def test_bound_and_dynamic_product_once_per_immediate_loop(self):
        f,b,r=move('@1(iiii)i{$4:=0;$5:=0;~$4<$0-1{$5=$5+$1*$2+$1*$2;$4=$4+1;}^$5;}')
        self.assertEqual((r['hoisted_integer_loop_bounds'],r['hoisted_integer_loop_products']),(1,1))
        inner=b.body.a[0][2].a[0]
        self.assertEqual([s.op for s in inner],['decl','decl','while'])
        self.assertEqual([s.a[-1].op for s in inner[:-1]],['-','*'])
        self.assertFalse(any(n.op=='*' for n in walk(inner[-1])))
        self.assertTrue(any(n.op=='*' for n in walk(f.body)))  # input not mutated
    def test_shape_and_changed_slots_are_rejected_conservatively(self):
        cases=[
            '@1(ii)i{$2:=0;~$2<$0-1{?$1<5{$0=$0-1;}$2=$2+1;}^$2;}',
            '@1(ii)i{$2:=0;~$2<$0-1{$3:=0;~$3<$1{$0=$0-1;$3=$3+1;}$2=$2+1;}^$2;}',
            '@1(ii)i{$2:=0;~$2<$0/$1{$2=$2+1;}^$2;}',
            '@1(ii)i{$2:=0;~$2<x2($0,0){$2=$2+1;}^$2;}',
            '@1(ii)i{$2:=0;~$2<$0{$2=$2+$1*2;}^$2;}',
            '@1(ddd)i{$3:=0.0;~$3<$0*$1{$3=$3+$2;}^0;}',
        ]
        for src in cases:
            with self.subTest(src=src):
                f,b,r=move(src);self.assertIs(f,b);self.assertFalse(r)
    def test_versioned_span_is_not_rehoisted(self):
        # A checked single-buffer word cursor already computes its end once.
        f,b,r=move('@1(iii)i{$3:=0;$4:=0;~$3<$1*$2{$4=$4+x7($0,$3);$3=$3+8;}^$4;}')
        self.assertIs(f,b);self.assertFalse(r)
    def test_no_branch_proof_travels_to_preheader(self):
        f=next(iter(parse('@1(iii)i{$3:=0;$4:=0;~$3<$0-1{?$1>0{$4=$4+$1*$2;}$3=$3+1;}^$4;}')))
        products=[n for n in walk(f.body) if n.op=='*']
        z=products[0];z._range=(1,4);z.a[0]._range=(1,2)
        b=hoist_loop_values(f,{})
        p=next(n for n in walk(b.body) if n.op=='*')
        self.assertFalse(hasattr(p,'_range'));self.assertFalse(hasattr(p.a[0],'_range'))
        self.assertTrue(hasattr(z,'_range'))
    def test_trapping_and_effectful_operations_stay_in_body(self):
        src='@1(iiii)i{$4:=0;$5:=0;~$4<$0-1{?$4!=0{$5=$5+x2($1,$4)+$2/$3;!x1($1);}$5=$5+$2*$3;$4=$4+1;}^$5;}'
        _,b,r=move(src);self.assertEqual(r['hoisted_integer_loop_products'],1)
        ss=b.body.a[0][2].a[0];self.assertFalse(any(n.op in ('/','sys','call') for s in ss[:-1] for n in walk(s)))
        self.assertEqual(sum(x.op=='/' for x in walk(ss[-1])),1)
        self.assertEqual(sum(x.op=='sys' for x in walk(ss[-1])),2)
    def test_function_budgets_and_lexical_slot_reuse(self):
        stmt='~$3<$0-1{$4=$4+$1*$2;$3=$3+1;}'
        _,b,r=move('@1(iii)i{$3:=0;$4:=0;'+stmt*20+'^$4;}')
        self.assertEqual(r['hoisted_integer_loop_bounds']+r['hoisted_integer_loop_products'],16)
        f,b,r=move('@1(iii)i{$3:=0;$4:=0;'+stmt+'$4=$4+1;'*1600+'^$4;}')
        self.assertIs(f,b);self.assertFalse(r)
        # The body reuses slot 5 in separate lexical blocks and different
        # types; a multiplication of the *local* int may not be hoisted.
        f,b,r=move('@1(iii)i{$3:=0;$4:=0;~$3<$0-1{{$5:=$1;$4=$4+$5*$2;}{$5:=1.5;!$5;}$3=$3+1;}^$4;}')
        self.assertEqual(r['hoisted_integer_loop_products'],0)
    def test_other_levels_and_targets_remain_byte_identical(self):
        src='@0()i{$0:=x10();$1:=0;$2:=0;~$1<$0-1{$2=$2+$0*$0;$1=$1+1;}^$2;}'
        for opt,t,free in [('0','linux-x64',False),('1','linux-x64',False),('2','linux-x64',False),('s','linux-x64',False),('3','windows-x64',False),('3','linux-x64',True)]:
            # Avoid runtime operations in freestanding and cross target.
            prog='@0()i{$0:=0;$1:=1;~$0<4{$1=$1+$0;$0=$0+1;}$2:=0;$3:=0;~$2<$1-1{$3=$3+$1*$1;$2=$2+1;}^$3;}' if free or t=='windows-x64' else src
            aa=[]
            for enabled in (False,True):
                report={};aa.append(native_x64.generate(parse(prog),opt=opt,target=t,freestanding=free,report=report,hoist_loop_values=enabled));self.assertFalse(report.get('hoisted_integer_loop_bounds'))
            self.assertEqual(*aa)
    def test_changed_and_declared_inside_inline_condition(self):
        # A compiler-internal expression can contain its own block and return.
        # The initial checker doesn't parse inline as a source opcode.
        f=next(iter(parse('@1(iii)i{$3:=0;$4:=0;~$3<$0-1{$4=$4+$1*$2;$3=$3+1;}^$4;}')))
        from optimizer import node
        w=f.body.a[0][2]; product=next(q for q in walk(w.a[1]) if q.op=='*')
        words=w.a[1].a[0]
        ib=node(w.a[1],'block',(node(product,'set',1,node(product,'int',9)),node(product,'return',node(product,'int',0)),))
        inline=node(product,'inline',ib)
        w.a[1].a=((node(product,'print',inline),*words),)
        r={};b=hoist_loop_values(f,r);self.assertEqual(r['hoisted_integer_loop_products'],0)
        self.assertTrue(any(x.op=='*' for x in walk(next(x for x in walk(b.body) if x.op=='while'))))

@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower()=='x86_64','native Linux x86-64')
class LoopValueExecution(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
    def builds(self,src,extra=()):
        source=self.d/'test.nr';source.write_text(src);result=[]
        for i,flags in enumerate((['--no-hoist-loop-values'],[])):
            image=self.d/str(i);p=run(sys.executable,ROOT/'niral.py','build',source,'-O','3',*extra,*flags,'-o',image);self.assertEqual(p.returncode,0,p.stderr);result.append(image)
        return source,result
    def test_randomized_wrapping_bounds_products_and_nested_reentry(self):
        # Each outer iteration changes the product's input. Bounds near the
        # signed endpoints deliberately wrap; the independent 3-iteration
        # cap bounds runtime without weakening that comparison.
        src="""@0()i{$0:=x5(x11(1));$1:=0;~$1<x1($0){
         $2:=x7($0,$1);$3:=x7($0,$1+8);$4:=x7($0,$1+16);$5:=0;$6:=0;
         ~$5<3{$7:=0;~$7<$2-1{$6=$6+$3*$4;$7=$7+1;?$7==3{$7=9223372036854775807;}}
         $3=$3+1;$5=$5+1;}!$6;$1=$1+24;}^0;}"""
        rng=random.Random(937);M=1<<63
        ns=[-M,-M+1,-1,0,1,2,3,4,M-1]; vals=[-M,-M+1,-1,0,1,2,M-2,M-1]
        cases=[(n,a,b) for n in ns for a in vals for b in vals]
        for _ in range(128): cases.append((rng.choice(ns),rng.randrange(-M,M),rng.randrange(-M,M)))
        inp=self.d/'in';inp.write_bytes(b''.join(struct.pack('<qqq',*t) for t in cases))
        expected=''.join(f'{wrap(sum(min(3,max(0,wrap(n-1)))*wrap(wrap(a+y)*b) for y in range(3)))}\n' for n,a,b in cases).encode()
        source,es=self.builds(src)
        r=json.loads(run(sys.executable,ROOT/'niral.py','opt-report',source).stdout)['counts']
        self.assertGreaterEqual(r.get('hoisted_integer_loop_products',0),1)
        for exe in es:
            p=run(exe,inp);self.assertEqual((p.returncode,p.stdout,p.stderr),(0,expected,b''))
    def test_zero_trip_and_observable_error_order(self):
        # Niral stdout is flushed on the checked runtime error path.
        src="""@0()i{$0:=x5(x11(1));$1:=x7($0,0);$2:=x7($0,8);$3:=x7($0,16);
          $4:=0;~$4<$1-1{!$4;?$4>0{!x2($0,$2);!7/$3;}!$2*$3;$4=$4+1;}^0;}"""
        _,exes=self.builds(src)
        for size,offset,div in ((0,999,0),(2,999,0),(3,999,0),(3,0,0),(3,0,1)):
            buf=self.d/'in';buf.write_bytes(struct.pack('<qqq',size,offset,div))
            outputs=[(p.returncode,p.stdout,p.stderr) for exe in exes for p in (run(exe,buf),)]
            self.assertEqual(*outputs);self.assertEqual(outputs[0][0]==0,size<3 or (offset==0 and div!=0))
            if size>=3 and (offset or div==0):
                self.assertTrue(outputs[0][1].startswith(b'0\n0\n1\n'))
    def test_byte_search_matches_overlapping_last_and_absent_patterns(self):
        _,exes=self.builds((ROOT/'benchmarks/loop-values/find-bytes.nr').read_text())
        inp,needle,out=(self.d/name for name in ('input','needle','mask'))
        for blob,pat in [(b'aaaa',b'aa'),(b'aaaa',b'ab'),(b'aba',b'ba'),(b'',b'a'),(b'ab',b'abcdef'),(b'\x00\xff\x00\xff',b'\xff')]:
            inp.write_bytes(blob);needle.write_bytes(pat)
            hits=[i for i in range(len(blob)) if blob.startswith(pat,i)]
            for exe in exes:
                out.unlink(missing_ok=True);q=run(exe,inp,needle,out)
                self.assertEqual((q.returncode,q.stdout),(0,f'{len(hits)}\n{sum(hits)}\n'.encode()))
                self.assertEqual(out.read_bytes(),bytes(i in hits for i in range(len(blob))))
        needle.write_bytes(b'')
        for exe in exes:self.assertEqual(run(exe,inp,needle).returncode,2)
    def test_public_source_packed_run_and_c_backend_diagnostic(self):
        src='@0()i{$0:=x10();$1:=0;$2:=0;~$1<$0-1{$2=$2+$0*$0;$1=$1+1;}!$2;^0;}'
        p,exes=self.builds(src)
        nb=self.d/'test.nb';q=run(sys.executable,ROOT/'niral.py','pack',p,'-o',nb);self.assertEqual(q.returncode,0,q.stderr)
        built=self.d/'packexe';q=run(sys.executable,ROOT/'niral.py','build',nb,'-O3','-o',built);self.assertEqual(q.returncode,0,q.stderr);self.assertEqual(built.read_bytes(),exes[1].read_bytes())
        for f in (p,nb):
            q=run(sys.executable,ROOT/'niral.py','run',f,'-O3');self.assertEqual((q.returncode,q.stdout),(0,b'0\n'),q.stderr)
        for exe in (*exes,built):
            q=run(exe,'a','b');self.assertEqual((q.returncode,q.stdout),(0,b'18\n'),q.stderr)
        q=run(sys.executable,ROOT/'niral.py','build',p,'--backend','c','--no-hoist-loop-values','-o',built)
        self.assertNotEqual(q.returncode,0);self.assertIn(b'direct native backend',q.stderr)

if __name__=='__main__':unittest.main()
