// Reuse the strict, hand-tiled C++ arithmetic from the single-core comparison.
#define main historical_single_core_main
#include "../row-tiles/reference.cpp"
#undef main
extern "C" void reference_rows(const double* x,const double* w,double* y,size_t n){
  std::array<double,64> h;
  for(size_t q=0;q<n;q++){
    if constexpr(MATRIX)project<97,77,false,false>(x+q*97,w,nullptr,y+q*77);
    else{
      project<128,64,true,true>(x+q*128,w,w+8704,h.data());
      project<64,8,true,false>(h.data(),w+8192,w+8768,y+q*8);
    }
  }
}
