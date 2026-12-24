// Matched scalar binary64 implementation of the Cicada reflective-room demo.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>

struct V { double x,y,z; };
V operator+(V a,V b){return {a.x+b.x,a.y+b.y,a.z+b.z};}
V operator-(V a,V b){return {a.x-b.x,a.y-b.y,a.z-b.z};}
V operator*(V a,double s){return {a.x*s,a.y*s,a.z*s};}
V operator/(V a,double s){return {a.x/s,a.y/s,a.z/s};}
V operator*(V a,V b){return {a.x*b.x,a.y*b.y,a.z*b.z};}
double dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
double length(V a){return std::sqrt(dot(a,a));}
double clip(double a){return std::clamp(a,0.0,1.0);}
V rgb(double a,double b,double c){return {a,b,c};}
struct Sphere{V c;double radius;V tint;};
constexpr double FAR=1e6;
double hit(V o,V d,const Sphere& s){
    auto a=o-s.c; double b=dot(a,d),h=b*b-(dot(a,a)-s.radius*s.radius);
    if(h<0)return FAR;
    double q=std::sqrt(h),t=-b-q;
    if(t>.001)return t;
    t=-b+q;return t>.001?t:FAR;
}
Sphere spheres[]={
    {{double(-1.25f),double(-.38f),double(4.2f)},double(1.22f),{double(.92f),double(.95f),1.0}},
    {{double(1.25f),double(-.35f),double(5.0f)},double(1.25f),{double(.99f),double(.86f),double(.66f)}}
};
V pixel(int x,int y,int width,int height){
    V d{(2.0*(double(x)+.5)-double(width))/double(height),
        (double(height)-2.0*(double(y)+.5))/double(height)-.13,2.1};
    d=d/length(d);V o{0,.35,0},acc{0,0,0},weight{1,1,1};bool active=true;
    for(int bounce=0;bounce<4;++bounce){
        if(!active)continue;
        double t=FAR;int kind=0;
        auto plane=[&](double dir,double origin,double boundary,int id){
            double q=(boundary-origin)/dir;
            if(q>.001&&q<t){t=q;kind=id;}
        };
        if(d.x>1e-6)plane(d.x,o.x,4,1);
        if(d.x<-1e-6)plane(d.x,o.x,-4,2);
        if(d.y>1e-6)plane(d.y,o.y,2.8,3);
        if(d.y<-1e-6)plane(d.y,o.y,-1.6,4);
        if(d.z>1e-6)plane(d.z,o.z,9,5);
        if(d.z<-1e-6)plane(d.z,o.z,-1,6);
        auto a=hit(o,d,spheres[0]),b=hit(o,d,spheres[1]);
        if(a<t){t=a;kind=7;}if(b<t){t=b;kind=8;}
        if(!kind){active=false;continue;}
        V p=o+d*t,n{0,0,0},base{.83,.85,.88};
        double refl=.18,emission=0;
        switch(kind){
            case 1:n.x=-1;break; case 2:n.x=1;break;
            case 3:
                n.y=-1;refl=.10;
                if((std::abs(p.x-1.55)<.72||std::abs(p.x+1.55)<.72)&&p.z>1.6&&p.z<7.7)emission=1.75;
                break;
            case 4:{
                n.y=1;refl=.48;base={.86,.87,.89};
                double ux=(p.x+8)*1.25,uz=(p.z+4)*1.25;
                if(ux>=0&&ux<32&&uz>=0&&uz<32) {
                    int ix=int(ux),iz=int(uz);
                    if(ux-double(ix)<.018||uz-double(iz)<.018){base={.35,.37,.40};refl=.18;}
                }break;
            }
            case 5:
                n.z=-1;if((std::abs(p.x-2.55)<.16||std::abs(p.x+2.55)<.16)&&p.y>-.7&&p.y<2.2)emission=1.6;
                break;
            case 6:n.z=1;break;
            case 7:n=(p-spheres[0].c)/spheres[0].radius;base=spheres[0].tint;refl=.88;break;
            case 8:n=(p-spheres[1].c)/spheres[1].radius;base=spheres[1].tint;refl=.90;break;
        }
        if(emission>0){acc=acc+weight*emission;active=false;continue;}
        V start=p+n*.010;double light=.20,specular=0;
        for(int j=0;j<4;++j){
            V q{(j%2==1?1.55:-1.55)-p.x,2.78-p.y,(j>=2?6.5:2.7)-p.z};
            double ll=length(q);
            if(ll<=.001)continue;
            V l=q/ll;double lam=clip(dot(n,l));
            if(lam<=0)continue;
            bool blocked=hit(start,l,spheres[0])<ll||hit(start,l,spheres[1])<ll;
            if(blocked)continue;
            double li=5.2/(ll*ll+1);light+=lam*li;
            V h=l-d;double hl=length(h);
            if(hl>0){double v=clip(dot(n,h)/hl);for(int j=0;j<6;++j)v=v*v;specular+=v*li*2;}
        }
        if(kind>=7){
            double facing=clip(-dot(n,d)),q=1-facing;
            refl=refl+(1-refl)*q*q*q*q*q;
        }
        double diffuse=(1-refl)*light,sp=specular*refl;
        acc=acc+weight*(base*diffuse+rgb(sp,sp,sp));
        weight=weight*( (rgb(.7,.7,.7)+base*.3)*refl );
        double nd=2*dot(n,d);d=d-n*nd;
        double norm=length(d);if(norm>0)d=d/norm;
        o=start;if(weight.x+weight.y+weight.z<.015)active=false;
    }
    acc=acc+weight*.18;
    return {std::sqrt(clip(acc.x*1.06)),std::sqrt(clip(acc.y*1.06)),std::sqrt(clip(acc.z*1.06))};
}
int main(int argc,char** argv){
    constexpr int w=320,h=200;bool pixels=argc==2&&std::strcmp(argv[1],"--pixels")==0;
    uint64_t total=0;
    for(int y=0;y<h;++y)for(int x=0;x<w;++x){
        auto c=pixel(x,y,w,h);int r=int(clip(c.x)*255+.5),g=int(clip(c.y)*255+.5),b=int(clip(c.z)*255+.5);
        total+=uint64_t(r*65536+g*256+b);
        if(pixels)std::printf("%d\n%d\n%d\n",r,g,b);
    }
    if(!pixels)std::printf("%llu\n",(unsigned long long)total);
}
