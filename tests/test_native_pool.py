"""Reusable native workers: barrier, resize/free, parking, failure and cleanup."""
import os, platform, random, shutil, struct, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
MASK=(1<<64)-1
def signed(x):return ((x+(1<<63))&MASK)-(1<<63)
LINUX=sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64')

# This only interposes on jobs executed by the test's own binary. P=pool has
# registered its exit callback; C=all successful creates, J=successful joins.
# Observe sem_wait on passive threads and its interrupted-wait path; no spin.
HOOK=r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
static int mode,registered,regcalls,created,joined,attempt,pc,pi,pd,init_attempt,stops;
static _Atomic int waits,interrupted,idles;
static pthread_t created_tid[128];static int nthreads;
static long parkcpu=-1;static int snap_count;
__attribute__((constructor))static void begin(void){char*s=getenv("POOL_HOOK");mode=s?atoi(s):0;}
int on_exit(void(*cb)(int,void*),void*data){
    int(*real)(void(*)(int,void*),void*)=dlsym(RTLD_NEXT,"on_exit");
    regcalls++;if(mode==1)return -1;
    int e=real(cb,data);if(!e)registered=1;return e;
}
int pthread_create(pthread_t*t,const pthread_attr_t*a,void*(*f)(void*),void*p){
    int(*real)(pthread_t*,const pthread_attr_t*,void*(*)(void*),void*)=dlsym(RTLD_NEXT,"pthread_create");
    attempt++;if(registered&&((mode==2)||(mode==3&&pc>=2)))return EAGAIN;
    int e=real(t,a,f,p);if(!e){created++;if(registered){pc++;created_tid[nthreads++]=*t;}}return e;
}
int pthread_join(pthread_t t,void**v){
    int(*real)(pthread_t,void**)=dlsym(RTLD_NEXT,"pthread_join");int e=real(t,v);
    if(!e){joined++;if(registered){stops++;if(mode==8)return EINVAL;}}return e;
}
int sem_init(sem_t*s,int shared,unsigned n){
    int(*real)(sem_t*,int,unsigned)=dlsym(RTLD_NEXT,"sem_init");init_attempt++;
    if(mode==4||(mode==5&&init_attempt%2==0)){errno=ENOMEM;return -1;}
    int e=real(s,shared,n);if(!e)pi++;return e;
}
int sem_destroy(sem_t*s){
    int(*real)(sem_t*)=dlsym(RTLD_NEXT,"sem_destroy");int e=real(s);if(!e)pd++;return e;
}
int sem_wait(sem_t*s){
    int(*real)(sem_t*)=dlsym(RTLD_NEXT,"sem_wait");atomic_fetch_add(&waits,1);
    if(mode==6&&!atomic_exchange(&interrupted,1)){errno=EINTR;return -1;}
    if(mode==7){errno=EINVAL;return -1;}
    int v=0;sem_getvalue(s,&v);if(!v)atomic_fetch_add(&idles,1);return real(s);
}
static long worker_ns(void){
    long sum=0;for(int i=0;i<nthreads;i++){clockid_t id;struct timespec ts;if(!pthread_getcpuclockid(created_tid[i],&id)&&!clock_gettime(id,&ts))sum+=ts.tv_sec*1000000000L+ts.tv_nsec;}return sum;
}
int fflush(FILE*s){
    int(*real)(FILE*)=dlsym(RTLD_NEXT,"fflush");
    if(!s&&mode==9&&registered&&nthreads&&snap_count++==0){
        struct timespec delay={0,100000000};long ns=worker_ns();nanosleep(&delay,0);parkcpu=worker_ns()-ns;
    }return real(s);
}
__attribute__((destructor))static void finish(void){
    fprintf(stderr,"POOL %d %d %d %d %d %d %d %d %d %d %d %d %ld\n",regcalls,attempt,created,joined,pc,pi,pd,stops,atomic_load(&waits),atomic_load(&interrupted),atomic_load(&idles),snap_count,parkcpu);
}
'''
@unittest.skipUnless(LINUX,'Linux x86-64 required')
class NativePool(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.d=Path(td.name)
        self.src=self.d/'job.nr';self.app=self.d/'job';self.bin=self.d/'cfg';self.dst=self.d/'result'
    def build(self,body,opt='3'):
        self.src.write_text(body)
        subprocess.run([sys.executable,ROOT/'niral.py','build',self.src,'-O',opt,'-o',self.app],capture_output=True,check=True,timeout=20)
    def runjob(self,env=None):
        self.dst.unlink(missing_ok=True)
        return subprocess.run([self.app,self.bin,self.dst],env=env,capture_output=True,text=True,timeout=15)
    def shim(self):
        path=self.d/'observe.c';path.write_text(HOOK);so=self.d/'observe.so'
        subprocess.run(['cc','-O2','-std=c11','-fPIC','-shared',path,'-ldl','-pthread','-o',so],check=True,capture_output=True);return so
    def report(self,p):
        lines=p.stderr.splitlines();self.assertTrue(lines and lines[-1].startswith('POOL '),p.stderr)
        keys='reg attempts created joined poolcreated inits destroys stopped waits intr idle snapshots cpu_ns'.split()
        return dict(zip(keys,map(int,lines[-1].split()[1:])))
    controls='''@1(ii)i=$0*31+$1
@2(ii)i=-($0+$1*7)
@0()i{
 $0:=x5(x11(1));$1:=x1($0)/32;$2:=x0(0);$3:=0;
 ~$3<$1{
  $4:=x7($0,$3*32);$5:=x7($0,$3*32+8);$6:=x7($0,$3*32+16);$7:=x7($0,$3*32+24);
  ?$3%3==0{x4($2);$2=x0($4*8+3);}:{x13($2,$4*8+3);}
  ?$7==0{x21(1,$2,$4,$6,$5);}:{x21(2,$2,$4,$6,$5);}
  $8:=0;$9:=0;~$8<$4{$9=$9*37+x7($2,$8*8);$8=$8+1;} !$9;
  $3=$3+1;
 }
 x6(x11(2),$2); END ^0;
}'''
    def cfg(self,rows):
        self.bin.write_bytes(b''.join(struct.pack('<4q',*q) for q in rows))
        hashes=[];out=b''
        for n,w,seed,k in rows:
            vals=[signed(i*31+seed if not k else -(i+seed*7)) for i in range(n)]
            h=0
            for v in vals:h=signed(h*37+v)
            hashes.append(h)
            out=b''.join(struct.pack('<q',v) for v in vals)
        return ''.join(f'{v}\n' for v in hashes),out
    def test_barrier_under_changing_size_seed_kernel_handle_and_abi(self):
        rnd=random.Random(20261222)
        rows=[(513,8,3,0),(147,8,4,1),(3,64,-13,0),(0,1,9,0),(1024,2,171,0)]
        rows += [(rnd.randrange(0,700),rnd.choice([1,2,3,4,8,16,64]),rnd.randint(-(1<<63),(1<<63)-1),rnd.randrange(2)) for _ in range(28)]
        rows += [(8191,8,15,0),(8192,8,19,1),(8193,8,-99,0),(32777,4,109,1),(4095,4,8,0),(5,2,10,1),(734,9,-3,1)]
        expected,frame=self.cfg(rows)
        for opt in ('0','1','2','3','s'):
            self.build(self.controls.replace('END',''),opt)
            p=self.runjob();self.assertEqual((p.returncode,p.stdout,p.stderr),(0,expected,''),p.stderr)
            actual=self.dst.read_bytes()
            self.assertEqual(actual[:-3],frame);self.assertEqual(len(actual),len(frame)+3)
    @unittest.skipUnless(shutil.which('cc'),'pthread audit needs cc')
    def test_pool_growth_failure_recovery_and_cleanup(self):
        so=self.shim();rows=[(401,8,4,0),(187,2,8,1),(251,8,10,0),(99,3,4,1),(713,8,33,0),(51,1,8,1)]*2
        expected,frame=self.cfg(rows)
        self.build(self.controls.replace('END','x12("");'))
        for mode in range(7):
            with self.subTest(mode=mode):
                p=self.runjob({**os.environ,'LD_PRELOAD':str(so),'POOL_HOOK':str(mode)})
                self.assertEqual((p.returncode,p.stdout),(0,expected),p.stderr)
                self.assertEqual(self.dst.read_bytes()[:-3],frame);s=self.report(p)
                self.assertEqual(s['reg'],1,s)
                self.assertEqual(s['created'],s['joined'],s);self.assertEqual(s['poolcreated'],s['stopped'],s);self.assertEqual(s['inits'],s['destroys'],s)
                self.assertEqual(s['poolcreated'],{0:7,1:0,2:0,3:2,4:0,5:0,6:7}[mode],s)
                if mode in (0,6):
                    self.assertEqual(s['attempts'],14,s);self.assertGreater(s['waits'],20,s)
                if mode==1:self.assertEqual((s['attempts'],s['inits']),(7,0),s)
                if mode==2:self.assertGreater(s['destroys'],0,s)
                if mode==4:self.assertEqual(s['inits'],0,s)
                if mode==5:self.assertGreater(s['inits'],0,s)
                if mode==6:self.assertEqual(s['intr'],1,s)
    @unittest.skipUnless(shutil.which('cc'),'pthread audit needs cc')
    def test_shutdown_on_explicit_exit_and_checked_validation_trap(self):
        so=self.shim();expected,frame=self.cfg([(257,4,3,0)]*3)
        for ending,code,msg in [('x14(19);',19,''),('x21(1,$2,0,0,0);',70,'parallel workers out of range')]:
            self.build(self.controls.replace('END',ending));p=self.runjob({**os.environ,'LD_PRELOAD':str(so)})
            self.assertEqual((p.returncode,p.stdout),(code,expected),p.stderr)
            self.assertIn(msg,p.stderr);s=self.report(p);self.assertEqual((s['poolcreated'],s['created'],s['joined'],s['inits'],s['destroys']),(3,6,6,6,6))
    @unittest.skipUnless(shutil.which('cc'),'pthread audit needs cc')
    def test_unrecoverable_sync_failures_exit_without_deadlock(self):
        so=self.shim();self.cfg([(257,4,3,0)]*4);self.build(self.controls.replace('END',''))
        for mode in (7,8):
            p=self.runjob({**os.environ,'LD_PRELOAD':str(so),'POOL_HOOK':str(mode)})
            self.assertEqual(p.returncode,70,p.stderr);self.assertIn('Niral trap: parallel pool synchronization failed',p.stderr)
    @unittest.skipUnless(shutil.which('cc'),'pthread audit needs cc')
    def test_idle_workers_sleep_and_singular_maps_do_not_create_pool(self):
        so=self.shim();self.build(self.controls.replace('END','x12("");'))
        self.cfg([(257,8,3,0)]*5)
        p=self.runjob({**os.environ,'LD_PRELOAD':str(so),'POOL_HOOK':'9'});s=self.report(p)
        self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(s['poolcreated'],7,s)
        self.assertGreater(s['idle'],0,s);self.assertGreaterEqual(s['cpu_ns'],0,s)
        # 100 ms idle window, aggregate seven worker CPU clocks, generous bound.
        self.assertLess(s['cpu_ns'],60_000_000,s)
        self.cfg([(0,64,3,0),(64,1,3,0),(1,64,3,0)]*5)
        p=self.runjob({**os.environ,'LD_PRELOAD':str(so),'POOL_HOOK':'9'});s=self.report(p)
        self.assertEqual((s['reg'],s['attempts'],s['waits'],s['inits']),(0,0,0,0),s)
