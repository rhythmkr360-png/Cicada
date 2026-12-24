"""Native scoped parallel map: worker safety, real threads, ordered checks and scalar oracles."""
import json, os, platform, shutil, struct, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'niral.py'
MASK=(1<<64)-1
BASE='''@8(ii)i=$0*31+$1
@7(ii)i{$2:=@8($0,$1);?$0%3==0{^-$2;}^$2;}
@0()i{$0:=x5(x11(1));$1:=x0(x7($0,24));?$0<0{^2;}?$0>0&&x7($0,32)!=0{x4($1);}
 !x21(7,$1,x7($0,0),x7($0,8),x7($0,16));
 ?x10()==3{x6(x11(2),$1);}^0;}'''

AUDIT=r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <unistd.h>
static int attempts,created,joins,mode;
static long main_id;
static _Atomic int other_tid;
struct task {void *(*entry)(void*);void *arg;};
__attribute__((constructor))static void init(void){main_id=syscall(SYS_gettid);const char *s=getenv("JOB_SHIM_MODE");mode=s?atoi(s):0;}
static void *run(void*p){struct task x=*(struct task*)p;free(p);if(syscall(SYS_gettid)!=main_id)atomic_fetch_add(&other_tid,1);return x.entry(x.arg);}
int pthread_create(pthread_t*t,const pthread_attr_t*a,void*(*f)(void*),void*p){
    ++attempts;if(mode==1||(mode==2&&attempts%2==0))return EAGAIN;
    struct task*x=malloc(sizeof *x);if(!x)return EAGAIN;x->entry=f;x->arg=p;
    int(*real)(pthread_t*,const pthread_attr_t*,void*(*)(void*),void*)=dlsym(RTLD_NEXT,"pthread_create");
    int e=real(t,a,run,x);if(e)free(x);else ++created;return e;
}
int pthread_join(pthread_t t,void**v){
    int(*real)(pthread_t,void**)=dlsym(RTLD_NEXT,"pthread_join");int e=real(t,v);if(!e)++joins;
    return (!e&&mode==3)?EINVAL:e;
}
__attribute__((destructor))static void dump(void){fprintf(stderr,"threads %d %d %d %d\n",attempts,created,joins,atomic_load(&other_tid));}
'''
@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64'),'Linux x86-64 required')
class NativeParallel(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        self.s=self.d/'main.nr';self.exe=self.d/'app';self.ctrl=self.d/'inputs';self.frame=self.d/'out'
    def cli(self,*opts,ok=True):
        p=subprocess.run([sys.executable,CLI,*opts],capture_output=True,text=True,timeout=20)
        self.assertEqual(p.returncode==0,ok,p.stderr);return p
    def build(self,src=BASE,*flags):
        self.s.write_text(src);self.cli('build',self.s,'-o',self.exe,*flags)
    def invoke(self,n,seed,w,sz,freed=0,env=None):
        self.ctrl.write_bytes(struct.pack('<5q',n,seed,w,sz,freed))
        self.frame.unlink(missing_ok=True)
        p=subprocess.run([self.exe,self.ctrl,self.frame],capture_output=True,text=True,timeout=10,env=env)
        return p.returncode,p.stdout,p.stderr,self.frame.read_bytes() if self.frame.exists() else None
    def wanted(self,n,seed,sz):
        b=bytearray(sz)
        for i in range(n):
            val=(i*31+seed)&MASK
            struct.pack_into('<Q',b,i*8,(-val if i%3==0 else val)&MASK)
        return (0,f'{n}\n','',bytes(b))
    def test_splits_signed_wrap_tail_packed_and_private_abi(self):
        for opt in ('0','s','1','2','3'):
            self.build(BASE,'-O',opt)
            for n,w,seed in [(0,8,-17),(1,64,-3),(2,64,19),(67,8,(1<<63)-8),(129,4,-(1<<63)),(4,1,73),(131,64,33)]:
                sz=n*8+5
                with self.subTest(opt=opt,n=n,w=w):self.assertEqual(self.invoke(n,seed,w,sz),self.wanted(n,seed,sz))
        packed=self.d/'k.nb';self.cli('pack',self.s,'-o',packed);self.cli('build',packed,'-o',self.exe)
        self.assertEqual(self.invoke(61,-34,4,489),self.wanted(61,-34,489))
        p=self.cli('index',packed);rows={f['id']:f for f in json.loads(p.stdout)['symbols']}
        self.assertIn(7,rows[0]['calls']);self.assertIn(0,rows[7]['called_by']);self.assertIn(8,rows[7]['calls'])
        p=self.cli('edit-context',packed,'7');self.assertIn('x21(7',p.stdout)
        # At runtime only native code + glibc are available.
        env={**os.environ,'PATH':'','PYTHONHOME':'/does/not/exist'}
        self.assertEqual(self.invoke(17,123,3,136,env=env),self.wanted(17,123,136))
    def test_runtime_validation_including_empty_buffers(self):
        self.build()
        for args,why in [((-1,0,1,0,0),'parallel count out of range'),((8388609,0,1,0,0),'parallel count out of range'),
                         ((4,0,0,0,1),'parallel workers out of range'),((0,0,65,0,0),'parallel workers out of range'),
                         ((0,0,1,0,1),'invalid buffer handle'),((3,0,2,23,0),'buffer access out of bounds'),
                         ((4,0,2,0,1),'invalid buffer handle')]:
            self.assertEqual(self.invoke(*args),(70,'','Niral trap: '+why+'\n',None))
        self.assertEqual(self.invoke(0,0,64,0),self.wanted(0,0,0))
    def test_left_to_right_argument_evaluation(self):
        src='@7(ii)i=$0+$1\n@8(i)i{!$0;^$0;}\n@0()i{$0:=x0(16);!x21(7,@8($0),@8(2),@8(5),@8(1));^0;}'
        self.build(src);p=subprocess.run([self.exe],capture_output=True,text=True)
        self.assertEqual((p.returncode,p.stdout,p.stderr),(0,'1\n2\n5\n1\n2\n',''))
    def test_invalid_kernels_or_transitive_effects_rejected_before_optimization(self):
        main='\n@0()i{$0:=x0(8);x21(7,$0,1,9,2);^0;}'
        bad=[('@7(ii)i{!$0;^0;}','effect'),('@7(ii)i=x7($1,0)','effect'),('@7(ii)i=x8($1,0,3)','effect'),
             ('@7(ii)i=x4($1)','effect'),('@7(ii)i=x13($1,8)','effect'),('@7(ii)i="X"','effect'),
             ('@7(ii)i{@8($1);^$0;} @8(i)i{x15($0);^0;}','effect'),('@7(ii)i=x21(7,$1,1,0,1)','effect'),
             ('@7(ii)i=@8($0) @8(i)i=@7($0,0)','recursive'),('@7(ii)i=$0/$1','positive literal'),
             ('@7(ii)i=$0%0','positive literal'),('@7(ii)i=i(d($0))','floating'),('@7(i)i=$0','(ii)i'),
             ('@7(ii)d=d($0)','(ii)i'),('@7(ii)i{?F{x4($1);}^0;}','effect')]
        for prefix,msg in bad:
            with self.subTest(prefix=prefix):
                self.s.write_text(prefix+main);p=self.cli('check',self.s,ok=False);self.assertIn(msg,p.stderr)
        for key in ('$0','8','0','7+0'):
            self.s.write_text('@7(ii)i=$0+$1'+main.replace('x21(7,','x21('+key+','))
            self.assertIn('x21',self.cli('check',self.s,ok=False).stderr)
    def test_targets_refuse_without_silent_serial_fallback(self):
        self.s.write_text(BASE)
        for opts in [('--backend','c'),('--target','windows-x64'),('--freestanding',)]:
            self.assertIn('x21 parallel map requires',self.cli('build',self.s,'-o',self.exe,*opts,ok=False).stderr)
        self.assertIn('x21 parallel map requires',self.cli('emit-c',self.s,'-o',self.d/'app.c',ok=False).stderr)
    def test_kernel_argument_equal_to_output_handle_is_just_a_number(self):
        src='@7(ii)i=$1+$0\n@0()i{$0:=x0(32);x21(7,$0,4,$0,4);!x7($0,0);!x7($0,24);^0;}'
        self.build(src);p=subprocess.run([self.exe],capture_output=True,text=True)
        self.assertEqual((p.returncode,p.stdout,p.stderr),(0,'1\n4\n',''))
    @unittest.skipUnless(shutil.which('cc'),'C compiler required only for pthread observation/fault injection')
    def test_real_os_threads_creation_failure_repair_and_join(self):
        shim=self.d/'audit.c';shim.write_text(AUDIT);lib=self.d/'audit.so'
        subprocess.run(['cc','-O2','-std=c11','-fPIC','-shared',shim,'-o',lib,'-ldl','-pthread'],check=True)
        self.build();expected=self.wanted(37,12,299)
        for mode,w,counts in [(0,1,'0 0 0 0'),(0,8,'7 7 7 7'),(1,8,'7 0 0 0'),(2,8,'7 4 4 4')]:
            env={**os.environ,'LD_PRELOAD':str(lib),'JOB_SHIM_MODE':str(mode)}
            status,out,err,b=self.invoke(37,12,w,299,env=env)
            self.assertEqual((status,out,b),(expected[0],expected[1],expected[3]))
            self.assertEqual(err,'threads '+counts+'\n')
        status,out,err,b=self.invoke(37,12,2,299,env={**os.environ,'LD_PRELOAD':str(lib),'JOB_SHIM_MODE':'3'})
        self.assertEqual(status,70);self.assertIn('Niral trap: parallel worker join failed',err);self.assertIsNone(b)

