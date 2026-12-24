#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iterator>
#include <vector>
int main(int argc,char**argv){
 if(argc!=3)return 2;std::ifstream f(argv[1],std::ios::binary);std::vector<uint8_t>b((std::istreambuf_iterator<char>(f)),{});
 if(b.size()<16)return 2;int64_t w,h;std::memcpy(&w,b.data(),8);std::memcpy(&h,b.data()+8,8);
 if(w<2||w>1024||h<1||h>2048||b.size()!=size_t(16+3*w*h))return 2;
 std::vector<int64_t>out(2*(w-1)*h);std::fflush(nullptr);
 for(int y=0;y<h;y++)for(int x=0;x<w-1;x++){
  size_t i=16+3*(y*w+x);double red=b[i],r1=b[i+3],blue=b[i+2],b1=b[i+5];
  double a=red-160.,c=96.-blue,da=(r1-red)/32.,dc=(blue-b1)/32.;int64_t u=0,v=0;
  for(int j=0;j<32;j++){if(a>0.)u+=int64_t(a*8.);if(c>0.)v+=int64_t(c*4.);a+=da;c+=dc;}
  size_t k=2*(y*(w-1)+x);out[k]=u;out[k+1]=v;
 }
 asm volatile("" : : "g"(out.data()) : "memory");std::fflush(nullptr);std::ofstream dst(argv[2],std::ios::binary);
 dst.write(reinterpret_cast<const char*>(out.data()),8*out.size());return dst?0:2;
}
