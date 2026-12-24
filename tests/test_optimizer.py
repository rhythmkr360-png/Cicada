"""Optimizer regression, machine-instruction, and differential checks."""
from pathlib import Path
import os
import random
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral
import native_x64

class OptimizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d=Path(self.tmp.name)
    def emit(self,code,level='3',tests=False,report=None,target=None):
        p=self.d/'program.nr';p.write_text(code)
        fs,_=niral.load(p)
        return native_x64.generate(fs,target=target,tests=tests,opt=level,report=report)
    def run_code(self,code,level='3',tests=False,report=None):
        exe=self.d/('test.exe' if os.name=='nt' else 'test')
        exe.write_bytes(self.emit(code,level,tests,report));exe.chmod(0o755)
        p=subprocess.run([str(exe)],capture_output=True,text=True,timeout=5)
        return p.returncode,p.stdout,p.stderr
    def equal_levels(self,code,expected=None,tests=False):
        baseline=self.run_code(code,'0',tests)
        for level in ('1','2','3','s'):
            self.assertEqual(self.run_code(code,level,tests),baseline,level)
        if expected is not None:self.assertEqual(baseline,expected)
        return baseline

    def test_typed_abi_mixed_register_and_stack_arguments(self):
        tys='dididididididididd'
        params=','.join(str(i+1)+('.0' if v=='d' else '') for i,v in enumerate(tys))
        # Recursive function prevents inlining. Both register banks overflow.
        # Shift IDs without accidentally changing multi-digit references.
        body='+'.join('$'+str(i+1) if t=='d' else 'd($'+str(i+1)+')' for i,t in enumerate(tys))
        code='@1(i'+tys+')d{?$0==0{^'+body+';}^@1($0-1,'+','.join('$'+str(i+1) for i in range(len(tys)))+');}'
        code+='\n@2(d)d=$0*2.0\n@0()i{!@1(2,'+params+');!@1(0,'+params.replace('1.0,','@2(0.5),',1)+');^0;}'
        expected=str(len(tys)*(len(tys)+1)//2)
        self.equal_levels(code,(0,expected+'\n'+expected+'\n',''))

    def test_scalar_xmm_register_copy_preserves_fp_bits_and_win64_upper_lanes(self):
        # No arithmetic may canonicalize this payload, signed zero, or a
        # subnormal. Pass each through a real, recursive formal parameter.
        bits=[0, -(1<<63), 1, 0x7ff8000000000042, 0x7ff0000000000000]
        s=('@1(id)d{?$0==0{^$1;}^@1($0-1,$1);}'
           '@0()i{$0:=x0(8);'
           +''.join(f'x8($0,0,{b});x17($0,0,@1(2,x16($0,0)));!x7($0,0);' for b in bits)
           +'x4($0);^0;}')
        self.equal_levels(s,(0,''.join(str(v)+'\n' for v in bits),''))
        from typed_x64 import TypedCompiler
        for target,expected in [('linux-x64','66 44 0f 28 c1'),('windows-x64','f2 44 0f 10 c1')]:
            c=TypedCompiler([],target)
            c.fmove(1,8);c.fmove(8,8);c.fmove(8,0)
            self.assertEqual(bytes(c.m.buf),bytes.fromhex(expected+' 66 41 0f 28 c0'))

    def test_inline_block_returns_effects_and_slot_reuse(self):
        code='''@1(di)d{!$1;?$0<0.0{^-$0;}$2:=$0+1.0;^$2;}
@2(d)d{$1:=@1($0,7);$2:=@1(-$0,8);^$1+$2;}
@0()i{$0:=2.0;$1:=@2($0);!$1;!$0;^0;}
'''
        self.equal_levels(code,(0,'7\n8\n5\n2\n',''))
        r={};self.run_code(code,report=r)
        self.assertGreater(r.get('block_inlined_calls',0),0)

    def test_sqrt_roundtrip_and_nan_branch(self):
        s='''@1(d)d=s($0)
@2(d)i{?$0<0.0{^1;}?$0==0.0{^2;}?$0!=0.0{^3;}^4;}
@0()i{!@1(81.0);!@2(@1(-1.0));!@1(2.0);^0;}
'''
        self.equal_levels(s,(0,'9\n3\n1.4142135623730951\n',''))
        source=self.d/'sqrt.nr';source.write_text(s)
        import shutil
        packed=self.d/'sqrt.nb'
        subprocess.run([sys.executable,str(ROOT/'niral.py'),'pack',str(source),'-o',str(packed)],check=True,capture_output=True)
        fs,_=niral.load(packed)
        r={};binary=native_x64.generate(fs,opt='3',report=r)
        self.assertRegex(binary, rb'\xf2[\x40-\x4f]?\x0f\x51')
        self.assertGreater(r.get('hardware_square_roots',0),0)
        if shutil.which('cc'):
            p=subprocess.run([sys.executable,str(ROOT/'niral.py'),'run',str(packed),'--backend','c'],capture_output=True,text=True,check=True)
            self.assertEqual(p.stdout,'9\n3\n1.4142135623730951\n')

    def test_branch_relaxation_relocates_internal_and_external(self):
        m=native_x64.Machine()
        m.label('begin')
        m.jump('next');m.label('next')
        m.branch(native_x64.E,'near');m.raw(b'\x90'*7);m.label('near')
        m.branch(native_x64.NE,'begin')
        m.branch(native_x64.E,'far');m.raw(b'\x90'*160);m.label('far')
        m.rel('48 8d 05','external')
        short,removed=m.relax()
        self.assertEqual((short,removed),(2,1))
        b=m.finalize(0x1000,{'external':0x2000})
        self.assertEqual(b[:2],b'\x74\x07')
        self.assertEqual(b[9],0x75);self.assertEqual(struct.unpack('<b',b[10:11])[0],-11)
        self.assertEqual(b[11:13],b'\x0f\x84')
        self.assertEqual(struct.unpack('<i',b[-4:])[0],0x2000-(0x1000+len(b)))

    def test_specialization_preserves_mutation_and_effect_order(self):
        s='''@1(id)d{?$0<=0{^$1;}?$1>0.0{$1=$1+1.0;}^@1($0-1,$1*2.0);}
@2(d)d{!7;^$0;}
@0()i{!@1(3,2.0);!@1(2,@2(3.0));!@1(2,-2.0);^0;}
'''
        self.equal_levels(s,(0,'30\n7\n18\n-8\n',''))
        r={};self.run_code(s,report=r)
        self.assertGreater(r.get('specialized_functions',0),0)
        self.assertGreater(r.get('specialized_literal_arguments',0),0)

    def test_register_liveness_deferred_reads_and_inline_returns(self):
        s='''@1(i)i{$1:=$0+11;!$1;^$1;}
@2(iii)i{?$0==0{^$1*100+$2;}^@2($0-1,$1,$2);}
@3(i)i{$1:=@1($0);$2:=@2($0,$1,@1($0+1));!$2;^$1+@1($0+2);}
@0()i{!@3(2);^0;}
'''
        self.equal_levels(s,(0,'13\n14\n1314\n15\n28\n',''))
        r={};self.run_code(s,report=r)
        self.assertGreater(r.get('interference_edges',0),0)

    def test_branchless_bounds_preserve_nan_signed_zero_and_order(self):
        s='''@1(d)d{?$0<0.0{^0.0;}?$0>1.0{^1.0;}^$0;}
@2(d)d{?$0>1.0{^1.0;}?$0<0.0{^0.0;}^$0;}
@3(d)d{?$0<2.0{^2.0;}?$0>1.0{^1.0;}^$0;}
@4(d)i{!@1($0);!@2($0);!@3($0);!1.0/@1($0);^0;}
@0()i{@4(-0.0);@4(0.0/0.0);@4(-3.0);@4(0.5);@4(3.0);^0;}
'''
        self.equal_levels(s)
        r={};self.run_code(s,report=r)
        self.assertGreater(r.get('branchless_float_bounds',0),0)

    def test_invariant_hoisting_and_external_register_preservation(self):
        s='''@1(dd)d{$2:=($0*$0+$1*$1);!$2;$3:=$0*$0+$1*$1;!$3;^$2+($0*$0+$1*$1);}
@2(d)d{!$0;^$0+1.0;}
@3(d)d{$1:=@2($0);$2:=$1*2.0;!$1;!$2;^$2+$1;}
@0()i{!@1(3.0,4.0);!@3(2.0);^0;}
'''
        self.equal_levels(s,(0,'25\n25\n50\n2\n3\n6\n9\n',''))
        r={};self.run_code(s,report=r)
        self.assertGreater(r.get('external_float_preservations',0),0)

    def test_immutable_parameter_expression_hoisted(self):
        x='$0*$0+$1*$1'
        # Keep this routine out of the small-block inliner; its repeated
        # expressions span print effects, but the parameters are immutable.
        s='@1(dd)d{'+('!'+x+';')*26+'^'+x+';}\n@0()i{!@1(3.0,4.0);^0;}'
        self.equal_levels(s,(0,'25\n'*27,''))
        r={};self.run_code(s,report=r)
        self.assertGreater(r.get('hoisted_invariant_expressions',0),0)
        self.assertGreater(r.get('reused_invariant_expressions',0),0)

    def test_flow_coloring_randomized_structured_programs(self):
        rng=random.Random(7412);defs=[];calls=[]
        for i in range(1,36):
            n=rng.randint(1,9);k=rng.randint(1,20)
            defs.append(f'@{i}(id)d{{$2:=$1+{k}.0;$3:=$1*2.0;$4:={n};~$4>0{{?$0%2==0{{$5:=$2*$3;$2=$5/2.0;}}:{{$5:=$2+$3;$3=$5*0.5;}}$0=$0+1;$4=$4-1;}}^$2+$3;}}')
            calls.append(f'!@{i}({rng.randint(-4,4)},{rng.randint(1,4)}.0);')
        self.equal_levels('\n'.join(defs)+'\n@0()i{'+''.join(calls)+'^0;}')

    def test_constant_folding_and_dead_store(self):
        r={}
        code='@1(i)i{$1:=100+200;$2:=$0+0;$3:=8;$3=9;?T{$4:=1;!$1;}:{!123;}^$2;}\n@0()i{!@1(5);^0;}'
        self.assertEqual(self.run_code(code,report=r),(0,'300\n5\n',''))
        for k in ('constant_folds','constant_propagations','eliminated_instructions','removed_branches','dead_stores'):
            self.assertGreater(r.get(k,0),0,k)
        self.equal_levels(code)
    def test_cse_and_invalidation(self):
        code='@1(ii)i{$2:=$0*$1;$3:=$0*$1;!$2;!$3;$0=$0+1;$4:=$0*$1;!$4;^$4;}\n@0()i{!@1(7,5);^0;}'
        r={};self.assertEqual(self.run_code(code,report=r),(0,'35\n35\n40\n40\n',''))
        self.assertGreater(r.get('common_subexpressions',0),0)
        self.equal_levels(code)
    def test_inlining_does_not_duplicate_or_remove_effects(self):
        code='@1(i)i=$0+$0\n@2()i{!7;^5;}\n@3(i)i=42\n@4(i)i=$0+2\n@0()i{!@1(@2());!@3(@2());!@4(3);^0;}'
        r={};expected=(0,'7\n10\n7\n42\n5\n','')
        self.assertEqual(self.run_code(code,report=r),expected)
        self.assertGreater(r.get('inlined_calls',0),0)
        self.assertGreater(r.get('removed_functions',0),0)
        self.equal_levels(code)
    def test_traps_and_shortcircuit_preserved(self):
        cases=[
            ('@0()i{$0:=1/0;^0;}',70,'division by zero'),
            ('@1(i)i=7\n@0()i{@1(1/0);^0;}',70,'division by zero'),
            ('@0()i{$1:=0*(1/0);^0;}',70,'division by zero'),
            ('@0()i{$0:=i(0.0/0.0);^0;}',70,'float to integer out of range'),
            ('@0()i{$0:=-9223372036854775808/-1;^0;}',70,'division overflow'),
            ('@0()i{?F&&(1/0==0){!1;}^0;}',0,''),
        ]
        for code,status,err in cases:
            with self.subTest(code=code):
                result=self.equal_levels(code);self.assertEqual(result[0],status);self.assertIn(err,result[2])
    def test_loop_counts_and_rotation(self):
        s='''@1(i)i{$1:=0;~$0>0{$1=$1+$0;$0=$0-1;}^$1;}
@2(i)i{$1:=0;~$0>0{$1=$1+$0;$0=$0-2;}^$1;}
@0()i{!@1(-3);!@1(0);!@1(1);!@1(2);!@1(3);!@1(10);!@2(9);^0;}
'''
        r={};expected=(0,'0\n0\n1\n3\n6\n55\n25\n','')
        self.assertEqual(self.run_code(s,report=r),expected)
        for k in ('counted_loops','unrolled_loops','rotated_loops','fused_branches'):
            self.assertGreater(r.get(k,0),0,k)
        self.equal_levels(s)
    def test_simd_float_and_integer_machine_code(self):
        s='''@1(i)d{$1:=0.25;$2:=1.0;~$0>0{$1=$1+0.25;$2=$2+0.5;$0=$0-1;}^$1+$2;}
@2(i)i{$1:=9223372036854775807;$2:=-3;~$0>0{$1=$1+2;$2=$2+5;$0=$0-1;}^$1+$2;}
@0()i{!@1(0);!@1(1);!@1(5);!@1(-5);!@2(0);!@2(1);!@2(7);^0;}
'''
        r={};b=self.emit(s,report=r)
        self.assertGreaterEqual(r.get('simd_loops',0),2)
        self.assertIn(bytes.fromhex('66 0f 58 c1'),b) # ADDPD
        self.assertIn(bytes.fromhex('66 0f d4 c1'),b) # PADDQ
        self.equal_levels(s)
        # Cross-target encoding also contains the same packed instructions.
        win=self.emit(s,target='windows-x64')
        self.assertIn(bytes.fromhex('66 0f 58 c1'),win)
    def test_simd_rejects_dependencies(self):
        s='@1(i)d{$1:=1.0;$2:=2.0;~$0>0{$1=$1+3.0;$2=$2+$1;$0=$0-1;}^$1+$2;}\n@0()i{!@1(7);^0;}'
        r={};self.run_code(s,report=r)
        self.assertEqual(r.get('simd_loops',0),0)
        self.equal_levels(s)
    def test_range_invariant_and_fallback(self):
        s='''@1(i)i{$1:=1;~$0>0{$1=($1*123+7)%127;$0=$0-1;}^$1;}
@2(i)i{$1:=1;~$0>0{$1=($1*9223372036854775807+7)%127;$0=$0-1;}^$1;}
@3(i)i{$1:=-1;~$0>0{$1=($1*123+7)%127;$0=$0-1;}^$1;}
@0()i{!@1(250);!@2(250);!@3(250);^0;}
'''
        r={};self.run_code(s,report=r)
        self.assertGreater(r.get('proven_loop_ranges',0),0)
        self.assertGreater(r.get('range_modulo_reductions',0),0)
        self.equal_levels(s)
        r2={}
        self.run_code('@1(i)i{$1:=1;~$0>0{$1=($1*9223372036854775807+7)%127;$0=$0-1;}^$1;}\n@0()i{!@1(111);^0;}',report=r2)
        self.assertEqual(r2.get('range_modulo_reductions',0),0)
    def test_scope_known_values_and_branches(self):
        s='''@1(i)i{$1:=2;$2:=8;?$0>0{$1=4;$3:=11;!$3;} : {$1=5;$3:=12;!$3;}$2=$1+$2;{$4:=50;!$4;}$4:=2;^$2+$4;}
@0()i{!@1(1);!@1(-1);^0;}
'''
        self.equal_levels(s,(0,'11\n50\n14\n12\n50\n15\n',''))
    def test_random_differential(self):
        rng=random.Random(2718)
        defs=[]; calls=[]
        constants=[-9223372036854775808,-100,-1,0,1,2,3,7,100,2147483647,9223372036854775807]
        for fid in range(1,81):
            a,b,c=[rng.choice(constants) for _ in range(3)]
            op=rng.choice(['+','-','*','%','/'])
            d=rng.choice([1,2,3,7,31,127,2147483647,9223372036854775807]) if op in ('/','%') else c
            # All variables mutated across loops; mixes signs, wraps, branches,
            # repeated source IDs, constant propagation and expression scheduling.
            defs.append(f'@{fid}(ii)i{{$2:={a};$3:={b};~$0>0{{?$1>0{{$2=($2+$1){op}{d};}}:{{$2=($2-$1){op}{d};}}$3=$3+$2;$1=$1-1;$0=$0-1;}}^$3;}}')
            calls.append(f'!@{fid}({rng.randrange(-2,13)},{rng.randrange(-12,13)});')
        s='\n'.join(defs)+'\n@0()i{'+''.join(calls)+'^0;}'
        self.equal_levels(s)
    def test_optimizer_reports_machine_scheduling(self):
        s='@1(iii)i=$0+($1*$2)\n@2(i)i{$1:=0;~$0>0{$1=($1*123+3)%131;$0=$0-1;}^$1;}\n@0()i{!@1(1,3,4);!@2(10);^0;}'
        r={};self.emit(s,level='2',report=r)
        for k in ('register_slots','scheduled_operands','strength_reductions','bounded_reciprocal_operations'):
            self.assertGreater(r.get(k,0),0,k)
        # The short immediate reciprocal supersedes this recurrence's
        # former hoisted 64-bit magic constant. Keep testing the old path
        # explicitly rather than forcing a redundant register initialization.
        fs,_=niral.load(self.d/'program.nr');classic={}
        native_x64.generate(fs,opt='2',report=classic,bounded_reciprocals=False)
        self.assertGreater(classic.get('hoisted_constants',0),0)
        self.assertNotIn('bounded_reciprocal_operations',classic)
    def test_signed_magic_math(self):
        rng=random.Random(3819)
        for d in [3,7,11,15,127,2147483647,9223372036854775807]+[rng.randrange(3,1<<63) for _ in range(1000)]:
            if d&(d-1)==0:continue
            m,s=native_x64.signed_magic(d)
            for n in [-2**63,-2**63+1,-d,-1,0,1,d,2**63-1,rng.randrange(-2**63,2**63)]:
                q=(m*n)>>64
                if m<0:q+=n
                q=(q>>s)-(n>>63)
                self.assertEqual(q,(abs(n)//d)*(-1 if n<0 else 1))

if __name__=='__main__':unittest.main(verbosity=2)
