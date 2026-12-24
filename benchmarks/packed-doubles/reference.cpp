// Ordinary scalar source, no intrinsics. Target for this benchmark is LE x86-64.
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <cstdlib>
#include <vector>
using Bytes = std::vector<unsigned char>;
static Bytes load(const char *s) {
    auto f=std::fopen(s,"rb"); if(!f || std::fseek(f,0,SEEK_END)) std::exit(2);
    long n=std::ftell(f); if(n<0 || std::fseek(f,0,SEEK_SET)) std::exit(2);
    Bytes v(n); if(std::fread(v.data(),1,v.size(),f)!=v.size() || std::fclose(f)) std::exit(2);
    return v;
}
static double number(const unsigned char *b) {double v; std::memcpy(&v,b,8); return v;}
static void put(unsigned char *b,double v) {std::memcpy(b,&v,8);}
int main(int argc,char **argv) {
    if(argc!=4) return 2;
    auto a=load(argv[1]),cfg=load(argv[2]); if(cfg.size()<16) return 2;
    const double x=number(cfg.data()),y=number(cfg.data()+8);
#ifdef UV
    if(a.size()%16) return 2;
    std::fflush(nullptr);
    for(std::size_t i=0;i<a.size();i+=16) {
        double u=number(a.data()+i),v=number(a.data()+i+8);
        put(a.data()+i,u*.375-v*.125+x); put(a.data()+i+8,u*.125+v*.375+y);
    }
#else
    if(a.size()%8) return 2;
    std::fflush(nullptr);
    const double gain=1.0+x;
    for(std::size_t i=0;i<a.size();i+=8) {
        double v=number(a.data()+i); put(a.data()+i,(v*gain)/(v+x));
    }
#endif
    std::fflush(nullptr);
    auto f=std::fopen(argv[3],"wb");
    return f && std::fwrite(a.data(),1,a.size(),f)==a.size() && !std::fclose(f) ? 0 : 2;
}
