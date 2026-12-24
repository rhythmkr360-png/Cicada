/* Test-only: count/limit thread launches and vary the SUBMITTER's MXCSR between jobs. */
#define _GNU_SOURCE
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <dlfcn.h>
#include <stdlib.h>
#include <errno.h>
#include <xmmintrin.h>
#include <unistd.h>
static unsigned phase=0,attempted=0,launched=0,joined=0;
int pthread_create(pthread_t *t,const pthread_attr_t *a,void*(*fn)(void*),void*s){
 static int(*real)(pthread_t*,const pthread_attr_t*,void*(*)(void*),void*);
 if(!real)real=dlsym(RTLD_NEXT,"pthread_create");
 ++attempted;const char *v=getenv("NIRAL_TEST_MAX_HELPERS");
 if(v && launched>=(unsigned)atoi(v))return EAGAIN;
 int rc=real(t,a,fn,s);if(!rc)++launched;
 /* SysV has caller-saved vector registers. Deliberately exercise Niral's
    private callee-preserved convention on a genuine libc boundary. */
 if(getenv("NIRAL_TEST_CLOBBER_XMM"))__asm__ volatile("pxor %%xmm8,%%xmm8;pxor %%xmm9,%%xmm9;pxor %%xmm10,%%xmm10;pxor %%xmm11,%%xmm11;pxor %%xmm12,%%xmm12;pxor %%xmm13,%%xmm13;pxor %%xmm14,%%xmm14;pxor %%xmm15,%%xmm15":::"xmm8","xmm9","xmm10","xmm11","xmm12","xmm13","xmm14","xmm15");
 return rc;
}
int pthread_join(pthread_t t,void **v){
 static int(*real)(pthread_t,void**);if(!real)real=dlsym(RTLD_NEXT,"pthread_join");
 int rc=real(t,v);if(!rc)++joined;return rc;
}
static void sig(int n,siginfo_t *info,void*ignored){_exit(info->si_code==FPE_FLTOVF?87:88);}
__attribute__((constructor)) static void init(void){
 if(getenv("NIRAL_TEST_TRAP")){struct sigaction s={0};s.sa_flags=SA_SIGINFO;s.sa_sigaction=sig;sigaction(SIGFPE,&s,NULL);}
}
int fflush(FILE*s){
 static int(*real)(FILE*);if(!real)real=dlsym(RTLD_NEXT,"fflush");
 if(!s&&getenv("NIRAL_TEST_FENV")){
  if(!(phase&1)){
   unsigned j=phase/2,csr=0x1f80|((j%4)<<13)|((j&1)?0x8000:0)|((j&2)?0x40:0)|0x04;
   if(j==1&&getenv("NIRAL_TEST_TRAP"))csr &= ~(0x80u|0x400u); /* invalid + overflow */
   _mm_setcsr(csr);
  }else fprintf(stderr,"CSR %08x\n",_mm_getcsr());
  ++phase;
 }return real(s);
}
__attribute__((destructor))static void report(void){
 fprintf(stderr,"TEAM %u %u %u\n",attempted,launched,joined);
}
