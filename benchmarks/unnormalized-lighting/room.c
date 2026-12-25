// Matched C17 version of the unnormalized native Cicada lighting math.
// Reuse original scene/pixel comparison, cache builder, and checked fallback geometry.
#define main prior_room_main
#include "../adaptive-light-cache/room.c"
#undef main
#ifndef CHECKSUM_ONLY
#define CHECKSUM_ONLY 0
#endif
#ifndef BYTE_MAP
#define BYTE_MAP 0
#endif
static unsigned char byte_grid[6*64*64];
static bool external_map=false;
static double map_shift;
static inline unsigned mask_at(int kind,V p){
 if(kind>=7)return 170;
 double ux,vy;
 if(kind<=2){ux=(p.z+1)*6.4;vy=(p.y+1.6)*14.545454545454545;}
 else if(kind<=4){ux=(p.x+4)*8;vy=(p.z+1)*6.4;}
 else {ux=(p.x+4)*8;vy=(p.y+1.6)*14.545454545454545;}
 if(ux<0||vy<0||ux>64||vy>64)return 170;
 int x=(int)ux,y=(int)vy;if(x>=64)x=63;if(y>=64)y=63;
 return byte_grid[(kind-1)*4096+y*64+x];
}
static uint64_t readword(const unsigned char *s){uint64_t v=0;for(int i=0;i<8;++i)v|=(uint64_t)s[i]<<(8*i);return v;}
static bool load_byte_map(const char *path){
 FILE *f=fopen(path,"rb");if(!f)return false;unsigned char h[32];
 bool ok=fread(h,1,32,f)==32&&fread(byte_grid,1,sizeof(byte_grid),f)==sizeof(byte_grid)&&fgetc(f)==EOF;
 fclose(f);if(!ok||readword(h)!=20261225||readword(h+8)!=2||readword(h+16)!=64)return false;
 uint64_t bits=readword(h+24);memcpy(&map_shift,&bits,8);
 return isfinite(map_shift)&&fabs(map_shift)<=1;
}
static inline void fused_lighting(int kind,V p,V n,V start,V d,double ndot,double *light,double *specular){
 unsigned clear=0,blocked=0,uncertain=15;
 if(ADAPTIVE&&BYTE_MAP&&external_map){
  unsigned mask=mask_at(kind,p);uncertain=0;
  for(int j=0;j<4;++j){unsigned a=(mask>>(2*j))&3u;if(a==0)blocked|=1u<<j;else if(a>=2)uncertain|=1u<<j;}
 }else if(ADAPTIVE&&kind<=6&&cache_valid){
  double u,v;const Patch *cp=lookup(kind,p,&u,&v);
  if(cp){clear=cp->clear;blocked=cp->blocked;uncertain=cp->uncertain;}
 }
 (void)clear;
 for(int j=0;j<4;++j){
  unsigned state=1u<<j;if(blocked&state)continue;
  V q=sub(lights[j],p);
  double ll2=dot(q,q),ll=sqrt(ll2);
  if(ll<=.001)continue;
  double lamdot=dot(n,q),lam=clip(lamdot/ll);
  if(lam<=0)continue;
  if(uncertain&state){
   V l=divide(q,ll);
   if(hit(start,l,&spheres[0])<ll||hit(start,l,&spheres[1])<ll)continue;
  }
  double li=5.2/(ll2+1);*light+=lam*li;
  double nh=lamdot-ll*ndot,hh=2*ll*(ll-dot(q,d));
  if(hh<=ll2*1e-8){V hv=sub(q,mul(d,ll));hh=dot(hv,hv);nh=dot(n,hv);}
  if(nh>0&&hh>0){
   double v=clip(nh*nh/hh);
   for(int k=0;k<5;++k)v=v*v;
   *specular+=v*li*2;
  }
 }
}
static V pixel_fast(int x,int y,int width,int height,int view){
 V d={(2.0*((double)x+.5)-(double)width)/(double)height,
      ((double)height-2.0*((double)y+.5))/(double)height-.13,2.1};
 const V camera=cameras[view%CAMERA_N];
 d=divide(d,length(d));V o=camera,acc={0,0,0},weight={1,1,1};bool active=true;
 for(int bounce=0;bounce<4;++bounce){
  if(!active)continue;
  double t=FAR;int kind=0;
  if(d.x>1e-6)plane(d.x,o.x,4,1,&t,&kind);
  if(d.x<-1e-6)plane(d.x,o.x,-4,2,&t,&kind);
  if(d.y>1e-6)plane(d.y,o.y,2.8,3,&t,&kind);
  if(d.y<-1e-6)plane(d.y,o.y,-1.6,4,&t,&kind);
  if(d.z>1e-6)plane(d.z,o.z,9,5,&t,&kind);
  if(d.z<-1e-6)plane(d.z,o.z,-1,6,&t,&kind);
  double a=hit(o,d,&spheres[0]),b=hit(o,d,&spheres[1]);
  if(a<t){t=a;kind=7;}if(b<t){t=b;kind=8;}
  if(!kind){active=false;continue;}
  V p=add(o,mul(d,t)),n={0,0,0},base={.83,.85,.88};
  double refl=.18,emission=0;
  switch(kind){
   case 1:n.x=-1;break;case 2:n.x=1;break;
   case 3:n.y=-1;refl=.10;
    if((fabs(p.x-1.55)<.72||fabs(p.x+1.55)<.72)&&p.z>1.6&&p.z<7.7)emission=1.75;
    break;
   case 4:{n.y=1;refl=.48;base=rgb(.86,.87,.89);
    double ux=(p.x+8)*1.25,uz=(p.z+4)*1.25;
    if(ux>=0&&ux<32&&uz>=0&&uz<32){
     int ix=(int)ux,iz=(int)uz;
     if(ux-(double)ix<.018||uz-(double)iz<.018){base=rgb(.35,.37,.40);refl=.18;}
    }break;}
   case 5:n.z=-1;if((fabs(p.x-2.55)<.16||fabs(p.x+2.55)<.16)&&p.y>-.7&&p.y<2.2)emission=1.6;break;
   case 6:n.z=1;break;
   case 7:n=divide(sub(p,spheres[0].c),spheres[0].radius);base=spheres[0].tint;refl=.88;break;
   case 8:n=divide(sub(p,spheres[1].c),spheres[1].radius);base=spheres[1].tint;refl=.90;break;
  }
  if(emission>0){acc=add(acc,mul(weight,emission));active=false;continue;}
  V start=add(p,mul(n,.010));double light=.20,specular=0;
  double ndot=dot(n,d);fused_lighting(kind,p,n,start,d,ndot,&light,&specular);
  if(kind>=7){double facing=clip(-ndot),q=1-facing;refl=refl+(1-refl)*q*q*q*q*q;}
  double diffuse=(1-refl)*light,sp=specular*refl;
  acc=add(acc,times(weight,add(mul(base,diffuse),rgb(sp,sp,sp))));
  if(acc.x*1.06>=1 && acc.y*1.06>=1 && acc.z*1.06>=1){active=false;continue;}
  weight=times(weight,mul(add(rgb(.7,.7,.7),mul(base,.3)),refl));
  if(kind<=2)d.x=-d.x;else if(kind<=4)d.y=-d.y;else if(kind<=6)d.z=-d.z;else {double nd=2*ndot;d=sub(d,mul(n,nd));}
  double norm=length(d);if(norm>0)d=divide(d,norm);
  o=start;if(weight.x+weight.y+weight.z<.015)active=false;
 }
 acc=add(acc,mul(weight,.18));
 return rgb(sqrt(clip(acc.x*1.06)),sqrt(clip(acc.y*1.06)),sqrt(clip(acc.z*1.06)));
}
int main(int argc,char **argv){
 int width=320,height=200,view=0,frames=1;double shift=0,relight=0;
 const char *output=NULL,*mapfile=NULL;bool camera_cycle=false;
 for(int i=1;i<argc;++i){
  if(!strcmp(argv[i],"--width")&&i+1<argc)width=atoi(argv[++i]);
  else if(!strcmp(argv[i],"--height")&&i+1<argc)height=atoi(argv[++i]);
  else if(!strcmp(argv[i],"--view")&&i+1<argc)view=atoi(argv[++i]);
  else if(!strcmp(argv[i],"--frames")&&i+1<argc)frames=atoi(argv[++i]);
  else if(!strcmp(argv[i],"--cycle"))camera_cycle=true;
  else if(!strcmp(argv[i],"--output")&&i+1<argc)output=argv[++i];
  else if(!strcmp(argv[i],"--shift")&&i+1<argc)shift=strtod(argv[++i],NULL);
  else if(!strcmp(argv[i],"--map")&&i+1<argc)mapfile=argv[++i];
  else if(!strcmp(argv[i],"--relight")&&i+1<argc)relight=strtod(argv[++i],NULL);
  else {fprintf(stderr,"invalid argument\n");return 2;}
 }
 if(width<=0||height<=0||width>4096||height>4096||view<0||view>=CAMERA_N||frames<1||frames>300||!isfinite(shift)||fabs(shift)>1||!isfinite(relight)||fabs(relight)>1)return 2;
 if(shift+relight>1||shift+relight< -1)return 2;
 uint8_t *image=malloc((size_t)width*height*3);if(!image)return 2;
 if(BYTE_MAP){if(!mapfile||!load_byte_map(mapfile)||relight!=0)return 2;external_map=true;shift=map_shift;}
 init_lights(shift);
 printf("{\"mode\":\"%s\",\"width\":%d,\"height\":%d,\"grid\":%d,\"diff_tolerance\":%.7g,\"spec_limit\":%.7g,\"cache_diffuse\":%d,\"frame_ms\":[",ADAPTIVE?"fused-visibility":"fused-exact",width,height,GRID,(double)DIFF_TOL,(double)SPEC_LIMIT,CACHE_DIFFUSE);
 double build_ms=0,first_build=0;unsigned rebuilds=0;uint64_t combined=0;
 for(int f=0;f<frames;++f){
  if(f&&relight!=0&&f==frames/2)init_lights(shift+relight);
  double build_start=now_seconds();
  if(ADAPTIVE && !external_map && ensure_cache()){
   double ms=(now_seconds()-build_start)*1e3;build_ms+=ms;if(!f)first_build=ms;rebuilds++;
  }
  int cam=camera_cycle?(view+f)%CAMERA_N:view;double begin=now_seconds();
  uint64_t total=0;
  for(int y=0;y<height;++y)for(int x=0;x<width;++x){
   V c=pixel_fast(x,y,width,height,cam);int r=(int)(clip(c.x)*255+.5),g=(int)(clip(c.y)*255+.5),b=(int)(clip(c.z)*255+.5);
   if(!CHECKSUM_ONLY){size_t off=((size_t)y*width+x)*3;image[off]=r;image[off+1]=g;image[off+2]=b;}
   total+=(uint64_t)(r*65536+g*256+b);
  }
  double ms=(now_seconds()-begin)*1e3;
  printf("%s%.8f",f?",":"",ms);combined=combined*UINT64_C(3141592653)+total;
 }
 unsigned total=0;for(int f=0;f<6;++f)total+=n_patches[f];
 printf("],\"build_ms\":%.8f,\"first_build_ms\":%.8f,\"rebuilds\":%u,\"patches\":%u,\"stable\":%u,\"uncertain\":%u,\"interpolated\":%u,\"cache_bytes\":%zu,\"active_cache_bytes\":%zu,\"checksum\":%llu,\"calls\":%lu,\"hits\":%lu,\"exact_fallbacks\":%lu,\"uncertain_hits\":%lu,\"interpolated_hits\":%lu,\"shadow_test_lights\":%lu,\"proven_shadow_lights\":%lu,\"tiny_spec_culls\":%lu}\n",
  build_ms,first_build,rebuilds,total,n_stable,n_uncertain,n_interp,ADAPTIVE?(external_map?sizeof(byte_grid):sizeof(patches)+sizeof(cell)):0,ADAPTIVE?(external_map?sizeof(byte_grid):total*sizeof(Patch)+sizeof(cell)):0,
  (unsigned long long)combined,count_calls,count_hits,count_exact,count_uncertain,count_interp,count_tested,count_skipped,count_spec_culled);
 if(output){if(CHECKSUM_ONLY)return 2;FILE *f=fopen(output,"wb");if(!f||fwrite(image,3,(size_t)width*height,f)!=(size_t)width*height)return 2;fclose(f);}
 free(image);return 0;
}
