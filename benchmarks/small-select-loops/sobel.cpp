// Matched 3x3 Sobel kernel; byte-identical grayscale input and output.
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

int main(int argc,char** argv) {
    constexpr int w=640,h=360;
    if (argc<2) return 1;
    auto f=std::fopen(argv[1],"rb");
    if (!f) return 1;
    std::vector<unsigned char> data(w*h),out((w-2)*(h-2));
    if (std::fread(data.data(),1,data.size(),f)!=data.size() ||
        std::fgetc(f)!=EOF) return 1;
    std::fclose(f);
    std::int64_t total=0;
    for (int y=1;y<h-1;++y) for (int x=1;x<w-1;++x) {
        std::int64_t gx=0,gy=0;
        for (int tap=0;tap<9;++tap) {
            int dx=tap%3-1,dy=tap/3-1;
            int wx=dx,wy=dy;
            if (dy==0) wx=2*dx;
            if (dx==0) wy=2*dy;
            int v=data[(y+dy)*w+x+dx];
            gx+=wx*v; gy+=wy*v;
        }
        auto mag=std::min<std::int64_t>(255,std::abs(gx)+std::abs(gy));
        out[(y-1)*(w-2)+x-1]=static_cast<unsigned char>(mag);
        total+=mag;
    }
    if (argc>2) {
        f=std::fopen(argv[2],"wb");
        if (!f || std::fwrite(out.data(),1,out.size(),f)!=out.size()) return 1;
        if (std::fclose(f)) return 1;
    }
    std::printf("%lld\n",static_cast<long long>(total));
}
