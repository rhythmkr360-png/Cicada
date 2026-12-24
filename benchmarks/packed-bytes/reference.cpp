// Matched CLI: whole file, in-place grayscale or count NUL bytes, print sum.
// Use default scalar C++ source; allow the compiler's ordinary -O3 vectorizer.
#include <cstdint>
#include <cstdio>
#include <vector>

int main(int argc,char** argv) {
#ifdef COUNT_BYTES
    if(argc!=2) return 2;
#else
    if(argc!=2 && argc!=3) return 2;
#endif
    FILE *f=std::fopen(argv[1],"rb");
    if(!f || std::fseek(f,0,SEEK_END)) return 2;
    auto end=std::ftell(f);
    if(end<0 || end>64*1024*1024 || std::fseek(f,0,SEEK_SET)) return 2;
    std::vector<unsigned char> b(static_cast<std::size_t>(end));
    if(std::fread(b.data(),1,b.size(),f)!=b.size() || std::fclose(f)) return 2;
    std::uint64_t sum=0;
#ifdef COUNT_BYTES
    for(auto c:b) sum+=(c==0);
#else
    if(b.size()%4) return 2;
    for(std::size_t i=0;i<b.size();i+=4) {
        auto y=static_cast<unsigned char>((77u*b[i]+150u*b[i+1]+29u*b[i+2]+128)/256);
        b[i]=b[i+1]=b[i+2]=y; sum+=y;
    }
    if(argc==3) {
        FILE *o=std::fopen(argv[2],"wb");
        if(!o || std::fwrite(b.data(),1,b.size(),o)!=b.size() || std::fclose(o)) return 2;
    }
#endif
    std::printf("%llu\n",static_cast<unsigned long long>(sum));
}
