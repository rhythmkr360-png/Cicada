# Fused lighting math for the reflective ball room

The original reflective-room renderer and its exact adaptive-visibility cache remain available. This is an **explicit source-level mathematical alternative**, not an automatic compiler transformation. The same world-space visibility map, geometry, four lights, materials, camera movement and maximum four bounces remain; no screen-space or final-frame cache is used.

## Avoid normalizing a vector just to cancel its length

For a hit point \(p\), light point \(L\), unit surface normal \(n\), and the normalized incoming ray direction \(d\), set

\[
q=L-p,\quad s=q\cdot q,\quad \ell=\sqrt{s}.
\]

Original Lambert diffuse first forms \(l=q/\ell\) component by component, then computes the clamped cosine \(n\cdot l\). Instead compute

\[
\mathrm{Lambert}=\operatorname{clip}((n\cdot q)/\ell).
\]

This takes one scalar division rather than three component divisions. Only an **uncertain shadow ray**, where the adaptive visibility map cannot prove clear or blocked, needs the actual normalized light vector \(l\). Known blocked lights are skipped; known clear lights do not need the vector for visibility.

The original specular term uses the half-vector \(h=l-d\), normalizes it, clips its normal cosine, and raises the result to the 64th power. Define the unnormalized half-vector \(H=q-\ell d=\ell h\). The length scale cancels:

\[
\operatorname{clip}\left(\frac{n\cdot H}{|H|}\right)^{64}.
\]

For a positive numerator and nonzero denominator, square the cosine first, clip that squared value and take its 32nd power:

\[
\operatorname{clip}\left(\frac{(n\cdot H)^2}{H\cdot H}\right)^{32}.
\]

This avoids the second square root. It takes five repeated squares rather than six. With the normalized ray direction, use

\[
n\cdot H=(n\cdot q)-\ell(n\cdot d),\quad
H\cdot H=2\ell(\ell-q\cdot d).
\]

The normal/ray dot product is calculated once per bounce and reused by the four lights, sphere facing term, and reflection. If the expanded squared half-vector length approaches zero (relative threshold \(10^{-8}\) times the squared light distance), return to directly forming \(H\) and measuring it to avoid cancellation. The renderer also stops later reflection calculations after all three accumulated color channels have already saturated; remaining contributions are nonnegative in this fixed scene.

These formulas preserve the **real-number mathematics** for the stated normalized-direction geometry. They can round differently as binary64 operations, especially near cancellation, under non-default floating environments, or with arbitrary inputs. There is no claim that the intermediate binary64 registers or floating exception flags remain identical. The original exact visibility renderer remains the conservative mode. No reciprocal approximation, omitted reflection normalization, or threshold-based specular dropping is included in this version.

## Measured results

Same host (Intel Xeon Platinum 8573C), 12 randomized paired rounds on each pinned CPU, two process warmups. Every process traces six different cameras. Native `-O3 --ownership manual`; GCC `-O3 -std=c17 -march=x86-64 -fno-fast-math -ffp-contract=off`. The primary timing is median elapsed time per six-frame process divided by six (includes startup, cache file load, and checksum output). Both fused byte-map modes use the same exported map; C's timed fused byte-map and direct renderers only compute the checksum, like native. The older prepared-shadow C cache comparison is also shown in the receipt, but that earlier renderer writes every RGB component to memory and constructs its cache in the process.

| Resolution / pinned CPU | Prior native visibility cache | Fused native, no cache | Fused native, byte-map cache | Fused C, byte-map cache |
|---|---:|---:|---:|---:|
| 320×200 / 5 | 20.45 ms | 19.61 ms | **16.56 ms** | 14.62 ms |
| 320×200 / 8 | 19.72 ms | 19.48 ms | **16.14 ms** | 14.27 ms |
| 640×400 / 5 | 76.98 ms | 74.24 ms | **62.34 ms** | 55.34 ms |
| 640×400 / 8 | 75.77 ms | 72.51 ms | **61.16 ms** | 53.96 ms |

Native fused cached rendering uses **18–19.3% less elapsed time than the previous native cache renderer** and wins all 48 paired rounds. It renders the full 320×200 scene at roughly 60–62 frames/s, versus 49–51 previously. At 640×400 it achieves roughly 16.0–16.4 frames/s instead of 13.0–13.2. Matching optimized C with the same byte map and checksum-only output remains faster (native takes about 12.7–13.3% longer). This is **not** a claim of twice-C speed.

The matching fused C source without a cache takes 18.16/17.67 ms at 320×200 and 68.83/67.15 ms at 640×400, compared with its byte-map results above. The corresponding native no-cache variant still opens the same map file solely to read the shift header for fair timing; it retests shadow rays rather than caching visibility. Both native and C quality variants render full image files separately from these timings.

### What if the lights move?

The measured exporter process, including creating the map and writing its 24,608 bytes, took median 6.24–6.91 ms at 320×200 timing and 6.44–6.74 ms at 640×400. It is a separate process in this demonstration, so the cost is not included in native six-view prebuilt-map times. Geometry and camera remain independent of this map; changing a light configuration requires a new export.

Estimated native amortized frame time under different rebuild intervals, using the measured exporter and frame medians (not a separately timed continuously moving native light sequence):

| Resolution / pinned CPU | No cache | Every frame | Every 4 frames | Every 8 frames | Every 16 frames |
|---|---:|---:|---:|---:|---:|
| 320×200 / 5 | 19.61 | 23.46 | 18.28 | 17.42 | 16.99 |
| 320×200 / 8 | 19.48 | 22.37 | 17.70 | 16.92 | 16.53 |
| 640×400 / 5 | 74.24 | 69.08 | 64.03 | 63.19 | 62.77 |
| 640×400 / 8 | 72.51 | 67.60 | 62.77 | 61.96 | 61.56 |

These are measured-cost arithmetic estimates: warmed native byte-map time plus measured exporter time divided by frames per configuration. At 320×200, the cache breaks even after roughly 2–3 frames; if lights change every frame, no cache is preferable. At 640×400 its measured per-frame saving exceeds the export cost. An actual six-view **C** relight run rebuilds at the middle of the cycle, exactly two builds total (8.85 ms together in that run), and the last frame matches the exact shifted-light C oracle. No unmeasured native moving-light performance is claimed.

## Pixel verification and limitations

Across **24 image cases** (six camera positions, two lamp positions, 320×200 and 640×400), representing **3,840,000 pixels / 11,520,000 RGB components**, every component is identical to the original C oracle in all compared native and C renderers. The 320×200 original and shifted first-camera checks also pass native fused O0 and the generated C backend. Native source and packed builds are byte-identical. Six-camera checksum streams agree for all tested configurations; per-pixel comparisons establish image equality rather than relying on checksums.

In particular, the original 640×400 native image and the fused native image differ by **zero pixels**. RMSE is 0; no finite PSNR is needed for identical images. This is exact verified *rendered image* equality in the tested rooms and lighting positions, not a universal floating-point bit-equivalence promise.

Tests use an independent standalone C prior renderer with no visibility cache as the output oracle. The source variants are compiled/timed separately, and every RGB comparison uses the full image, not just a checksum. The explicit normalized-direction identity above is a mathematical choice made by the renderer author; Star Thought has not changed floating-point semantics or generated code for unrelated programs.

The earlier approximate diffuse-cache build and tiny-specular mode remain separate experiments in the repository. A new tiny-specular error-bound/quantization fallback trial was slower than the simpler fused formulas and was not adopted. Omitting unit-vector renormalization also remains rejected because it changes visible reference pixels.

## Reproduce the comparison

```sh
python3 benchmarks/unnormalized-lighting/verify.py \
  --output /tmp/fused-lighting.json --images /tmp/fused-lighting-images \
  --cpu 5 --cpu 8 --rounds 12
```

Choose CPU numbers valid for your machine, or omit them for verification only. This runs native Cicada and standalone C, produces original and optimized real 640×400 native PNG and RGB files as well as 320×200 versions, and creates a side-by-side comparison. Both languages' timed map-consuming variants read the same compact exported 24,608-byte visibility map.

To build a native renderer directly (Linux x64):

```sh
gcc -O3 -std=c17 -march=x86-64 -fno-fast-math -ffp-contract=off \
  benchmarks/adaptive-light-cache/export.c -lm -o /tmp/export-light-cache
/tmp/export-light-cache /tmp/light-cache.bin 0
python3 cicada.py build benchmarks/unnormalized-lighting/room.cicada \
  --ownership manual -O3 -o /tmp/cicada-fused-light-room
/tmp/cicada-fused-light-room /tmp/light-cache.bin 0 6
```

The last two numbers are starting camera and number of camera frames; every frame is traced independently. Changing the lamps requires rebuilding/exporting their map. Native outputs one checksum per frame; the verification command emits full RGB files and images.

[Reproducible receipt](../benchmarks/unnormalized-lighting/verification.json) · [raw timing data](../benchmarks/unnormalized-lighting/verification-raw.json) · [original adaptive-lighting documentation](adaptive-light-cache.md).
