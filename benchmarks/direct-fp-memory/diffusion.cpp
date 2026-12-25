#include <cstdint>
#include <fstream>
#include <iostream>
#include <vector>
int main(int argc,char **argv) {
 constexpr int w=640,h=360;
 if(argc<2)return 1;
 std::ifstream f(argv[1],std::ios::binary|std::ios::ate);
 if(!f||f.tellg()!=std::streamoff(w*h*8)){std::cout<<"-1\n";return 1;}
 f.seekg(0);
 std::vector<double> in(w*h),out((w-2)*(h-2));
 if(!f.read(reinterpret_cast<char*>(in.data()),w*h*8))return 1;
 int64_t total=0;
 for(int pass=0;pass<8;++pass)for(int y=0;y<h-2;++y)for(int x=0;x<w-2;++x){
  int p=(y+1)*w+x+1;double m=in[p];
  double v=m+0.125*((in[p-w]+in[p+w])+(in[p-1]+in[p+1])-4.0*m);
  out[y*(w-2)+x]=v;total+=static_cast<int64_t>(v*1024.0);
 }
 if(argc>2){std::ofstream o(argv[2],std::ios::binary);o.write(reinterpret_cast<char*>(out.data()),out.size()*8);}
 std::cout<<total<<'\n';
}
