#include <stdio.h>
#include <stdint.h>
static double compute(int64_t n) {
    double x = 0.0, y = 1.0;
    while (n > 0) { x += 0.25; y += 0.5; n--; }
    return x + y;
}
int main(void) { printf("%.17g\n", compute(40000000)); return 0; }
