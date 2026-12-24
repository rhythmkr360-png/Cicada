// Strict plain and manually row-tiled controls. All pass boundaries identical.
#include <array>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <vector>
#ifndef TILED
#define TILED 0
#endif
#ifndef MATRIX
#define MATRIX 0
#endif
static std::vector<double> load(const char* p) {
  std::ifstream f(p,std::ios::binary|std::ios::ate);auto n=f.tellg();
  if(!f||n<0||n%8)std::exit(2);std::vector<double> a(n/8);
  f.seekg(0);if(!f.read((char*)a.data(),n))std::exit(2);return a;
}
template<int K,int M,bool Bias,bool Clamp>
static inline void project(const double* x,const double* w,const double* bias,double* y){
  int j=0;
  if constexpr(TILED){
    constexpr int L=TILED?TILED:1;
    for(;j+L<=M;j+=L){
      double a[L];for(int t=0;t<L;t++)a[t]=Bias?bias[j+t]:0.0;
      for(int k=0;k<K;k++)for(int t=0;t<L;t++)a[t]=a[t]+x[k]*w[(j+t)*K+k];
      for(int t=0;t<L;t++)y[j+t]=Clamp&&a[t]<0?0.0:a[t];
    }
  }
  for(;j<M;j++){
    double a=Bias?bias[j]:0.0;
    for(int k=0;k<K;k++)a=a+x[k]*w[j*K+k];
    y[j]=Clamp&&a<0?0.0:a;
  }
}
constexpr int K=MATRIX?97:128, M=MATRIX?77:8, W=MATRIX?77*97:8776;
static void calc(const std::vector<double>& x,const std::vector<double>& w,std::vector<double>& y){
  std::array<double,64> h;
  for(size_t q=0;q<x.size()/K;q++){
    if constexpr(MATRIX)project<97,77,false,false>(&x[q*K],w.data(),nullptr,&y[q*M]);
    else{
      project<128,64,true,true>(&x[q*K],w.data(),&w[8704],h.data());
      project<64,8,true,false>(h.data(),&w[8192],&w[8768],&y[q*M]);
    }
  }
}
int main(int n,char**v){
  if(n!=4)return 2;auto x=load(v[1]),w=load(v[2]);if(x.size()%K||w.size()!=W)return 2;
  std::vector<double> y(x.size()/K*M);
  for(int i=0;i<3;i++){calc(x,w,y);asm volatile(""::"r"(y.data()):"memory");}
  std::fflush(nullptr);calc(x,w,y);asm volatile(""::"r"(y.data()):"memory");std::fflush(nullptr);
  std::ofstream o(v[3],std::ios::binary);o.write((const char*)y.data(),y.size()*8);return o?0:2;
}
