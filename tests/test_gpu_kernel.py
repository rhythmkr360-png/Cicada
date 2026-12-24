"""Checked GPU kernel lowering. Native dispatch tests require optional Vulkan SDK/driver."""
import json,os,random,shlex,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'gpu'));from build_runner import build
M64=(1<<64)-1;M32=(1<<32)-1
def signed(x):return ((x+(1<<63))&M64)-(1<<63)
def quot(x,d):return x//d if x>=0 else -((-x)//d)
def rem(x,d):return x-quot(x,d)*d
SOURCE='''@7(ii)b=$0<$1
@8(ib)i{?$1{^-$0;}^$0;}
@4(iii)i{
 $3:=$2+$1*4294967297;$4:=$3*6364136223846793005;
 ?$0%7==0{^i(@7($3,$4))+i($2>=0)*2+i(b($1))*4+i($2==$3)*8;}
 ?$0%7==1{^($3/7)*257+$4%13;} ?$0%7==2{^@8($4,$0%2==0);}
 ?$0%7==3{$6:=$3;$6=$6+19;?($3<=$4&&$2!=0)||!b($1){^$6%17;}^$6/65536;}
 ?$0%7==4{^$2/3+$2%5;} ?$0%7==5{^$1/2147483648;}
 ^-9223372036854775808+$4+9223372036854775807;
}
@0()i{$0:=x5(x11(1));$1:=x5(x11(2));$2:=x5(x11(3));x23(4,$0,$1,x7($2,0),x7($2,8),4);x6(x11(4),$1);^0;}'''
def expected(i,v,seed):
    a=signed(seed+v*4294967297);b=signed(a*6364136223846793005);k=i%7
    if k==0:r=int(a<b)+2*int(seed>=0)+4*int(v!=0)+8*int(seed==a)
    elif k==1:r=quot(a,7)*257+rem(b,13)
    elif k==2:r=-b if i%2==0 else b
    elif k==3:
        t=signed(a+19);r=rem(t,17) if (a<=b and seed!=0) or not v else quot(t,65536)
    elif k==4:r=quot(seed,3)+rem(seed,5)
    elif k==5:r=v//(1<<31)
    else:r=b-1
    return r&M32
def proc(*args,**kw):return subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=60,**kw)
def inputmap(body):
    return body+'\n@0()i{^x23(4,1,2,0,1,1);}'
class ShaderCompiler(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name);self.src=self.d/'a.nr';self.src.write_text(SOURCE)
    def cli(self,*args,**kw):return proc(sys.executable,ROOT/'niral.py',*args,**kw)
    def test_checked_source_and_packed_ast_same_glsl_and_validated_spirv(self):
        p=self.d/'a.nb';a=self.d/'a.comp';b=self.d/'b.comp'
        self.cli('pack',self.src,'-o',p,check=True)
        for src,out in [(self.src,a),(p,b)]:self.cli('gpu-kernel',src,4,'--format','glsl','-o',out,check=True)
        self.assertEqual(a.read_bytes(),b.read_bytes());s=a.read_text()
        for term in ['GL_EXT_shader_explicit_arithmetic_types_int64','readonly buffer Source','writeonly buffer Destination','i>=job.count','uint64_t f4','bool f7','uint64_t f8']:self.assertIn(term,s)
        self.assertNotIn('f0(',s)
        if shutil.which('glslangValidator') and shutil.which('spirv-val'):
            for src,out in [(self.src,a),(p,b)]:self.cli('gpu-kernel',src,4,'-o',out,check=True)
            self.assertEqual(a.read_bytes(),b.read_bytes());self.assertEqual(a.read_bytes()[:4],bytes.fromhex('03022307'));proc('spirv-val','--target-env','vulkan1.1',a,check=True)
            if shutil.which('spirv-dis'):
                dis=proc('spirv-dis',a,check=True).stdout;self.assertIn('OpCapability Int64',dis);self.assertIn('OpEntryPoint GLCompute',dis)
    def test_unsupported_source_is_rejected_before_output(self):
        out=self.d/'preserve';out.write_bytes(b'previous')
        for body,token in [(inputmap('@4(iii)i{?F{~T{}}^$0;}'),'loops'),(inputmap('@4(iii)i=$1/$0'),'positive literal'),
                (inputmap('@4(iii)i=@5($1) @5(i)i=x2($0,0)'),'effect'),(inputmap('@4(iii)i=@4($0,$1,$2)'),'recursive'),
                (inputmap('@4(iii)i=i(d($1))'),'floating'),('@4(iii)i=0 @0()i=0','not a literal x23')]:
            self.src.write_text(body);r=self.cli('gpu-kernel',self.src,4,'--format','glsl','-o',out)
            self.assertEqual(r.returncode,2);self.assertIn(token,r.stderr);self.assertEqual(out.read_bytes(),b'previous')
        self.src.write_text(SOURCE);r=self.cli('gpu-kernel',self.src,4,'--format','glsl','-o',self.src);self.assertIn('overwrite',r.stderr);self.assertEqual(self.src.read_text(),SOURCE)
        # Required validator/compiler cannot silently produce unvalidated modules.
        r=self.cli('gpu-kernel',self.src,4,'-o',out,env={**os.environ,'PATH':''});self.assertIn('is required',r.stderr);self.assertEqual(out.read_bytes(),b'previous')
        # Small acyclic source could otherwise expand exponentially during driver inlining.
        self.src.write_text(inputmap('@4(iii)i=@10($1)\n'+'\n'.join(f'@{i}(i)i=@{i+1}($0)+@{i+1}($0)' for i in range(10,26))+'\n@26(i)i=$0'))
        r=self.cli('gpu-kernel',self.src,4,'--format','glsl','-o',out);self.assertIn('compilation budget',r.stderr)
@unittest.skipUnless(sys.platform.startswith('linux'),'POSIX/Linux Vulkan prototype')
class VulkanDispatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not all(shutil.which(v) for v in ('glslangValidator','spirv-val',shlex.split(os.environ.get('CC','cc'))[0])):raise unittest.SkipTest('optional Vulkan offline compiler/tools missing')
        cls.temp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.temp.cleanup);cls.root=Path(cls.temp.name)
        probe=cls.root/'check.c';probe.write_text('#include <vulkan/vulkan.h>\nint main(void){return !vkGetInstanceProcAddr(0,"vkCreateInstance");}')
        r=proc(*shlex.split(os.environ.get('CC','cc')),probe,*shlex.split(os.environ.get('NIRAL_VULKAN_LIB','-lvulkan')),'-o',cls.root/'probe')
        if r.returncode:raise unittest.SkipTest('optional Vulkan C headers/loader not available')
        cls.src=cls.root/'k.nr';cls.src.write_text(SOURCE);cls.exe=cls.root/'vk';cls.cpu=cls.root/'cpu'
        build(cls.src,4,cls.exe);proc(sys.executable,ROOT/'niral.py','build',cls.src,'-O','3','-o',cls.cpu,check=True)
        ls=proc(cls.exe,'--list')
        if ls.returncode:raise unittest.SkipTest('Vulkan loader/ICD could not enumerate adapters')
        cls.devices=json.loads(ls.stdout)
        if not any(x['x23_limits'] for x in cls.devices):raise unittest.SkipTest('no Vulkan 1.1 compute adapter with shaderInt64')
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def test_actual_gpu_semantics_for_signed_and_wrapping_i64_and_cpu_differential(self):
        rng=random.Random(591);words=[0,(1<<31)-1,1<<31,M32,1,2]+[rng.getrandbits(32) for _ in range(125)]
        src=self.d/'in';template=self.d/'init';out=self.d/'out';cpuout=self.d/'cpu';cfg=self.d/'cfg';raw=struct.pack('<'+'I'*len(words),*words)+b'\xf3\xee\x12';sentinel=b'\xc5'*(len(raw)+4)
        src.write_bytes(raw);template.write_bytes(sentinel)
        for n,seed in [(0,0),(1,-1),(63,-(1<<63)),(64,(1<<63)-1),(65,-653),(129,0),(131,4294967297)]:
            cfg.write_bytes(struct.pack('<qq',n,seed));out.unlink(missing_ok=True)
            result=proc(self.exe,'--allow-software','--initial',template,src,out,n,seed,env={**os.environ,'PATH':'','PYTHONHOME':'/missing'},check=True)
            rec=json.loads(result.stdout);self.assertEqual(rec['vk_dispatch_commands'],int(n>0));self.assertEqual(rec['count'],n)
            proc(self.cpu,src,template,cfg,cpuout,check=True)
            expect=struct.pack('<'+'I'*n,*(expected(i,v,seed) for i,v in enumerate(words[:n])))+sentinel[4*n:]
            self.assertEqual(out.read_bytes(),expect);self.assertEqual(cpuout.read_bytes(),expect);self.assertEqual(src.read_bytes(),raw);self.assertEqual(template.read_bytes(),sentinel)
    def test_count_span_alias_device_and_result_fail_closed(self):
        src=self.d/'in';init=self.d/'init';out=self.d/'out';src.write_bytes(b'abcdefgh');init.write_bytes(b'xyz');alias=self.d/'alias';os.link(src,alias)
        for params,text in [
            (['--allow-software',src,out,-1,1],'count out of range'),(['--allow-software',src,out,16777217,0],'count out of range'),
            (['--allow-software',src,out,1,1<<63],'invalid seed'),(['--allow-software',src,out,'2x',1],'invalid count'),
            (['--allow-software',src,out,3,0],'input buffer too short'),(['--allow-software','--initial',init,src,out,1,0],'output buffer too short'),
            (['--allow-software','--initial',alias,src,out,0,0],'must be distinct'),(['--allow-software',src,src,0,0],'never overwrite'),
            (['--allow-software','--device',99999,src,out,1,0],'invalid Vulkan device index')]:
            q=proc(self.exe,*params);self.assertEqual(q.returncode,2);self.assertIn(text,q.stderr);self.assertFalse(out.exists())
        if not any(x['x23_limits'] and x['type'] in ('integrated_gpu','discrete_gpu') for x in self.devices):
            q=proc(self.exe,src,out,1,0);self.assertEqual(q.returncode,2);self.assertIn('no eligible hardware-class',q.stderr);self.assertFalse(out.exists())
        self.assertEqual(src.read_bytes(),b'abcdefgh');self.assertEqual(init.read_bytes(),b'xyz')
    def test_multi_dispatch_base_and_partial_group_cross_the_portable_limit(self):
        # >65535 groups tests splitting, not just multiple workgroups. For
        # zero input/seed this kernel is periodic in i modulo lcm(2,7).
        n=65535*64+3;src=self.d/'large';out=self.d/'full';src.write_bytes(b'\x00'*(n*4))
        q=proc(self.exe,'--allow-software',src,out,n,0,check=True);rec=json.loads(q.stdout);self.assertGreaterEqual(rec['vk_dispatch_commands'],2)
        pattern=struct.pack('<14I',*(expected(i,0,0) for i in range(14)))
        self.assertEqual(out.read_bytes(),(pattern*((n+13)//14))[:n*4])
    @unittest.skipUnless(os.environ.get('NIRAL_TEST_VULKAN_VALIDATION')=='1','set NIRAL_TEST_VULKAN_VALIDATION=1 with Khronos validation layer installed')
    def test_native_host_destroys_objects_before_layer_exit_handlers(self):
        src=self.d/'in';src.write_bytes(struct.pack('<I',33))
        env={**os.environ,'VK_INSTANCE_LAYERS':'VK_LAYER_KHRONOS_validation','VK_LOADER_DEBUG':'layer'}
        for i in range(2):
            out=self.d/f'result{i}';q=proc(self.exe,'--allow-software',src,out,1,1,-1,env=env)
            self.assertEqual(q.returncode,0,q.stderr);self.assertEqual(out.read_bytes(),struct.pack('<I',expected(0,33,-1)))
            self.assertIn('Insert instance layer "VK_LAYER_KHRONOS_validation"',q.stderr)
            self.assertFalse(any(x in q.stdout+q.stderr for x in ('VUID-','Validation Error','Validation Warning')))
