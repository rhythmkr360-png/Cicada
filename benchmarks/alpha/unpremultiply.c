/* Exact integer conversion of valid premultiplied RGBA8; see bench_alpha.py. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>

int main(int argc, char **argv) {
    if (argc != 2 && argc != 3) return 2;
    FILE *in = fopen(argv[1], "rb");
    if (!in) return 2;
    if (fseek(in, 0, SEEK_END)) { fclose(in); return 2; }
    long end = ftell(in);
    if (end < 0 || end > 64L * 1024 * 1024 || end % 4 || fseek(in, 0, SEEK_SET)) {
        fclose(in); return 2;
    }
    size_t len = (size_t)end;
    uint8_t *bytes = malloc(len ? len : 1);
    if (!bytes) { fclose(in); return 2; }
    size_t read_n = fread(bytes, 1, len, in);
    int in_error = fclose(in);
    if (read_n != len || in_error) { free(bytes); return 2; }
    uint64_t total = 0;
    for (size_t i = 0; i < len; i += 4) {
        uint32_t a = bytes[i+3];
        if (!a) continue;
        uint32_t r = (bytes[i] * 255u + a / 2u) / a;
        uint32_t g = (bytes[i+1] * 255u + a / 2u) / a;
        uint32_t b = (bytes[i+2] * 255u + a / 2u) / a;
        if (r > 255 || g > 255 || b > 255) { free(bytes); return 70; }
        bytes[i] = (uint8_t)r; bytes[i+1] = (uint8_t)g; bytes[i+2] = (uint8_t)b;
        total += r + g + b;
    }
    if (argc == 3) {
        FILE *out = fopen(argv[2], "wb");
        if (!out) { free(bytes); return 2; }
        size_t written = fwrite(bytes, 1, len, out);
        int out_error = fclose(out);
        if (written != len || out_error) { free(bytes); return 2; }
    }
    free(bytes);
    return printf("%" PRIu64 "\n", total) < 0 ? 2 : 0;
}
