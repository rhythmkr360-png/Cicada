// Two moments of each 32-pixel horizontal window. Same scalar source formula.
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iterator>
#include <vector>
int main(int argc,char** argv){
 if(argc!=3)return 2;
 std::ifstream f(argv[1],std::ios::binary);std::vector<uint8_t> b((std::istreambuf_iterator<char>(f)),{});
 if(b.size()<16)return 2;
 int64_t w,h;std::memcpy(&w,b.data(),8);std::memcpy(&h,b.data()+8,8);
 if(w<32||w>4096||h<1||h>4096||b.size()!=size_t(16+w*h))return 2;
 std::vector<int64_t> out((w-31)*h*2);std::fflush(nullptr);
 for(int64_t y=0;y<h;y++)for(int64_t x=0;x<w-31;x++){
  double a=0,beta=0;
  for(int j=0;j<32;j++){
   double u=double(2*j-31)/32.0, weight=1.0-u*u;
   double pixel=b[16+y*w+x+j];
   a+=pixel*weight;beta+=pixel*(u*weight);
  }
  size_t offset=(y*(w-31)+x)*2;
  out[offset]=static_cast<int64_t>(a*1024.0);
  out[offset+1]=static_cast<int64_t>(beta*32768.0);
 }
 std::fflush(nullptr);
 std::ofstream target(argv[2],std::ios::binary);
 target.write(reinterpret_cast<const char*>(out.data()),out.size()*sizeof(int64_t));
 return target?0:2;
}
