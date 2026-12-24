// Same byte-image central differences as ../bound-inlining/gradient.nr.
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <vector>
static std::uint64_t le64(const unsigned char* b) {
    std::uint64_t value=0;
    for (int i=0;i<8;++i) value |= std::uint64_t(b[i])<<(8*i);
    return value;
}
int main(int argc,char** argv) {
    if (argc!=2 && argc!=3) return 2;
    auto* f=std::fopen(argv[1],"rb"); if(!f) return 2;
    unsigned char header[16];
    if(std::fread(header,1,16,f)!=16) return 2;
    auto w=le64(header),h=le64(header+8);
    if(w<3 || w>4096 || h<3 || h>4096) return 2;
    std::vector<unsigned char> src(w*h),out(w*h);
    if(std::fread(src.data(),1,src.size(),f)!=src.size() || std::fgetc(f)!=EOF) return 2;
    std::fclose(f);
    std::uint64_t sum=0;
    for(std::size_t y=1;y<h-1;++y) for(std::size_t x=1;x<w-1;++x) {
        auto i=y*w+x;
        int dx=int(src[i+1])-src[i-1],dy=int(src[i+w])-src[i-w];
        auto v=std::min(255,(dx*dx+dy*dy)/64);
        out[i]=static_cast<unsigned char>(v); sum+=v;
    }
    std::printf("%llu\n",static_cast<unsigned long long>(sum));
    if(argc==3) {
        auto* o=std::fopen(argv[2],"wb"); if(!o) return 2;
        if(std::fwrite(out.data(),1,out.size(),o)!=out.size() || std::fclose(o)) return 2;
    }
}
