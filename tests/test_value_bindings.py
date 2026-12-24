"""Native call-by-value IR bindings: effects, traps, wrap, float bits and budgets."""
import platform,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import niral,native_x64
from optimizer import walk
from block_inline import expand
def parse(s):
    f=niral.Parser(s).program();niral.Checker(f).check();return f
def gen(src,bind=True,**kw):
    r={};image=native_x64.generate(parse(src),opt='3',bind_reused_args=bind,report=r,**kw);return image,r
def cmd(*a):return subprocess.run(list(map(str,a)),capture_output=True,timeout=60)
class BindingIR(unittest.TestCase):
    def test_fresh_typed_bindings_do_not_mutate_wire_ast(self):
        src='@5(dd)d=$0*$0+$1*$1 @1(dd)d=@5($0+0.5,$1-0.25) @0()i=0'
        fs=parse(src);packed=niral.pack(fs);stats={};out=expand(fs,stats,'3')
        self.assertEqual(niral.pack(fs),packed);self.assertEqual(stats['value_bound_leaf_calls'],1)
        t=next(f for f in out if f.id==1).body;self.assertEqual(t.op,'inline')
        stmts=t.a[0].a[0];ids=[s.a[0] for s in stmts if s.op=='decl']
        self.assertEqual(len(set(ids)),2);self.assertTrue(all(i>1 for i in ids))
        self.assertTrue(all(s.typ=='d' for s in stmts if s.op=='decl'))
        self.assertEqual([s.a[-1].op for s in stmts if s.op=='decl'],['+','-'])
        uses=[v.a[0] for v in walk(stmts[-1]) if v.op=='var'];self.assertEqual(uses,[ids[0],ids[0],ids[1],ids[1]])
    def test_capped_call_size_and_per_caller_expansion_budget(self):
        s='@5(i)i=$0*$0 @6('+'i'*9+')i=$0*$0 @8(i)i='+('$0+'*18)+'$0 '
        src=s+'@1(i)i{$1:=0;'+('$1=@5($1+1);'*600)+'^@6($1+1,0,0,0,0,0,0,0,@8($0+2));} @0()i=0'
        r={};trans=expand(parse(src),r,'3');x=next(f for f in trans if f.id==1);calls=[n.a[0] for n in walk(x.body) if n.op=='call']
        self.assertGreater(r['value_bound_leaf_calls'],0);self.assertLess(r['value_bound_leaf_calls'],600)
        self.assertIn(5,calls);self.assertIn(6,calls);self.assertIn(8,calls)
        # Non-repeated computed arguments and two plain variables keep the prior path.
        r={};expand(parse('@4(ii)i=$0+$0+$1 @1(ii)i=@4($0,$1+1) @0()i=0'),r,'3');self.assertFalse(r.get('value_bound_leaf_calls',0))
    def test_flags_and_target_behavior(self):
        src='@5(i)i=$0*$0 @4(i)i=@5($0+1) @0()i=@4(11)%256'
        for target in ('windows-x64','linux-x64'):
            a,_=gen(src,target=target);self.assertEqual(a[:2],b'MZ' if target=='windows-x64' else b'\x7fE')
        self.assertEqual(native_x64.generate(parse(src),opt='2'),native_x64.generate(parse(src),opt='2',bind_reused_args=False))
        with tempfile.TemporaryDirectory() as d:
            s=Path(d)/'source.nr';s.write_text(src);p=cmd(sys.executable,ROOT/'niral.py','build',s,'--backend','c','--no-bind-reused-args','-o',Path(d)/'out')
            self.assertEqual(p.returncode,2);self.assertIn(b'direct native backend only',p.stderr)
@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64'),'native Linux x86-64 execution')
class BindingExecution(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def diff(self,src,args=(),stdout=None,code=0,needle=None,require=True):
        ans=[]
        for name,enabled in [('old',False),('new',True)]:
            exe=self.d/name;im,r=gen(src,enabled);exe.write_bytes(im);exe.chmod(0o755);p=cmd(exe,*args)
            ans.append((p.returncode,p.stdout,p.stderr))
            if require:self.assertEqual(bool(r.get('value_bound_leaf_calls',0)),enabled)
        self.assertEqual(ans[0],ans[1]);self.assertEqual(ans[1][0],code,ans[1])
        if stdout is not None:self.assertEqual(ans[1][1],stdout)
        if needle:self.assertIn(needle,ans[1][2])
    def test_nested_effects_including_unused_actual_are_once_and_in_source_order(self):
        src='@1(i)i{!$0;^$0;} @5(iii)i=$0*$0+$1 @0()i{!@5(@1(11),@1(22),@1(33));^0;}'
        self.diff(src,stdout=b'11\n22\n33\n143\n')
        # Value observed before a later argument mutates its underlying buffer.
        src='@6(ii)i{x3($0,0,$1);^$1;} @5(iii)i=$0*10+$0+$2 @0()i{$0:=x0(1);x3($0,0,5);!@5(x2($0,0),@6($0,7),x2($0,0));!x2($0,0);^0;}'
        self.diff(src,stdout=b'62\n7\n')
    def test_eagerness_outer_short_circuit_and_trap_precedence(self):
        src='@1(i)i{!$0;^$0;} @5(bii)b=$0&&($1+$1!=$2) @0()i{!i(@5(F,@1(11),@1(22)));^0;}'
        self.diff(src,stdout=b'11\n22\n0\n')
        src='@1(i)i{!$0;^$0;} @5(iii)i=$0*$0 @0()i{$0:=x0(1);!@5(@1(9),x2($0,1),@1(88));^0;}'
        self.diff(src,stdout=b'9\n',code=70)
        # A trap in the callee occurs only after every actual has been bound.
        src='@1(i)i{!$0;^$0;} @5(iii)i=$0*$0/$1 @0()i{!@5(@1(5),@1(0),@1(19));^0;}'
        self.diff(src,stdout=b'5\n0\n19\n',code=70)
        src='@1(i)i{!$0;^$0;} @5(i)i=$0*$0 @0()i{$0:=x10()==2;?$0&&@5(@1(7))>0{^1;}^0;}'
        self.diff(src,stdout=b'');self.diff(src,['yes'],stdout=b'7\n',code=1)
    def test_signed_wrap_nested_argument_and_packed_inputs(self):
        src='@5(ii)i=$0*$0+$1*$1 @0()i{$0:=x5(x11(1));$1:=0;~$1<x1($0){!@5(x7($0,$1)+1,@5(x7($0,$1)-1,x7($0,$1)));$1=$1+8;}^0;}'
        inp=self.d/'in';values=[0,1,-1,2**63-1,-2**63,2**54+117,-4093];inp.write_bytes(struct.pack('<7q',*values))
        wrap=lambda v:((v+2**63)%2**64)-2**63
        want=''.join(str(wrap((n+1)**2+((n-1)**2+n*n)**2))+'\n' for n in values).encode()
        self.diff(src,[inp],stdout=want)
        f=parse(src);packed=niral.Reader(niral.pack(f)).program();niral.Checker(packed).check()
        self.assertEqual(native_x64.generate(packed,opt='3'),native_x64.generate(f,opt='3'))
    def test_float_bit_preservation_signed_zeros_subnormals_nan_infinities(self):
        # Bit comparisons are stronger than text comparisons, particularly for
        # negative zero and NaN payloads. No fast math reassociation permitted.
        src='@5(d)d=$0+$0 @0()i{$0:=x5(x11(1));$1:=x0(x1($0));$2:=0;~$2<x1($0){x17($1,$2,@5(x16($0,$2)));$2=$2+8;}x6(x11(2),$1);^0;}'
        words=[0,1<<63,1,(1<<63)+1,0x3ff0000000000000,0x7ff0000000000000,0xfff0000000000000,0x7ff8000000004321,0x7ff0000000002711,0x7fefffffffffffff]
        inp=self.d/'in';inp.write_bytes(struct.pack('<%dQ'%len(words),*words));outputs=[]
        for enabled in (False,True):
            b,r=gen(src,enabled);exe=self.d/f'bin{enabled}';out=self.d/f'r{enabled}';exe.write_bytes(b);exe.chmod(0o755)
            self.assertEqual(cmd(exe,inp,out).returncode,0);self.assertEqual(bool(r.get('value_bound_leaf_calls',0)),enabled);outputs.append(out.read_bytes())
        self.assertEqual(outputs[0],outputs[1]);got=struct.unpack('<%dQ'%len(words),outputs[1])
        self.assertEqual(got[:5],(0,1<<63,2,(1<<63)+2,0x4000000000000000));self.assertEqual(got[5:7],tuple(words[5:7]))
