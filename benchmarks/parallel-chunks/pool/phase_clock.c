// Benchmark only: timestamp four explicit fflush(NULL) markers in each executable.
// No timing ABI is added to Niral; the compiled application normally needs no shim.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <stdint.h>
static uint64_t stamps[4];static unsigned count;
int fflush(FILE *stream){
    static int(*real)(FILE*);if(!real)real=dlsym(RTLD_NEXT,"fflush");
    if(!stream){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);if(count<4)stamps[count]=(uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec;count++;}
    return real(stream);
}
__attribute__((destructor))static void finish(void){
    fprintf(stderr,"NIRAL-PHASE %u %llu %llu %llu %llu\n",count,(unsigned long long)stamps[0],(unsigned long long)stamps[1],(unsigned long long)stamps[2],(unsigned long long)stamps[3]);
}
