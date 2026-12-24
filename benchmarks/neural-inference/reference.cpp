#include <array>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <vector>
using F = double;
static std::vector<F> load(const char* path){
  std::ifstream f(path,std::ios::binary|std::ios::ate);
  auto n=f.tellg(); if(!f || n<0 || n%8) std::exit(2);
  std::vector<F> a(n/8); f.seekg(0); if(!f.read((char*)a.data(),n)) std::exit(2); return a;
}
static void forward(const std::vector<F>& input,const std::vector<F>& w,std::vector<F>& output){
  std::array<F,64> h;
  for(size_t b=0;b<input.size()/128;b++){
    for(int j=0;j<64;j++){
      F s=w[8704+j];
      for(int k=0;k<128;k++) s=s+input[b*128+k]*w[j*128+k];
      h[j]=s<0?0:s;
    }
    for(int j=0;j<8;j++){
      F s=w[8768+j];
      for(int k=0;k<64;k++) s=s+h[k]*w[8192+j*64+k];
      output[b*8+j]=s;
    }
  }
}
int main(int argc,char**argv){
  if(argc!=4)return 2;
  auto x=load(argv[1]),w=load(argv[2]);if(x.size()%128||w.size()!=8776)return 2;
  std::vector<F> y(x.size()/128*8);
  for(int i=0;i<3;i++){forward(x,w,y);asm volatile(""::"r"(y.data()):"memory");}
  std::fflush(nullptr);forward(x,w,y);asm volatile(""::"r"(y.data()):"memory");std::fflush(nullptr);
  std::ofstream o(argv[3],std::ios::binary);o.write((char*)y.data(),y.size()*sizeof(F));return o?0:2;
}
