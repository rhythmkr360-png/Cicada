// Strict baseline implementation; optional manual 8-output tiling for forward.
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <vector>
#include <algorithm>
#include <array>
#ifndef TILE
#define TILE 1
#endif
using V=std::vector<double>;
V read(const char*p){std::ifstream f(p,std::ios::binary|std::ios::ate);auto n=f.tellg();if(!f||n<0||n%8)std::exit(2);V x(n/8);f.seekg(0);f.read((char*)x.data(),n);if(!f)std::exit(2);return x;}
void save(const char*p,const V&x){std::ofstream f(p,std::ios::binary);f.write((const char*)x.data(),x.size()*8);if(!f)std::exit(2);}
template<int K,int M,bool ReLU>void proj(const double*__restrict x,const double*__restrict w,const double*__restrict b,double*__restrict y){
 for(int j=0;j<M;j+=TILE){std::array<double,TILE>a;for(int r=0;r<TILE;r++)a[r]=b[j+r];for(int k=0;k<K;k++)for(int r=0;r<TILE;r++)a[r]+=x[k]*w[(j+r)*K+k];for(int r=0;r<TILE;r++)y[j+r]=ReLU&&a[r]<0?0:a[r];}
}
static inline void add(double*__restrict a,double s,const double*__restrict b,int n){for(int k=0;k<n;k++)a[k]+=s*b[k];}
static inline void mark(int e){if(e==3)fflush(nullptr);}
int main(int argc,char**argv){
 if(argc!=8)return 2;V x=read(argv[1]),t=read(argv[2]),w=read(argv[3]);int n=x.size()/128;if(n<1||x.size()!=n*128ul||t.size()!=n*8ul||w.size()!=8776)return 2;
 V g(8776),h(n*64),y(n*8),dy(n*8),dh(n*64),loss(4);for(int e=0;e<4;e++){
 mark(e);std::fill(g.begin(),g.end(),0);mark(e);
 for(int i=0;i<n;i++){proj<128,64,true>(&x[i*128],&w[0],&w[8704],&h[i*64]);proj<64,8,false>(&h[i*64],&w[8192],&w[8768],&y[i*8]);}mark(e);
 double z=0;for(int k=0;k<n*8;k++){dy[k]=y[k]-t[k];z+=dy[k]*dy[k];}loss[e]=z*(0.5/n);mark(e);
 for(int i=0;i<n;i++){auto d=&dh[i*64];std::fill(d,d+64,0.);
 for(int j=0;j<8;j++)add(d,dy[i*8+j],&w[8192+j*64],64);
 for(int k=0;k<64;k++)if(h[i*64+k]<=0.)d[k]=0.;}mark(e);
 for(int i=0;i<n;i++){for(int j=0;j<8;j++){double v=dy[i*8+j];g[8768+j]+=v;add(&g[8192+j*64],v,&h[i*64],64);}
 for(int j=0;j<64;j++){double v=dh[i*64+j];g[8704+j]+=v;add(&g[j*128],v,&x[i*128],128);}}mark(e);
 double lr=0.0078125/n;for(int k=0;k<8776;k++)w[k]-=lr*g[k];mark(e);
 }save(argv[4],w);save(argv[5],g);save(argv[6],loss);save(argv[7],y);}
