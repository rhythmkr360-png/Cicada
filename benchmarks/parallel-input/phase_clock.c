// Seven explicit markers inside each process. Benchmark only, no language timing ABI.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <time.h>
#include <stdint.h>
static uint64_t ts[7];static unsigned n;
int fflush(FILE*s){static int(*real)(FILE*);if(!real)real=dlsym(RTLD_NEXT,"fflush");
 if(!s){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);if(n<7)ts[n]=(uint64_t)t.tv_sec*1000000000+(uint64_t)t.tv_nsec;n++;}return real(s);}
__attribute__((destructor))static void record(void){fprintf(stderr,"NIRAL-INPUT %u",n);for(int i=0;i<7;i++)fprintf(stderr," %llu",(unsigned long long)ts[i]);fputc('\n',stderr);}
