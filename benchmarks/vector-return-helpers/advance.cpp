#include <array>
#include <cstdio>
using V=std::array<double,3>;
V advance(V p,V g,double k){
 V d{g[0]-p[0],g[1]-p[1],g[2]-p[2]};
 V t{p[1]*g[2]-p[2]*g[1],p[2]*g[0]-p[0]*g[2],p[0]*g[1]-p[1]*g[0]};
 return {p[0]+(d[0]*k+t[0]*.00017),p[1]+(d[1]*k+t[1]*.00017),p[2]+(d[2]*k+t[2]*.00017)};
}
int main(){ V p{.12,-.37,.81},g{-.55,.22,.43},s{};for(int j=0;j<60000;++j){double k=.00031+.00001*double(j%7);p=advance(p,g,k);for(int n=0;n<3;++n)s[n]+=p[n];}for(double x:p)std::printf("%.17g\n",x);for(double x:s)std::printf("%.17g\n",x);}
