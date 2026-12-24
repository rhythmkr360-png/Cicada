#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>

static int64_t compute(int64_t count) {
    int64_t state = 1;
    while (count > 0) {
        state = (state * 1664525 + 1013904223) % 2147483647;
        count = count - 1;
    }
    return state;
}

int main(void) {
    printf("%" PRId64 "\n", compute(40000000));
    return 0;
}
