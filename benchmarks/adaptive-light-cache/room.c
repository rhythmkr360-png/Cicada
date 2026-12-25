#define _POSIX_C_SOURCE 200809L
// Matched scalar binary64 translation of the repository's room.cpp.
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
#include <stdlib.h>
#include <time.h>
typedef struct {double x,y,z;} V;
static inline V add(V a,V b){return (V){a.x+b.x,a.y+b.y,a.z+b.z};}
static inline V sub(V a,V b){return (V){a.x-b.x,a.y-b.y,a.z-b.z};}
static inline V mul(V a,double s){return (V){a.x*s,a.y*s,a.z*s};}
static inline V divide(V a,double s){return (V){a.x/s,a.y/s,a.z/s};}
static inline V times(V a,V b){return (V){a.x*b.x,a.y*b.y,a.z*b.z};}
static inline double dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
static inline double length(V a){return sqrt(dot(a,a));}
static inline double clip(double a){return a<0.0?0.0:a>1.0?1.0:a;}
static inline V rgb(double a,double b,double c){return (V){a,b,c};}
typedef struct{V c;double radius;V tint;} Sphere;
#define FAR 1e6
static inline double hit(V o,V d,const Sphere *s){
 V a=sub(o,s->c); double b=dot(a,d),h=b*b-(dot(a,a)-s->radius*s->radius);
 if(h<0)return FAR;
 double q=sqrt(h),t=-b-q;
 if(t>.001)return t;
 t=-b+q;return t>.001?t:FAR;
}
/* Shadow tests need only the presence of a root inside the segment. */
static inline bool shadow(V a,V d,double c,double ll){
 double b=dot(a,d),h=b*b-c;
 if(h<0)return false;
 double q=sqrt(h),t=-b-q;
 if(t>.001)return t<ll;
 t=-b+q;return t>.001&&t<ll;
}
static const Sphere spheres[]={
 {{(double)(-1.25f),(double)(-.38f),(double)(4.2f)},(double)(1.22f),{(double)(.92f),(double)(.95f),1.0}},
 {{(double)(1.25f),(double)(-.35f),(double)(5.0f)},(double)(1.25f),{(double)(.99f),(double)(.86f),(double)(.66f)}}
};
static inline void plane(double dir,double origin,double boundary,int id,double *t,int *kind){
 double q=(boundary-origin)/dir;if(q>.001&&q<*t){*t=q;*kind=id;}
}
/* Fixed world-space surface cache. No camera or final RGB data is stored. */
#ifndef ADAPTIVE
#define ADAPTIVE 1
#endif
#ifndef GRID
#define GRID 64
#endif
#ifndef DIFF_TOL
#define DIFF_TOL 0.0015
#endif
#ifndef MAX_PATCH
#define MAX_PATCH (GRID*GRID)
#endif
#ifndef INSTRUMENT
#define INSTRUMENT 0
#endif
#ifndef SPEC_CULL
#define SPEC_CULL 1
#endif
#ifndef CACHE_DIFFUSE
#define CACHE_DIFFUSE 1
#endif
#ifndef SPEC_LIMIT
#define SPEC_LIMIT 0.82
#endif
#define PAD 1e-5
enum {CAMERA_N=6};
static const V cameras[CAMERA_N]={{0,.35,0},{-.35,.35,0},{.35,.35,0},{.12,.58,.08},{-.18,.22,.12},{.25,.40,-.08}};
static V lights[4];
static void init_lights(double shift){
 for(int j=0;j<4;++j)lights[j]=rgb((j%2?1.55:-1.55)+shift,2.78,j>=2?6.5:2.7);
}
static inline void exact_lighting(V p,V n,V start,V d,double *light,double *specular){
 V shadow0=sub(start,spheres[0].c),shadow1=sub(start,spheres[1].c);
 double sc0=dot(shadow0,shadow0)-spheres[0].radius*spheres[0].radius;
 double sc1=dot(shadow1,shadow1)-spheres[1].radius*spheres[1].radius;
 for(int j=0;j<4;++j){
  V q=sub(lights[j],p);double ll2=dot(q,q),ll=sqrt(ll2);
  if(ll<=.001)continue;
  V l=divide(q,ll);double lam=clip(dot(n,l));if(lam<=0)continue;
  if(shadow(shadow0,l,sc0,ll)||shadow(shadow1,l,sc1,ll))continue;
  double li=5.2/(ll2+1);*light+=lam*li;
  V h=sub(l,d);double hl=length(h);
  if(hl>0){double v=clip(dot(n,h)/hl);for(int k=0;k<6;++k)v=v*v;*specular+=v*li*2;}
 }
}
typedef struct {V org,u,v,n;double w,h;} Face;
static const Face faces[6]={
 {{ 4,-1.6,-1},{0,0,1},{0,1,0},{-1,0,0},10,4.4},
 {{-4,-1.6,-1},{0,0,1},{0,1,0},{ 1,0,0},10,4.4},
 {{-4, 2.8,-1},{1,0,0},{0,0,1},{0,-1,0},8,10},
 {{-4,-1.6,-1},{1,0,0},{0,0,1},{0, 1,0},8,10},
 {{-4,-1.6, 9},{1,0,0},{0,1,0},{0,0,-1},8,4.4},
 {{-4,-1.6,-1},{1,0,0},{0,1,0},{0,0, 1},8,4.4}
};
typedef struct {
 float diffuse[4];float u0,v0,inv_du,inv_dv;
 float dir[4][5];
 uint8_t clear,blocked,uncertain,interp;
} Patch;
static Patch patches[6][MAX_PATCH];
static uint16_t cell[6][GRID*GRID];
static unsigned int n_patches[6],n_uncertain,n_interp,n_stable;
static V cache_lights[4];
static bool cache_valid=false;
static unsigned long count_calls,count_exact,count_hits,count_uncertain,count_interp,count_tested,count_skipped,count_spec_culled;
static inline V pos(const Face *f,double u,double v){return add(f->org,add(mul(f->u,u),mul(f->v,v)));}
static inline double dist2_segment(V c,V a,V b){
 V d=sub(b,a),q=sub(c,a);double denom=dot(d,d),t=denom>0?clip(dot(q,d)/denom):0;
 V q2=sub(q,mul(d,t));return dot(q2,q2);
}
/* A centre segment and every segment on the patch differ by at most the
   half diagonal, because the room normal is constant and the light
   endpoint is fixed. Use expanded margins near segment endpoints.
   The original ray code casts from surface + n*.010 but points toward
   light from the surface; its endpoint is therefore light + n*.010. */
static int visibility(const Face *f,V p,double rho,int j){
 V q=sub(lights[j],p);
 if(dot(f->n,q)<=0)return 0; // light behind a planar wall; exact ordinary scene
 V a=add(p,mul(f->n,.010)),b=add(lights[j],mul(f->n,.010));
 bool unk=false;double margin=rho+PAD;
 for(int k=0;k<2;++k){
  const Sphere *s=&spheres[k];double r=s->radius;
  double md2=dist2_segment(s->c,a,b),high=r+margin,low=r-margin;
  if(md2>high*high)continue;
  V da=sub(a,s->c),db=sub(b,s->c);
  double ends=r+margin+.002;
  if(low>0 && md2<low*low && dot(da,da)>ends*ends && dot(db,db)>ends*ends)return 0;
  unk=true;
 }
 return unk?2:1;
}
static double exact_diffuse(const Face *f,V p,unsigned mask){
 double out=0;
 for(int j=0;j<4;++j)if(mask&(1u<<j)){
  V q=sub(lights[j],p);double ll2=dot(q,q),ll=sqrt(ll2);
  if(ll<=.001)continue;
  V l=divide(q,ll);double lam=clip(dot(f->n,l));
  out+=lam*(5.2/(ll2+1));
 }
 return out;
}
static double bilinear(const Patch *p,double u,double v){
 double fu=clip((u-p->u0)*p->inv_du),fv=clip((v-p->v0)*p->inv_dv);
 double x=p->diffuse[0]+fu*(p->diffuse[1]-p->diffuse[0]);
 double y=p->diffuse[2]+fu*(p->diffuse[3]-p->diffuse[2]);
 return x+fv*(y-x);
}
static void make_patch(int face,int x,int y,int size){
 const Face *f=&faces[face];
 double u0=f->w*x/GRID,v0=f->h*y/GRID,du=f->w*size/GRID,dv=f->h*size/GRID;
 V mid=pos(f,u0+du*.5,v0+dv*.5);double rho=.5*sqrt(du*du+dv*dv);
 Patch p={.u0=(float)u0,.v0=(float)v0,.inv_du=(float)(1/du),.inv_dv=(float)(1/dv)};
 for(int j=0;j<4;++j){
    int k=visibility(f,mid,rho,j);
    if(k==0)p.blocked|=1u<<j;
    else if(k==1)p.clear|=1u<<j;
    else p.uncertain|=1u<<j;
 }
 bool smooth=false;
 if(!p.uncertain){
  // Bound the normalized light direction over this entire patch by
  // its angular cone; a possible zero-distance light gets the broad
  // bound of 2, disabling speculative culling.
  if(SPEC_CULL)for(int j=0;j<4;++j)if(p.clear&(1u<<j)){
   V q=sub(lights[j],mid);double ll=length(q);
   V l=ll>0?divide(q,ll):rgb(0,0,0);
   double ratio=ll>rho?rho/ll:1;
   double delta=ratio<1?sqrt(2*ratio*ratio/(1+sqrt(1-ratio*ratio))):2;
   p.dir[j][0]=l.x;p.dir[j][1]=l.y;p.dir[j][2]=l.z;p.dir[j][3]=delta+PAD;p.dir[j][4]=dot(f->n,l);
  }
  p.diffuse[0]=(float)exact_diffuse(f,pos(f,u0,v0),p.clear);
  p.diffuse[1]=(float)exact_diffuse(f,pos(f,u0+du,v0),p.clear);
  p.diffuse[2]=(float)exact_diffuse(f,pos(f,u0,v0+dv),p.clear);
  p.diffuse[3]=(float)exact_diffuse(f,pos(f,u0+du,v0+dv),p.clear);
  smooth=true;
  for(int sy=0;sy<=2;++sy)for(int sx=0;sx<=2;++sx){
   double u=u0+du*sx*.5,v=v0+dv*sy*.5;
   if(fabs(exact_diffuse(f,pos(f,u,v),p.clear)-bilinear(&p,u,v))>DIFF_TOL)smooth=false;
  }
 }
 if(size>1 && (p.uncertain||!smooth)){
  int h=size/2;make_patch(face,x,y,h);make_patch(face,x+h,y,h);make_patch(face,x,y+h,h);make_patch(face,x+h,y+h,h);return;
 }
 p.interp=smooth&&!p.uncertain;
 unsigned k=n_patches[face]++;
 if(k>=MAX_PATCH){fprintf(stderr,"patch budget too small\n");exit(2);}
 patches[face][k]=p;n_interp+=p.interp;n_uncertain+=!!p.uncertain;n_stable+=!p.uncertain;
 for(int j=y;j<y+size;++j)for(int i=x;i<x+size;++i)cell[face][j*GRID+i]=k;
}
static bool ensure_cache(void){
 if(cache_valid&&!memcmp(cache_lights,lights,sizeof(lights)))return false;
 _Static_assert((GRID&(GRID-1))==0 && GRID<=256,"GRID must be a power of 2 and <=256");
 memset(n_patches,0,sizeof(n_patches));n_interp=n_uncertain=n_stable=0;
 for(int f=0;f<6;++f)make_patch(f,0,0,GRID);
 memcpy(cache_lights,lights,sizeof(lights));cache_valid=true;return true;
}
static inline const Patch *lookup(int kind,V p,double *u,double *v){
 double us,vs,w,h;
 if(kind<=2){*u=p.z+1;*v=p.y+1.6;w=10;h=4.4;us=GRID/10.;vs=GRID/4.4;}
 else if(kind<=4){*u=p.x+4;*v=p.z+1;w=8;h=10;us=GRID/8.;vs=GRID/10.;}
 else{*u=p.x+4;*v=p.y+1.6;w=8;h=4.4;us=GRID/8.;vs=GRID/4.4;}
 if(*u<0||*v<0||*u>w||*v>h)return NULL;
 int x=(int)(*u*us),y=(int)(*v*vs);if(x>=GRID)x=GRID-1;if(y>=GRID)y=GRID-1;
 return &patches[kind-1][cell[kind-1][y*GRID+x]];
}
// If the actual light half-vector must have cosine < SPEC_LIMIT,
// even its brightest possible specular contribution is negligible.
// For any dL with norm<=delta, n·h <= n·h0+delta and |h|>=|h0|-delta.
// Compare squared norms without computing a square root. The real
// eye direction d is always used; potentially bright specular rays
// fall back to the exact per-hit direction calculation.
static inline bool tiny_spec(const Patch *cp,int j,double nd,V d){
 const float *v=cp->dir[j];
 V h={v[0]-d.x,v[1]-d.y,v[2]-d.z};
 double delta=v[3],top=v[4]-nd+delta+PAD;
 if(top<=0)return true;
 double t=top*(1.0/SPEC_LIMIT)+delta+PAD;
 return t*t<dot(h,h);
}
static inline void cached_lighting(int kind,V p,V n,V start,V d,double *light,double *specular){
 double u,v;const Patch *cp=lookup(kind,p,&u,&v);
 if(INSTRUMENT)count_calls++;
 if(!cp){if(INSTRUMENT)count_exact++;exact_lighting(p,n,start,d,light,specular);return;}
 if(INSTRUMENT){count_hits++;count_uncertain+=!!cp->uncertain;count_interp+=CACHE_DIFFUSE&&cp->interp;}
 bool approx=CACHE_DIFFUSE&&cp->interp;
 if(approx){
   *light+=bilinear(cp,u,v);
   double nd=dot(n,d);
   for(int j=0;j<4;++j)if(cp->clear&(1u<<j)){
    if(INSTRUMENT)count_skipped++;
    if(SPEC_CULL&&tiny_spec(cp,j,nd,d)){if(INSTRUMENT)count_spec_culled++;continue;}
    V q=sub(lights[j],p);double ll2=dot(q,q),ll=sqrt(ll2);if(ll<=.001)continue;
    V l=divide(q,ll);V h=sub(l,d);double hl=length(h);
    if(hl>0){double cosine=clip(dot(n,h)/hl);for(int k=0;k<6;++k)cosine=cosine*cosine;*specular+=cosine*(5.2/(ll2+1))*2;}
   }
   if(INSTRUMENT)for(int j=0;j<4;++j)if(cp->blocked&(1u<<j))count_skipped++;
   return;
 }
 // We skip exact sphere work only with a conservative patch proof.
 // Specular remains a function of the actual normal/light direction/view.
 V shadow0={0,0,0},shadow1={0,0,0};double sc0=0,sc1=0;
 if(cp->uncertain){
  shadow0=sub(start,spheres[0].c);shadow1=sub(start,spheres[1].c);
  sc0=dot(shadow0,shadow0)-spheres[0].radius*spheres[0].radius;
  sc1=dot(shadow1,shadow1)-spheres[1].radius*spheres[1].radius;
 }
 for(int j=0;j<4;++j){
  unsigned k=1u<<j;
  if(cp->blocked&k){if(INSTRUMENT)count_skipped++;continue;}
  V q=sub(lights[j],p);double ll2=dot(q,q),ll=sqrt(ll2);if(ll<=.001)continue;
  V l=divide(q,ll);double lam=clip(dot(n,l));if(lam<=0)continue;
  if(cp->uncertain&k){
   if(INSTRUMENT)count_tested++;
   if(shadow(shadow0,l,sc0,ll)||shadow(shadow1,l,sc1,ll))continue;
  }else if(INSTRUMENT)count_skipped++;
  double li=5.2/(ll2+1);
  *light+=lam*li;
  V h=sub(l,d);double hl=length(h);
  if(hl>0){double cosine=clip(dot(n,h)/hl);for(int k=0;k<6;++k)cosine=cosine*cosine;*specular+=cosine*li*2;}
 }
}

static V pixel(int x,int y,int width,int height,int view){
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
#if ADAPTIVE
  if(kind<=6 && cache_valid) cached_lighting(kind,p,n,start,d,&light,&specular);
  else exact_lighting(p,n,start,d,&light,&specular);
#else
  exact_lighting(p,n,start,d,&light,&specular);
#endif
  if(kind>=7){double facing=clip(-dot(n,d)),q=1-facing;refl=refl+(1-refl)*q*q*q*q*q;}
  double diffuse=(1-refl)*light,sp=specular*refl;
  acc=add(acc,times(weight,add(mul(base,diffuse),rgb(sp,sp,sp))));
  weight=times(weight,mul(add(rgb(.7,.7,.7),mul(base,.3)),refl));
  if(kind<=2)d.x=-d.x;else if(kind<=4)d.y=-d.y;else if(kind<=6)d.z=-d.z;else {double nd=2*dot(n,d);d=sub(d,mul(n,nd));}
  double norm=length(d);if(norm>0)d=divide(d,norm);
  o=start;if(weight.x+weight.y+weight.z<.015)active=false;
 }
 acc=add(acc,mul(weight,.18));
 return rgb(sqrt(clip(acc.x*1.06)),sqrt(clip(acc.y*1.06)),sqrt(clip(acc.z*1.06)));
}
static double now_seconds(void){
 struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;
}
int main(int argc,char **argv){
 int width=320,height=200,view=0,frames=1;double shift=0,relight=0;
 const char *output=NULL;bool camera_cycle=false;
 for(int i=1;i<argc;++i){
  if(!strcmp(argv[i],"--width")&&i+1<argc)width=atoi(argv[++i]);
  else if(!strcmp(argv[i],"--height")&&i+1<argc)height=atoi(argv[++i]);
  else if(!strcmp(argv[i],"--view")&&i+1<argc)view=atoi(argv[++i]);
  else if(!strcmp(argv[i],"--frames")&&i+1<argc)frames=atoi(argv[++i]);
  else if(!strcmp(argv[i],"--cycle"))camera_cycle=true;
  else if(!strcmp(argv[i],"--output")&&i+1<argc)output=argv[++i];
  else if(!strcmp(argv[i],"--shift")&&i+1<argc)shift=strtod(argv[++i],NULL);
  else if(!strcmp(argv[i],"--relight")&&i+1<argc)relight=strtod(argv[++i],NULL);
  else {fprintf(stderr,"invalid argument\n");return 2;}
 }
 if(width<=0||height<=0||width>4096||height>4096||view<0||view>=CAMERA_N||frames<1||frames>300||!isfinite(shift)||fabs(shift)>1||!isfinite(relight)||fabs(relight)>1)return 2;
 if(shift+relight>1||shift+relight< -1)return 2;
 uint8_t *image=malloc((size_t)width*height*3);if(!image)return 2;
 init_lights(shift);
 printf("{\"mode\":\"%s\",\"width\":%d,\"height\":%d,\"grid\":%d,\"diff_tolerance\":%.7g,\"spec_limit\":%.7g,\"cache_diffuse\":%d,\"frame_ms\":[",ADAPTIVE?"adaptive":"exact",width,height,GRID,(double)DIFF_TOL,(double)SPEC_LIMIT,CACHE_DIFFUSE);
 double build_ms=0,first_build=0;unsigned rebuilds=0;uint64_t combined=0;
 for(int f=0;f<frames;++f){
  if(f&&relight!=0&&f==frames/2)init_lights(shift+relight);
  double build_start=now_seconds();
  if(ADAPTIVE && ensure_cache()){
   double ms=(now_seconds()-build_start)*1e3;build_ms+=ms;if(!f)first_build=ms;rebuilds++;
  }
  int cam=camera_cycle?(view+f)%CAMERA_N:view;double begin=now_seconds();
  uint64_t total=0;
  for(int y=0;y<height;++y)for(int x=0;x<width;++x){
   V c=pixel(x,y,width,height,cam);int r=(int)(clip(c.x)*255+.5),g=(int)(clip(c.y)*255+.5),b=(int)(clip(c.z)*255+.5);
   size_t off=((size_t)y*width+x)*3;image[off]=r;image[off+1]=g;image[off+2]=b;
   total+=(uint64_t)(r*65536+g*256+b);
  }
  double ms=(now_seconds()-begin)*1e3;
  printf("%s%.8f",f?",":"",ms);combined=combined*UINT64_C(3141592653)+total;
 }
 unsigned total=0;for(int f=0;f<6;++f)total+=n_patches[f];
 printf("],\"build_ms\":%.8f,\"first_build_ms\":%.8f,\"rebuilds\":%u,\"patches\":%u,\"stable\":%u,\"uncertain\":%u,\"interpolated\":%u,\"cache_bytes\":%zu,\"active_cache_bytes\":%zu,\"checksum\":%llu,\"calls\":%lu,\"hits\":%lu,\"exact_fallbacks\":%lu,\"uncertain_hits\":%lu,\"interpolated_hits\":%lu,\"shadow_test_lights\":%lu,\"proven_shadow_lights\":%lu,\"tiny_spec_culls\":%lu}\n",
  build_ms,first_build,rebuilds,total,n_stable,n_uncertain,n_interp,ADAPTIVE?sizeof(patches)+sizeof(cell):0,ADAPTIVE?total*sizeof(Patch)+sizeof(cell):0,
  (unsigned long long)combined,count_calls,count_hits,count_exact,count_uncertain,count_interp,count_tested,count_skipped,count_spec_culled);
 if(output){FILE *f=fopen(output,"wb");if(!f||fwrite(image,3,(size_t)width*height,f)!=(size_t)width*height)return 2;fclose(f);}
 free(image);return 0;
}
