// Matched scalar binary64 translation of the repository's room.cpp.
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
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
static V pixel(int x,int y,int width,int height){
 V d={(2.0*((double)x+.5)-(double)width)/(double)height,
      ((double)height-2.0*((double)y+.5))/(double)height-.13,2.1};
 d=divide(d,length(d));V o={0,.35,0},acc={0,0,0},weight={1,1,1};bool active=true;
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
  V shadow0=sub(start,spheres[0].c),shadow1=sub(start,spheres[1].c);
  double sc0=dot(shadow0,shadow0)-spheres[0].radius*spheres[0].radius;
  double sc1=dot(shadow1,shadow1)-spheres[1].radius*spheres[1].radius;
  for(int j=0;j<4;++j){
   V q={(j%2==1?1.55:-1.55)-p.x,2.78-p.y,(j>=2?6.5:2.7)-p.z};
   double ll2=dot(q,q),ll=sqrt(ll2);if(ll<=.001)continue;
   V l=divide(q,ll);double lam=clip(dot(n,l));if(lam<=0)continue;
   bool blocked=shadow(shadow0,l,sc0,ll)||shadow(shadow1,l,sc1,ll);
   if(blocked)continue;
   double li=5.2/(ll2+1);light+=lam*li;
   V h=sub(l,d);double hl=length(h);
   if(hl>0){double v=clip(dot(n,h)/hl);for(int k=0;k<6;++k)v=v*v;specular+=v*li*2;}
  }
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
int main(int argc,char **argv){
 enum{w=320,h=200};bool pixels=argc==2&&strcmp(argv[1],"--pixels")==0;uint64_t total=0;
 for(int y=0;y<h;++y)for(int x=0;x<w;++x){
  V c=pixel(x,y,w,h);int r=(int)(clip(c.x)*255+.5),g=(int)(clip(c.y)*255+.5),b=(int)(clip(c.z)*255+.5);
  total+=(uint64_t)(r*65536+g*256+b);if(pixels)printf("%d\n%d\n%d\n",r,g,b);
 }
 if(!pixels)printf("%llu\n",(unsigned long long)total);
 return 0;
}
