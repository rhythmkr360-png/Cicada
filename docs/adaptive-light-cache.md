# World-space adaptive lighting cache: reflective ball room

A source-level rendering experiment, **not a new compiler optimization**, using the reflective room's unchanged geometry, materials, four lights, ray traversal, and up to four bounces. The cache is built from **surface geometry and light positions**. It contains no camera-dependent pixels, final frame, reflected color, or specular result.

There are two parts: a native C17 prototype with adaptive diffuse and visibility caches, and a native Cicada consumer of the exact visibility map exported by the C builder.

## Why the cache is adaptive

Only the six flat room surfaces are cached; curved sphere hits still calculate their lighting directly. Every room face begins as a large patch. A static light's segment can pass through a sphere or miss it. Let \(\rho\) be the half-diagonal of a surface patch. The family of segments across the patch differs from the centre segment by at most \(\rho\) in world distance: the room normal is constant, the moving end is the surface point plus its fixed normal offset, and the light end is fixed (with that same normal offset).

The builder measures the distance from the centre segment to each sphere. If its entire patch has clearance outside the sphere radius plus the patch margin, visibility is proven clear. If the segment must pass inside the sphere and both ends stay outside by a sufficient margin, it is proven blocked. Ambiguous endpoint cases, shadow boundaries, and mixed regions subdivide recursively. Any remaining ambiguous light at the finest grid uses the original shadow ray test. Margins include a small padding for rounding and the original near-root threshold.

For approximate diffuse, the builder samples the four corners of smooth, fully proven patches, and checks edge midpoints and the centre against bilinear interpolation. It subdivides when the sampled absolute lighting residual exceeds 0.0015. This is a quality heuristic, not a formal bound on every point in a different scene. At runtime a fixed 64×64 grid per face points to its adaptive leaf in constant time.

Each potentially visible highlight still uses the actual ray/view direction and surface normal. The default approximate mode additionally skips only negligible specular contributions when a conservative cone of possible normalized light directions bounds the actual specular cosine below 0.82; otherwise it evaluates the full original specular calculation. No specular values are reused from a previous camera. This is an explicit approximation: at that cutoff the original 64th-power term contributes at most about 0.000032 per light before the remaining material/reflection weights in this scene. The **visibility-only** mode instead keeps all diffuse and specular calculations and original arithmetic order, using the cache to avoid only proven visibility tests.

The C prototype compares the four actual light positions to the cache key and rebuilds when those change; camera changes do not trigger rebuilds. The experiment validates this with six different camera positions and a 0.35 world-unit light shift. Scene geometry, materials, light intensities and sizes remain fixed in this prototype; any extension that changes them must include those values in its cache invalidation key.

## Actual C prototype measurements

Same C17 source and GCC flags for each mode: `-O3 -march=x86-64 -fno-fast-math -ffp-contract=off`. Twelve randomized paired process rounds per pinned CPU, two initial warmups. Each process renders six distinct camera views; warm time is the median of the five renders after the first. The frame buffer is written every frame, and every original ray and reflection is still traced. Cold time includes the first cache build plus first render (not process launch or output-file I/O).

Warm median time in milliseconds (lower is better):

| Resolution / CPU | Exact, no cache | Visibility-only cache | Cache + interpolated diffuse, all specular | Adaptive diffuse + negligible-spec cull |
|---|---:|---:|---:|---:|
| 320×200 / 5 | 18.38 | **16.89** | 17.19 | 17.14 |
| 320×200 / 8 | 18.53 | 17.04 | 17.30 | **17.01** |
| 640×400 / 5 | 73.84 | **65.89** | 68.03 | 65.12 |
| 640×400 / 8 | 72.05 | **65.53** | 66.80 | 65.38 |

The visibility-only column is **pixel-identical on every verified frame** and gives roughly 8–11% lower warm time; it also wins every measured pair versus no cache. At 640×400, approximate adaptive lighting uses roughly 9–12% less warm time, with every R/G/B channel at most one 8-bit level different. Cache construction takes approximately 3.7–4.1 ms. At 320×200 that makes the first frame slower overall; at 640×400 the saved render time exceeds construction in the measured median. The cache is more useful when reused across views or resolutions.

For the original 320×200 camera, 8,565 adaptive leaves include 6,218 smooth interpolated leaves and 2,019 uncertain leaves. The instrumented approximate renderer recorded 168,707 plane cache hits, 149,525 interpolated hits, 28,125 plane light decisions requiring an actual sphere shadow test, 646,703 proven or culled plane light decisions, and 235,026 negligible-specular culls. These are light decisions, not total ray counts; sphere surface lighting remains uncached. The C cache reserves 2.9 MB of arrays, with about 1.04 MB active patch data plus the grid.

## Visual verification

The original exact 320×200 render has SHA256 `0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87` and matches the previously audited reflective-room oracle. The verifier checks **24 pairs**: both resolutions, six cameras each, two light configurations. All pairs are byte-identical for visibility-only. For the approximate mode, maximum absolute channel error is 1/255 in every tested view; PSNR ranges 63.39–63.99 dB. On the original 640×400 camera, 19,926 of 256,000 pixels differ by at most one channel level; PSNR is 63.69 dB. No claim is made that every possible future geometry or illumination setting shares these error limits.

Relighting mid-animation causes exactly two C cache builds (initial plus changed lights) across six moving camera frames, instead of rebuilding per camera movement. The last frame is checked against a fresh exact render with the shifted lamps.

## Cicada implementation

The C builder can export a compact little-endian visibility map; the separate native Cicada program reads its **24,608-byte** grid via ordinary checked byte reads. This uses manual ownership because the input format is raw bytes; buffers are explicitly released. It has no interpolated diffuse or specular shortcut. Its dynamic lighting is evaluated from each real hit and view, and the cache only avoids or short-circuits proven shadow tests. The comparison also includes an uncached prepared-sphere-quadratic variant, because that math optimization may compete with caching.

The producer and consumer use the exact fixed room/light configuration. A changed light position must export a new map; the header records the x shift, and the consumer reconstructs those lamps. This is not a security/authenticity format; use the supplied exporter and corresponding scene. It is intentionally not a generalized baked-light system or serialized arbitrary geometry.

Map header: four 8-byte little-endian words: marker `20261225`, version `2`, grid dimension `64`, and binary64 lamp x shift. Then 6×64×64 one-byte records, row major: six planes ordered +x, -x, +y, -y, +z, -z. Each byte stores four two-bit light states (low to high, light 0 to 3): 0 = known off/blocked, 1 = known clear, 2 = uncertain/retest. All sphere and out-of-plane cache queries fall back to four uncertain states. No native compiler changes or unsafe pointers are required.

```sh
gcc -O3 -std=c17 -march=x86-64 -fno-fast-math -ffp-contract=off \
  benchmarks/adaptive-light-cache/export.c -lm -o /tmp/export-light-cache
/tmp/export-light-cache /tmp/light-cache.bin 0
python3 cicada.py build benchmarks/adaptive-light-cache/visibility.cicada \
  --ownership manual -O3 -o /tmp/cicada-light-room
/tmp/cicada-light-room /tmp/light-cache.bin 0 6
```

The final two arguments select starting camera and number of frames; the program prints one checksum per rendered frame. [Native verification receipt](../benchmarks/adaptive-light-cache/cicada-verification.json) covers all six 320×200 camera views at each of two light positions: 12 image pairs with independent standalone exact C, O3, O0, generated C backend and byte-identical native packed build.

### Native timings (separate from the C prototype)

Twenty randomized paired process rounds on each pinned CPU; six full camera frames per process. These are whole-process elapsed medians divided by six, including the small cache file load and checksum printing in all compared native programs. The C exporter runs separately when illumination changes.

| Native 320×200 | CPU 5 | CPU 8 |
|---|---:|---:|
| Direct shadow tests, no cache | 22.20 ms | 21.67 ms |
| Prepared quadratics, no cache | 21.13 ms | 20.79 ms |
| **Adaptive exact visibility map (native Cicada)** | **20.45 ms** | **19.88 ms** |

The native cache reduces elapsed time by roughly 8% against its direct-shadow counterpart, and 3–4% against the optimized prepared-quadratic counterpart. It keeps all rendered RGB components identical on the verified scene and views. This is a source-level Cicada lighting/visibility implementation using the C cache exporter, not a language speedup or direct compiler-on-C benchmark. The complete verification script records the exporter construction/write process and native file size separately.

## Reproduce images and performance

From the repository root (Linux x64, Python/Pillow, GCC):

```sh
python3 benchmarks/adaptive-light-cache/verify.py \
  --output /tmp/cache-verification.json --images /tmp/cache-images \
  --cpu 5 --cpu 8 --rounds 12
python3 benchmarks/adaptive-light-cache/verify_cicada.py \
  --output /tmp/cache-native-verification.json \
  --cpu 5 --cpu 8 --rounds 20
```

Use CPU IDs allowed on your machine; omit CPU options for image/result verification without timing. Generated files include original and adaptive PNG and raw RGB at both resolutions, a side-by-side preview using actual 640×400 renders, and a difference image amplified 255×. The amplified difference is diagnostic, not the appearance of the rendered room.

[C prototype summary and quality data](../benchmarks/adaptive-light-cache/verification.json) · [Raw paired timing data](../benchmarks/adaptive-light-cache/verification-raw.json) · [Native Cicada receipt](../benchmarks/adaptive-light-cache/cicada-verification.json).
