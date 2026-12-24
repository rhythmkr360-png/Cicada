/* Reference CPU ray tracer, same scene, operation order, samples and sqrt
   algorithm as scene.nr. No graphics library; no GPU or multithreading. */
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#include <string.h>
#include <math.h>

static double clamp01(double x) { if(x<0.0)return 0.0;if(x>1.0)return 1.0;return x; }
static double root(double x) {
    if(x<=0.0)return 0.0;
    #ifdef NR_HW_SQRT
    return sqrt(x);
    #else
    double g=1.0;
    while(g*g<x)g=g*2.0;
    while(g*g>x*4.0)g=g*0.5;
    for(int i=7;i>0;i--)g=(g+x/g)*0.5;
    return g;
    #endif
}
static double intersect(double ox,double oy,double oz,double dx,double dy,double dz,double cx,double cy,double cz,double radius) {
    double x=ox-cx,y=oy-cy,z=oz-cz;
    double a=dx*dx+dy*dy+dz*dz;
    double b=x*dx+y*dy+z*dz;
    double c=x*x+y*y+z*z-radius*radius;
    double disc=b*b-a*c;
    if(disc<0.0)return 10000.0;
    double q=root(disc),t=(-b-q)/a;
    if(t>0.0001)return t;
    t=(-b+q)/a;
    if(t>0.0001)return t;
    return 10000.0;
}
static int64_t floori(double x) { int64_t n=(int64_t)x; return (double)n>x?n-1:n; }
static int64_t pack(double r,double g,double b) {
    return (int64_t)(clamp01(r)*255.0+0.5)*65536+(int64_t)(clamp01(g)*255.0+0.5)*256+(int64_t)(clamp01(b)*255.0+0.5);
}
static double red(int64_t rgb){return (double)(rgb/65536)/255.0;}
static double green(int64_t rgb){return (double)((rgb/256)%256)/255.0;}
static double blue(int64_t rgb){return (double)(rgb%256)/255.0;}
static bool shadow(double x,double y,double z) {
    if(intersect(x,y,z,-0.48,0.8,-0.36,-1.25,0.86,1.35,0.86)<10000.0)return true;
    if(intersect(x,y,z,-0.48,0.8,-0.36,0.53,1.0,2.2,1.0)<10000.0)return true;
    if(intersect(x,y,z,-0.48,0.8,-0.36,1.68,0.56,0.58,0.56)<10000.0)return true;
    if(intersect(x,y,z,-0.48,0.8,-0.36,-0.25,0.44,3.68,0.44)<10000.0)return true;
    return false;
}
static int64_t trace(double ox,double oy,double oz,double dx,double dy,double dz,int64_t depth) {
    double closest=10000.0;
    int64_t id=0;
    if(dy< -0.0001){double t=-oy/dy;if(t>0.0001&&t<closest){closest=t;id=1;}}
    double t=intersect(ox,oy,oz,dx,dy,dz,-1.25,0.86,1.35,0.86);
    if(t<closest){closest=t;id=2;}
    t=intersect(ox,oy,oz,dx,dy,dz,0.53,1.0,2.2,1.0);if(t<closest){closest=t;id=3;}
    t=intersect(ox,oy,oz,dx,dy,dz,1.68,0.56,0.58,0.56);if(t<closest){closest=t;id=4;}
    t=intersect(ox,oy,oz,dx,dy,dz,-0.25,0.44,3.68,0.44);if(t<closest){closest=t;id=5;}
    double sky=clamp01(0.5+dy*0.65);
    if(id==0)return pack(0.27+0.32*sky,0.34+0.37*sky,0.45+0.36*sky);
    double x=ox+dx*closest,y=oy+dy*closest,z=oz+dz*closest;
    double nx=0.0,ny=1.0,nz=0.0,r=0.0,g=0.0,b=0.0,refl=0.2;
    if(id==1){
        if((floori(x)+floori(z))%2==0){r=0.68;g=0.72;b=0.76;}else{r=0.12;g=0.16;b=0.21;}
        refl=0.24;
    }
    if(id==2){nx=(x+1.25)/0.86;ny=(y-0.86)/0.86;nz=(z-1.35)/0.86;r=0.91;g=0.28;b=0.20;refl=0.20;}
    if(id==3){nx=(x-0.53)/1.0;ny=(y-1.0)/1.0;nz=(z-2.2)/1.0;r=0.12;g=0.73;b=0.68;refl=0.34;}
    if(id==4){nx=(x-1.68)/0.56;ny=(y-0.56)/0.56;nz=(z-0.58)/0.56;r=0.98;g=0.65;b=0.19;refl=0.25;}
    if(id==5){nx=(x+0.25)/0.44;ny=(y-0.44)/0.44;nz=(z-3.68)/0.44;r=0.24;g=0.35;b=0.88;refl=0.25;}
    double sx=x+nx*0.001,sy=y+ny*0.001,sz=z+nz*0.001;
    double diffuse=clamp01(nx*(-0.48)+ny*0.8+nz*(-0.36));
    if(diffuse>0.0&&shadow(sx,sy,sz))diffuse=diffuse*0.13;
    double lit=0.19+0.81*diffuse;
    double dot=2.0*(dx*nx+dy*ny+dz*nz);
    double rx=dx-dot*nx,ry=dy-dot*ny,rz=dz-dot*nz;
    double spec=0.0;
    if(diffuse>0.02){
        spec=clamp01((rx*(-0.48)+ry*0.8+rz*(-0.36))/root(dx*dx+dy*dy+dz*dz));
        spec=spec*spec;spec=spec*spec;spec=spec*spec;spec=spec*spec;spec=spec*spec;spec=spec*0.42;
    }
    r=r*lit+spec;g=g*lit+spec;b=b*lit+spec;
    if(depth>0){
        int64_t p=trace(sx,sy,sz,rx,ry,rz,depth-1);
        r=r*(1.0-refl)+red(p)*refl;
        g=g*(1.0-refl)+green(p)*refl;
        b=b*(1.0-refl)+blue(p)*refl;
    }
    double fog=clamp01(closest/(closest+28.0))*0.36;
    r=r*(1.0-fog)+(0.27+0.32*sky)*fog;
    g=g*(1.0-fog)+(0.34+0.37*sky)*fog;
    b=b*(1.0-fog)+(0.45+0.36*sky)*fog;
    return pack(r,g,b);
}
static int64_t sample(double x,double y,double w,double h) {
    double u=(x-w*0.5)/(h*0.5)*0.48;
    double v=(h*0.5-y)/(h*0.5)*0.48-0.11;
    return trace(0.0,1.45,-4.0,u,v,1.0,1);
}
static int64_t pixel(int64_t x,int64_t y,int64_t w,int64_t h) {
    double fx=(double)x,fy=(double)y,fw=(double)w,fh=(double)h;
    int64_t a=sample(fx+0.25,fy+0.25,fw,fh);
    int64_t b=sample(fx+0.75,fy+0.25,fw,fh);
    int64_t c=sample(fx+0.25,fy+0.75,fw,fh);
    int64_t d=sample(fx+0.75,fy+0.75,fw,fh);
    int64_t r=(a/65536+b/65536+c/65536+d/65536+2)/4;
    int64_t g=((a/256)%256+(b/256)%256+(c/256)%256+(d/256)%256+2)/4;
    int64_t q=(a%256+b%256+c%256+d%256+2)/4;
    return r*65536+g*256+q;
}
int main(int argc,char **argv) {
    int64_t w=argc>1?strtoll(argv[1],0,10):640,h=argc>2?strtoll(argv[2],0,10):360;
    bool emit=argc>3&&strcmp(argv[3],"pixels")==0;
    if(w<1||w>4096||h<1||h>4096)return 2;
    uint64_t hash=0;
    for(int64_t y=0;y<h;y++)for(int64_t x=0;x<w;x++){
        int64_t p=pixel(x,y,w,h);
        hash=hash*31+(uint64_t)p;
        if(emit)printf("%" PRId64 "\n",p);
    }
    int64_t signed_hash;memcpy(&signed_hash,&hash,sizeof hash);
    printf("%" PRId64 "\n",signed_hash);return 0;
}
