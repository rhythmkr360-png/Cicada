"""General x23 float/range/loop validation; no renderer-specific compiler operations."""
import json,os,random,re,shlex,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import niral
from gpu_kernel import compile_glsl,build_spirv,c_header
from gpu.build_runner import build
from kernel_ranges import MAX,MIN
RANGE_KERNEL='''@7(d)d=-(($0*(-2.0)+0.25)/4.0)
@4(iii)i{
 $3:=d($1%513-256)/32.0;$4:=d($2%127)/16.0;$5:=0.0;
 $6:=0;~$6<16{
  $7:=d($6)/8.0;
  ?$1%2==0{$5=$5+@7($3-$4+$7);}:{$5=$5-($3+$7)*0.5;}
  $6=$6+1;
 }
 $8:=0;~$8<0{$5=$5+2.0;$8=$8+1;}
 ^i($5)*17+$2%97+i($3>=$4)+2*i(b($5))+4*i(d($3!=$4)>0.0);
}'''
HOST='''@0()i{$0:=x5(x11(1));$1:=x5(x11(2));$2:=x5(x11(3));x23(4,$0,$1,x7($2,0),x7($2,8),4);x6(x11(4),$1);^0;}'''
def job(f):return f+'\n'+HOST
def cmd(*a,**kw):return subprocess.run(list(map(str,a)),capture_output=True,text=True,timeout=90,**kw)
def checked(src):fs=niral.Parser(src).program();niral.Checker(fs).check();return fs
def compiler(src):return compile_glsl(checked(src),4,niral.Error)
def rem(x,n):return x%n if x>=0 else -((-x)%n)
def ref(i,v,seed):
    x=(v%513-256)/32;y=rem(seed,127)/16;value=0.
    for j in range(16):
        if v%2==0:value-=((x-y+j/8)*-2+.25)/4
        else:value-=(x+j/8)*.5
    return (int(value)*17+rem(seed,97)+(x>=y)+2*(value!=0)+4*(x!=y))&0xffffffff
class PortableShaderProof(unittest.TestCase):
    def test_valid_typed_source_packed_ast_and_integer_loop(self):
        fs=checked(job(RANGE_KERNEL));g=compile_glsl(fs,4,niral.Error)
        self.assertIn('double nr_mul',g);self.assertIn('while (',g);self.assertIn('double f7',g)
        packed=niral.Reader(niral.pack(fs)).program();niral.Checker(packed).check();self.assertEqual(g,compile_glsl(packed,4,niral.Error))
        z=compiler(job('@4(iii)i{$3:=0;$4:=2;~$4<5{$5:=0;~$5<3{$3=$3+1;$5=$5+1;}$4=$4+1;}^$3;}'))
        self.assertNotIn('double',z);self.assertEqual(z.count('while ('),2)
    def test_rejects_unbounded_skipped_or_mutated_induction(self):
        for body in ('~T{}','$3:=$1;~$3<2{$3=$3+1;}','$3:=0;~$3<257{$3=$3+1;}',
             '$3:=0;~$3<$2{$3=$3+1;}','$3:=0;~$3<4{$3=$3+2;}',
             '$3:=0;~$3<4{?$1==0{$3=$3-1;}$3=$3+1;}','$3:=0;~$3<4{$3=$3+1;$4:=$3;}',
             '$3:=0;~$3<4{$3=$3+1;$3=$3+1;}',
             '$3:=0;~$3<0{~T{}$3=$3+1;}'):
            with self.subTest(body=body),self.assertRaisesRegex(niral.Error,'loops require'):
                compiler(job('@4(iii)i{'+body+'^0;}'))
        with self.assertRaisesRegex(niral.Error,'budget'):
            compiler(job('@4(iii)i{$3:=0;~$3<256{$4:=0;~$4<256{$4=$4+1;}$3=$3+1;}^0;}'))
        # Previously admitted integer CPU workers keep their old contract.
        checked(job('@4(iii)i{$3:=$1;~$3>0{$3=$3-1;}^$3;}'))
    def test_sign_range_narrowing_precision_overflow_and_effects_fail_closed(self):
        self.assertIn('double',compiler(job('@4(iii)i{?$2==0{^i(-9223372036854775808.0);}^i(d($2%65536)/256.0);}')))
        for expr,why in [('i(d($2))','not proved exact'),('i(d($2+1))','not proved exact'),
            ('i(9223372036854775808.0)','inside signed i64'),('i(-18446744073709551616.0)','inside signed i64'),
            ('i(0.1)','not proved exact'),('i(1e-200)','not proved exact'),('i(s(4.0))','sqrt'),
            ('i(1.0/0.0)','power of two'),('i(1.0/3.0)','power of two'),
            ('i(1.0/d($1%4))','power of two'),('i(1.0/1.0e-200)','floating-point'),
            ('i(d($1%16777216)*d($1%16777216))','not proved exact')]:
            with self.subTest(expr=expr),self.assertRaisesRegex(niral.Error,why):compiler(job('@4(iii)i='+expr))
        with self.assertRaisesRegex(niral.Error,'effect'):
            compiler(job('@4(iii)i{?F{x4($1);}^i(0.5);}'))
        # Do not let a shared root or shared helper smuggle floats into x22.
        for calls in ('x22(4,1,2,0,0,1);x23(4,1,2,0,0,1);','x23(4,1,2,0,0,1);x22(4,1,2,0,0,1);',
                      'x23(4,1,2,0,0,1);x22(5,1,2,0,0,1);'):
            with self.assertRaisesRegex(niral.Error,'floating-point|integer/boolean'):
                checked('@4(iii)i=@6($0) @5(iii)i=@6($0) @6(i)i=i(0.5) @0()i{'+calls+'^0;}')
    @unittest.skipUnless(all(shutil.which(t) for t in ('glslangValidator','spirv-val','spirv-dis')),'optional Vulkan SPIR-V tools')
    def test_spirv_has_actual_fp64_bounded_loops_no_f32_fastmath_or_contractions(self):
        s=build_spirv(compiler(job(RANGE_KERNEL)),niral.Error)
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'m.spv';p.write_bytes(s);out=cmd('spirv-dis',p,check=True).stdout
        self.assertIn('OpCapability Float64',out);self.assertIn('OpTypeFloat 64',out);self.assertIn('OpLoopMerge',out)
        for bad in ('OpTypeFloat 32','RelaxedPrecision','FPFastMathMode','OpFDiv','Fma '):self.assertNotIn(bad,out)
        ids=set(re.findall(r'(%\w+) = OpF(?:Add|Sub|Mul) ',out));no_contract=set(re.findall(r'OpDecorate (%\w+) NoContraction',out))
        self.assertGreaterEqual(len(ids),3);self.assertFalse(ids-no_contract)
        self.assertIn(b'NIRAL_REQUIRES_FLOAT64 1',c_header(s,4))
        i=build_spirv(compiler(job('@4(iii)i=$1%97')),niral.Error);self.assertIn(b'NIRAL_REQUIRES_FLOAT64 0',c_header(i,4))
@unittest.skipUnless(sys.platform.startswith('linux'),'Linux x64 dispatch')
class PortableKernelExecution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup);cls.root=Path(cls.tmp.name)
        cls.src=cls.root/'e.nr';cls.src.write_text(job(RANGE_KERNEL))
    def test_all_native_optimization_levels_exact_on_edges(self):
        raw=struct.pack('<7I',0,0xffffffff,0x80000000,1,512,513,12345);seed=MIN
        inp=self.root/'inputs';out=self.root/'native-out';cfg=self.root/'cfg';ini=self.root/'empty'
        inp.write_bytes(raw);ini.write_bytes(b'X'*31);cfg.write_bytes(struct.pack('<qq',7,seed))
        want=struct.pack('<7I',*(ref(i,v,seed) for i,v in enumerate(struct.unpack('<7I',raw))))+b'XXX'
        for o in ['0','1','2','3','s']:
            exe=self.root/('native-'+o);cmd(sys.executable,ROOT/'niral.py','build',self.src,'-O',o,'-o',exe,check=True);cmd(exe,inp,ini,cfg,out,check=True)
            self.assertEqual(out.read_bytes(),want,o)
    @unittest.skipUnless(all(shutil.which(t) for t in ('glslangValidator','spirv-val')),'optional Vulkan SPIR-V tools')
    def test_real_float_dispatch_partial_groups_and_feature_gate(self):
        d=self.root;probe=d/'probe.c';probe.write_text('#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,"vkCreateInstance");}')
        cc=shlex.split(os.environ.get('CC','cc'))
        if cmd(*cc,probe,*shlex.split(os.environ.get('NIRAL_VULKAN_LIB','-lvulkan')),'-o',d/'probe').returncode:self.skipTest('Vulkan headers/loader unavailable')
        vk=d/'vk';build(self.src,4,vk);r=cmd(vk,'--list')
        if r.returncode or not any(x['x23_limits'] for x in json.loads(r.stdout)):self.skipTest('no Vulkan int64+float64 compute device')
        rng=random.Random(681);words=[0,0xffffffff,0x80000000,1,512,513,128]+[rng.getrandbits(32) for _ in range(62)];raw=struct.pack('<69I',*words)
        inp=d/'gpu-in';init=d/'gpu-init';out=d/'gpu-out';inp.write_bytes(raw);init.write_bytes(b'X'*(len(raw)+3))
        for count,seed in ((0,0),(1,-1),(63,MIN),(64,MAX),(65,-481),(69,733)):
            out.unlink(missing_ok=True)
            q=cmd(vk,'--allow-software','--initial',init,inp,out,count,seed,check=True)
            self.assertTrue(json.loads(q.stdout)['shader_float64_enabled'])
            self.assertEqual(out.read_bytes(),struct.pack('<%dI'%count,*(ref(i,v,seed) for i,v in enumerate(words[:count])))+b'X'*(len(raw)+3-count*4))
        self.assertEqual(inp.read_bytes(),raw)
        # Capability-negative simulation only: hide Float64 in the advertised
        # device features, never enable a feature the real device doesn't have.
        mask=d/'no-fp.c';mask.write_text('#define _GNU_SOURCE\n#include <dlfcn.h>\n#include <vulkan/vulkan.h>\nVKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceFeatures(VkPhysicalDevice d,VkPhysicalDeviceFeatures*f){PFN_vkGetPhysicalDeviceFeatures real=(PFN_vkGetPhysicalDeviceFeatures)dlsym(RTLD_NEXT,"vkGetPhysicalDeviceFeatures");real(d,f);f->shaderFloat64=VK_FALSE;}\n')
        shim=d/'no-fp.so';cmd(*cc,'-shared','-fPIC',mask,'-ldl','-o',shim,check=True);env={**os.environ,'LD_PRELOAD':str(shim)}
        ls=json.loads(cmd(vk,'--list',env=env,check=True).stdout);self.assertTrue(ls);self.assertFalse(any(x['shader_float64'] or x['x23_limits'] for x in ls))
        out.unlink();q=cmd(vk,'--allow-software',inp,out,1,0,env=env);self.assertEqual(q.returncode,2);self.assertIn('shaderFloat64',q.stderr);self.assertFalse(out.exists())
        integers=d/'int.nr';integers.write_text(job('@4(iii)i=$1+1'));invk=d/'int-vk';build(integers,4,invk)
        q=cmd(invk,'--allow-software',inp,out,1,0,env=env,check=True);self.assertFalse(json.loads(q.stdout)['shader_float64_enabled']);self.assertEqual(out.read_bytes(),struct.pack('<I',1))
