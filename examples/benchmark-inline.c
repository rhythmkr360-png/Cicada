#include <stdio.h>
#include <stdint.h>
#include <inttypes.h>
#include <string.h>
static uint64_t step(uint64_t x) { return x*1664525+1013904223; }
static uint64_t compute(int64_t n) {
    uint64_t x=1;
    while(n>0) { x=step(x); n--; }
    return x;
}
int main(void) { uint64_t u=compute(40000000); int64_t s; memcpy(&s,&u,sizeof(s)); printf("%" PRId64 "\n",s);return 0; }
