/* Export conservative adaptive visibility states for Cicada's checked runtime. */
#define main room_unused_main
#include "room.c"
#undef main
static bool u64(FILE *out,uint64_t n){
 unsigned char b[8];for(int i=0;i<8;++i)b[i]=(unsigned char)(n>>(8*i));
 return fwrite(b,1,8,out)==8;
}
int main(int argc,char **argv){
 if(argc<2||argc>3){fprintf(stderr,"usage: export CACHE.bin [light shift]\n");return 2;}
 double shift=argc==3?strtod(argv[2],NULL):0;
 if(!isfinite(shift)||fabs(shift)>1)return 2;
 init_lights(shift);ensure_cache();
 FILE *out=fopen(argv[1],"wb");if(!out)return 2;
 uint64_t bits;memcpy(&bits,&shift,8);
 bool ok=u64(out,20261225)&&u64(out,2)&&u64(out,GRID)&&u64(out,bits);
 for(int f=0;f<6;++f)for(int i=0;i<GRID*GRID;++i){
  const Patch *p=&patches[f][cell[f][i]];
  unsigned mask=0;
  for(int j=0;j<4;++j){
   unsigned k=1u<<j,state=(p->blocked&k)?0:(p->uncertain&k)?2:1;
   mask|=state<<(j*2);
  }
  ok=ok&&fputc((int)mask,out)!=EOF;
 }
 return fclose(out)||!ok?2:0;
}
