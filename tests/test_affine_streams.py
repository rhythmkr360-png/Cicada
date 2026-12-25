"""Guarded affine binary64 streams: exact state, failure order and isolation."""
import json,os,platform,runpy,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral
from native_x64 import generate
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
OFF='--no-affine-streams'
I64_MAX=(1<<63)-1
I64_MIN=-(1<<63)
WORDS=(0,1<<63,1,(1<<63)|1,0x7ff0000000000049,0xfff8000000000092,0x3ff0000000000000,0x7fefffffffffffff)

# The load after an intervening store is intentionally alias-sensitive.
# 'start' can be negative; offsets use real i64 wrapping arithmetic.
ALIAS=""":names
@0()i{
 cfg:=x5(x11(1));j:=x7(cfg,0);end:=x7(cfg,8);bias:=x7(cfg,16);mode:=x7(cfg,24);
 data:=x5(x11(2));dest:=x0(x1(data));?mode==1{dest=data;}?mode==2{x4(data);}
 ~j<end{
   q:=bias+j*16;
   a:=x16(data,q);
   x17(dest,q+8,a);
   b:=x16(data,q+8);
   x17(dest,q,b);
   j+=1;
 }
 !j;x6(x11(3),dest);^0;
}
"""
ARITH=ALIAS.replace('x17(dest,q+8,a);','x17(dest,q+8,a/3.0);').replace('x17(dest,q,b);','x17(dest,q,b*1.5);')
FAULT=""":names
@0()i{
 cfg:=x5(x11(1));mode:=x7(cfg,0);n:=x7(cfg,8);
 h:=x5(x11(2));out:=x0(16);?mode==1{x4(out);}
 for j in n{
   a:=x16(h,j*16);b:=x16(h,j*16+8);
   x17(out,j*16,a/b);x17(out,j*16+8,b);
 }
 !n;^0;
}
"""
# Original language for-loops materialize a copy of the old induction
# before incrementing. Here both pre- and post-increment use the same slot.
MID=""":names
@0()i{
 cfg:=x5(x11(1));j:=x7(cfg,0);n:=x7(cfg,8);h:=x5(x11(2));out:=x0(x1(h));last:=333;
 ~j<n{
    a:=x16(h,j*8);
    last=j;j+=1;
    b:=x16(h,j*8);
    x17(out,last*8,b);x17(out,j*8,a);
 }
 !j,last;x6(x11(3),out);^0;
}
"""
def parsed(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs
def run(args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,env=env,timeout=20)
def pack(vals):return struct.pack('<%dQ'%len(vals),*vals)

@unittest.skipUnless(HOST,'Linux x64 direct backend')
class AffineStreams(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        self.s=self.d/'sample.cicada';self.cfg=self.d/'cfg';self.inp=self.d/'input';self.out=self.d/'out'
    def cli(self,*args):
        p=run([sys.executable,ROOT/'cicada.py',*args]);self.assertEqual(p.returncode,0,p.stderr);return p.stdout
    def build(self,src,rc=1):
        self.s.write_text(src);self.exes=[self.d/k for k in ('on','off','o0')]
        r=json.loads(self.cli('opt-report',self.s,'-O3'))['counts'];self.assertEqual(r.get('affine_stream_loops',0),rc,r)
        for exe,fl in zip(self.exes,(('-O3',),('-O3',OFF),('-O0',))):
            self.cli('build',self.s,*fl,'-o',exe)
        return r
    def go(self,cfg,raw,env=None,include_o0=True):
        self.cfg.write_bytes(struct.pack('<%dq'%len(cfg),*cfg));self.inp.write_bytes(raw)
        results=[]
        for exe in self.exes if include_o0 else self.exes[:2]:
            self.out.unlink(missing_ok=True)
            p=run([exe,self.cfg,self.inp,self.out],env)
            results.append((p.returncode,p.stdout,p.stderr,self.out.read_bytes() if self.out.exists() else None))
        for row in results[1:]:self.assertEqual(row,results[0])
        return results[0]
    def test_raw_payloads_unaligned_alias_distinct_and_packed(self):
        self.build(ALIAS)
        packed=self.d/'packed.nb';exe=self.d/'packed'
        self.cli('pack',self.s,'-o',packed);self.cli('build',packed,'-O3','-o',exe)
        self.assertEqual(exe.read_bytes(),self.exes[0].read_bytes())
        for prefix in (0,1,7,8):
            raw=bytes(range(prefix))+pack(WORDS*3)+bytes([0xaa,0x55])
            for aliased in (0,1):
                out=bytearray(raw if aliased else bytes(len(raw)))
                for k in range(prefix,prefix+len(WORDS)*24,16):
                    a,b=raw[k:k+8],raw[k+8:k+16]
                    out[k+8:k+16]=a;out[k:k+8]=a if aliased else b
                got=self.go((0,12,prefix,aliased),raw)
                self.assertEqual(got,(0,b'12\n',b'',bytes(out)))
    def test_wrapped_start_and_partial_words_zero_trip_invalid(self):
        self.build(ALIAS);raw=pack(WORDS)
        for start,bias in ((-3,48),(1<<62,0),(I64_MAX-2,48)):
            q=self.go((start,start+2,bias,0),raw)
            self.assertEqual(q,(0,f'{start+2}\n'.encode(),b'',pack((WORDS[1],WORDS[0],WORDS[3],WORDS[2],0,0,0,0))))
        for cfg,tag in [((0,2,-1,0),'buffer access out of bounds'),
                        ((0,5,0,0),'buffer access out of bounds'),
                        ((0,4,1,0),'buffer access out of bounds'),
                        ((0,1,0,2),'invalid buffer handle'),
                        ((I64_MIN,I64_MAX,0,2),'invalid buffer handle')]:
            self.assertEqual(self.go(cfg,raw),(70,b'',f'Niral trap: {tag}\n'.encode(),None))
        self.assertEqual(self.go((5,3,-1,2),raw),(0,b'5\n',b'',bytes(64)))
    def test_counter_alias_after_increment_and_exit_state(self):
        self.build(MID);raw=pack(WORDS)
        for start,end in ((0,5),(3,6),(6,6)):
            a=bytearray(len(raw))
            for j in range(start,end):
                a[j*8:j*8+8]=raw[(j+1)*8:(j+2)*8]
                a[(j+1)*8:(j+2)*8]=raw[j*8:j*8+8]
            self.assertEqual(self.go((start,end),raw),(0,f'{end}\n{end-1 if end>start else 333}\n'.encode(),b'',bytes(a)))
    @unittest.skipUnless(shutil.which('cc'),'MXCSR native fixture')
    def test_rounding_flags_and_unmasked_exception_before_failed_guard(self):
        c=self.d/'csr.c';so=self.d/'csr.so'
        c.write_text(r"""
#define _GNU_SOURCE
#include <xmmintrin.h>
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>
static void trap(int n,siginfo_t *i,void *ctx){
 (void)n;(void)ctx;
 if(i->si_code==FPE_FLTDIV)write(2,"divide\n",7);else write(2,"other\n",6);
 _exit(83);
}
__attribute__((constructor))static void init(void){
 struct sigaction sa={0};sa.sa_sigaction=trap;sa.sa_flags=SA_SIGINFO;sigaction(SIGFPE,&sa,0);
 _mm_setcsr(strtoul(getenv("CSR"),0,0));
}
__attribute__((destructor))static void report(void){
 const char *d="0123456789abcdef";unsigned x=_mm_getcsr()&63;
 char s[]="flags=00\n";s[6]=d[x>>4];s[7]=d[x&15];write(2,s,9);
}
""")
        self.assertEqual(run(['cc','-O2','-fPIC','-shared',c,'-o',so]).returncode,0)
        env=lambda x:{**os.environ,'LD_PRELOAD':str(so),'CSR':str(x)}
        self.build(ARITH)
        for mode in (0,0x2000,0x4000,0x6000):
            for denorm in (0,0x8040):
                r=self.go((0,4,0,0),pack(WORDS),env(0x1f80|mode|denorm|4),False)
                self.assertEqual(r[0],0);self.assertIn(b'flags=',r[2])
        self.build(FAULT)
        # Once on the fast path, once with an invalid output handle, and
        # once with invalid output range on iteration 2. The divide in
        # the store value precedes the handle/bounds trap in all cases.
        for mode,n,values in ((0,1,(1.,0.)),(1,1,(1.,0.)),(0,2,(1.,1.,1.,0.))):
            raw=struct.pack('<%dd'%len(values),*values)
            self.assertEqual(self.go((mode,n),raw,env(0x1d80),False),(83,b'',b'divide\n',None))
        # An invalid input on iteration 2 must win over the output fault.
        self.assertEqual(self.go((0,2),struct.pack('<2d',1.,1.))[:3],
                         (70,b'',b'Niral trap: buffer access out of bounds\n'))
    def test_compile_gates_and_unmodified_unsafe_loops(self):
        for kw in (dict(opt='0'),dict(opt='1'),dict(opt='2'),dict(opt='s'),
                   dict(inline_buffers=False),dict(hoist_buffer_ranges=False),
                   dict(register_arithmetic=False),dict(direct_fp_memory=False)):
            r={};a=generate(parsed(ALIAS),report=r,**kw);b=generate(parsed(ALIAS),affine_streams=False,**kw)
            self.assertEqual(a,b);self.assertNotIn('affine_stream_loops',r)
        for src in (ALIAS.replace('q:=bias+j*16','q:=bias+j*j'),
                    ALIAS.replace('j+=1;','j+=2;'),
                    ALIAS.replace('j+=1;','end+=1;j+=1;'),
                    ALIAS.replace('j+=1;','x13(data,64);j+=1;'),
                    ALIAS.replace('q:=bias+j*16;','!j;q:=bias+j*16;'),
                    ALIAS.replace('q:=bias+j*16;','q:=bias+j*16;?j==1{x4(data);}')):
            r={};a=generate(parsed(src),report=r)
            self.assertNotIn('affine_stream_loops',r);self.assertEqual(a,generate(parsed(src),affine_streams=False))
        r={};a=generate(parsed(ALIAS),report=r,batch_workers=4)
        self.assertEqual(a,generate(parsed(ALIAS)));self.assertEqual(r['affine_stream_loops'],1)
        driver=runpy.run_path(str(ROOT/'tests/test_parallel_records.py'))['sample']()
        r={};a=generate(parsed(driver),report=r,batch_workers=4)
        self.assertGreater(r['parallel_record_functions'],0);self.assertNotIn('affine_stream_loops',r)
        self.assertEqual(a,generate(parsed(driver),affine_streams=False,batch_workers=4))
        self.s.write_text(ALIAS);q=run([sys.executable,ROOT/'cicada.py','build',self.s,'--backend','c',OFF,'-o',self.d/'c'])
        self.assertNotEqual(q.returncode,0);self.assertIn(b'direct native backend only',q.stderr)

if __name__=='__main__':unittest.main()
