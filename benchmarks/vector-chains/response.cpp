// Fixed-order scalar specification of four independent time-varying filters.
#include <cstdio>
#ifndef STEPS
#define STEPS 900000
#endif
int main() {
    double p[4]={.12,-.37,.81,-.55};
    const double target[4]={-.88,.19,.43,.22}, bias[4]={.000013,-.000005,.000007,-.000002};
    for(int i=0;i<STEPS;i++){
        const double g=.00071+.00012*double(i%11);
        for(int k=0;k<4;k++) p[k]=(p[k]+(target[k]-p[k])*g)*.99998+bias[k];
#ifdef DIAG
        for(double v:p)std::printf("%.17g\n",v);
#endif
    }
    for(double v:p)std::printf("%.17g\n",v);
}
