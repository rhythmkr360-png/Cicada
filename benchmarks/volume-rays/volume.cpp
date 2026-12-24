// The same two finite density fields and fixed ray samples as volume.nr.
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <vector>
static constexpr int W=256,H=144;
static double norm(double a,double b,double c){return a*a+b*b+c*c;}
static uint32_t tone(int n){return std::clamp(n,0,255);}
static uint32_t pixel(unsigned i,uint32_t grain,int64_t seed){
    double sx=(int(i%W)-128)/64.0,sy=(int(i/W%H)-72)/64.0,shift=(seed%17)/32.0;
    int warm=0,cool=0;
    for(int j=0;j<48;j++){
        double z=(j-24)/16.0,x=sx+z*0.125,y=sy-z*0.0625;
        double a=0.765625-norm(x-0.375-shift,y+0.125,z+0.125);
        double b=0.5625-norm((x+0.625+shift)*0.75,(y-0.25)*1.25,z-0.25);
        if(a>0)warm+=int(a*16.0);
        if(b>0)cool+=int(b*32.0);
    }
    int k=grain%5;
    return 0xff000000u | tone(10+k+warm+cool/8) | (tone(14+k+warm/2+cool/2)<<8) | (tone(25+k+warm/7+cool*2)<<16);
}
template<typename T> static bool read(std::vector<T>& v,const char*path){
    std::ifstream f(path,std::ios::binary|std::ios::ate);
    if(!f)return false;
    auto n=f.tellg();if(n<0||n>1024*1024||size_t(n)%sizeof(T))return false;
    v.resize(size_t(n)/sizeof(T));f.seekg(0);return bool(f.read(reinterpret_cast<char*>(v.data()),n));
}
int main(int argc,char**argv){
    std::vector<uint32_t> in,out(W*H);std::vector<int64_t> cfg;
    if(argc!=4||!read(in,argv[1])||in.size()!=W*H||!read(cfg,argv[2])||cfg.size()<2||cfg.size()>65||cfg[0]!=1)return 2;
    std::fflush(nullptr);
    for(size_t p=1;p<cfg.size();p++){
        for(unsigned i=0;i<in.size();i++)out[i]=pixel(i,in[i],cfg[p]);
        // Every completed frame is observable even though only the final one is written.
        asm volatile("" : : "g"(out.data()) : "memory");
        std::fflush(nullptr);
    }
    std::ofstream f(argv[3],std::ios::binary);return f.write(reinterpret_cast<const char*>(out.data()),out.size()*4)?0:2;
}
