"""Stable runtime operation IDs shared by parser, checker and backends.

Arguments and results are i64 unless the operation declares a double. Buffer handles are checked runtime IDs,
not pointers. UTF-8 literals create mutable, explicitly owned byte buffers.
"""
BUILTINS={
    0:('alloc',1),1:('length',1),2:('get8',2),3:('set8',3),
    4:('free',1),5:('read_file',1),6:('write_file',2),
    7:('get64',2),8:('set64',3),9:('copy',5),
    10:('argc',0),11:('argv',1),12:('write_stdout',1),13:('resize',2),14:('exit',1),15:('write_stderr',1),16:('get_f64',2),17:('set_f64',3),18:('create_executable',2),19:('create_file',2),20:('parse_f64_bits',1),21:('parallel_map_i64',5),22:('parallel_input_i64',6),23:('parallel_input_u32_wrapping',6)
}
SIGNATURES={k:('i'*n,'i') for k,(_,n) in BUILTINS.items()}
SIGNATURES.update({16:('ii','d'),17:('iid','i')})
MAX_HANDLES=65536
MAX_BUFFER=64*1024*1024
C_RUNTIME=r'''
#ifndef _WIN32
#include <sys/types.h>
#include <sys/stat.h>
#include <unistd.h>
#endif
#define NR_MAX_HANDLES 65536
#define NR_MAX_BUFFER (64*1024*1024)
typedef struct { unsigned char *p; int64_t n; } nr_buf;
static nr_buf nr_buffers[NR_MAX_HANDLES];
static int64_t nr_next=0, nr_argc=0;
static char **nr_argv;
static nr_buf *nr_check(int64_t h) {
  if(h<1||h>nr_next||!nr_buffers[h-1].p)nr_trap("invalid buffer handle");
  return &nr_buffers[h-1];
}
static void nr_lencheck(int64_t n) {
  if(n<0||n>NR_MAX_BUFFER)nr_trap("buffer size out of range");
}
static void nr_bounds(nr_buf *b,int64_t at,int64_t n) {
  if(at<0||n<0||at>b->n||n>b->n-at)nr_trap("buffer access out of bounds");
}
static int64_t nr_x0(int64_t n) {
  nr_lencheck(n);
  if(nr_next>=NR_MAX_HANDLES)nr_trap("buffer handle limit");
  unsigned char *p=calloc(1,(size_t)n+1);
  if(!p)nr_trap("allocation failed");
  nr_buffers[nr_next]=(nr_buf){p,n};return ++nr_next;
}
static int64_t nr_x1(int64_t h){return nr_check(h)->n;}
static int64_t nr_x2(int64_t h,int64_t i){nr_buf *b=nr_check(h);nr_bounds(b,i,1);return b->p[i];}
static int64_t nr_x3(int64_t h,int64_t i,int64_t v){
  nr_buf *b=nr_check(h);nr_bounds(b,i,1);
  if(v<0||v>255)nr_trap("byte out of range");b->p[i]=(unsigned char)v;return v;
}
static int64_t nr_x4(int64_t h){nr_buf *b=nr_check(h);free(b->p);b->p=NULL;b->n=0;return 0;}
static int64_t nr_x7(int64_t h,int64_t i){
  nr_buf *b=nr_check(h);nr_bounds(b,i,8);uint64_t v=0;
  for(unsigned k=0;k<8;k++)v|=(uint64_t)b->p[i+k]<<(k*8);return nr_signed(v);
}
static int64_t nr_x8(int64_t h,int64_t i,int64_t v){
  nr_buf *b=nr_check(h);nr_bounds(b,i,8);
  for(unsigned k=0;k<8;k++)b->p[i+k]=(unsigned char)((uint64_t)v>>(k*8));return v;
}
static double nr_x16(int64_t h,int64_t i){uint64_t bits=(uint64_t)nr_x7(h,i);double v;memcpy(&v,&bits,8);return v;}
static int64_t nr_x17(int64_t h,int64_t i,double v){uint64_t bits;memcpy(&bits,&v,8);nr_x8(h,i,nr_signed(bits));return 0;}
static int64_t nr_x9(int64_t dh,int64_t di,int64_t sh,int64_t si,int64_t n){
  nr_buf *d=nr_check(dh),*s=nr_check(sh);nr_bounds(d,di,n);nr_bounds(s,si,n);
  memmove(d->p+di,s->p+si,(size_t)n);return n;
}
static int64_t nr_literal(const unsigned char *p,int64_t n){
  int64_t h=nr_x0(n);memcpy(nr_check(h)->p,p,(size_t)n);return h;
}
static const char *nr_path(int64_t h){
  nr_buf *b=nr_check(h);
  if(memchr(b->p,0,(size_t)b->n))nr_trap("embedded NUL in path");
  return (const char *)b->p;
}
static int64_t nr_x5(int64_t path){
  FILE *f=fopen(nr_path(path),"rb");if(!f)nr_trap("file open failed");
  if(fseek(f,0,SEEK_END))nr_trap("file seek failed");
  long sz=ftell(f);if(sz<0)nr_trap("file seek failed");nr_lencheck(sz);
  if(fseek(f,0,SEEK_SET))nr_trap("file seek failed");
  int64_t h=nr_x0(sz);
  if(fread(nr_check(h)->p,1,(size_t)sz,f)!=(size_t)sz)nr_trap("file read failed");
  if(fclose(f))nr_trap("file close failed");return h;
}
static int64_t nr_x6(int64_t path,int64_t h){
  const char *name=nr_path(path);nr_buf *b=nr_check(h);
  FILE *f=fopen(name,"wb");if(!f)nr_trap("file open failed");
  if(fwrite(b->p,1,(size_t)b->n,f)!=(size_t)b->n)nr_trap("file write failed");
  if(fclose(f))nr_trap("file close failed");return b->n;
}
static int64_t nr_newfile(int64_t path,int64_t h,bool executable){
  const char *name=nr_path(path);nr_buf *b=nr_check(h);
#ifdef _WIN32
  if(executable)nr_trap("executable file output requires POSIX");
#endif
  FILE *f=fopen(name,"wbx");if(!f)nr_trap("file open failed");
  if(fwrite(b->p,1,(size_t)b->n,f)!=(size_t)b->n)nr_trap("file write failed");
  if(executable){
#ifndef _WIN32
    if(fflush(f)||fchmod(fileno(f),0700))nr_trap("file permission failed");
#endif
  }
  if(fclose(f))nr_trap("file close failed");return b->n;
}
static int64_t nr_x18(int64_t path,int64_t h){return nr_newfile(path,h,true);}
static int64_t nr_x19(int64_t path,int64_t h){return nr_newfile(path,h,false);}
static int64_t nr_x10(void){return nr_argc;}
static int64_t nr_x11(int64_t i){
  if(i<0||i>=nr_argc)nr_trap("argument index out of range");
  const char *p=nr_argv[i];size_t n=strlen(p);
  if(n>NR_MAX_BUFFER)nr_trap("buffer size out of range");
  return nr_literal((const unsigned char *)p,(int64_t)n);
}
static int64_t nr_x12(int64_t h){
  nr_buf *b=nr_check(h);
  if(fwrite(b->p,1,(size_t)b->n,stdout)!=(size_t)b->n||fflush(stdout))nr_trap("file write failed");
  return b->n;
}
static int64_t nr_x14(int64_t code){if(code<0||code>255)nr_trap("exit status out of range");exit((int)code);}
static int64_t nr_x15(int64_t h){
  nr_buf *b=nr_check(h);
  if(fflush(NULL)||fwrite(b->p,1,(size_t)b->n,stderr)!=(size_t)b->n||fflush(stderr))nr_trap("file write failed");
  return b->n;
}
/* C-locale finite binary64 parsing; return the exact bits as i64. */
static int64_t nr_x20(int64_t h){
  const char *p=nr_path(h);char *end;double v=strtod(p,&end);
  if(end==p||*end||!isfinite(v))nr_trap("invalid finite float");
  uint64_t bits;memcpy(&bits,&v,8);return nr_signed(bits);
}
static int64_t nr_x13(int64_t h,int64_t n){
  nr_lencheck(n);nr_buf *b=nr_check(h);unsigned char *p=calloc(1,(size_t)n+1);
  if(!p)nr_trap("allocation failed");memcpy(p,b->p,(size_t)(n<b->n?n:b->n));
  free(b->p);b->p=p;b->n=n;return h;
}
'''
