# Reflective white-room ray tracer

The [room example](../examples/gpu-reflective-room/scene.cicada) traces
two large metallic spheres inside an enclosed white room. It includes
rectangular emissive ceiling panels, four direct-light samples,
sphere shadow tests, polished floor tiles and four bounded reflection
bounces. The result is actual authored Cicada compute math, not a
generated background or a prerendered image. This is a small analytic
ray-traced scene, not unbiased path tracing.

```sh
python3 examples/gpu-reflective-room/render.py /tmp/cicada-room.ppm
# Explicitly test on software Vulkan when no suitable physical GPU is available.
python3 examples/gpu-reflective-room/render.py /tmp/cicada-room-software.ppm --allow-software
```

The default frame is 1600×1000. The presented image was downsampled to
1200×750 for a cleaner preview. Use `--width`, `--height`, `--precision`,
`--repeat` and `--device` to adjust the actual render.

The f32 compute shader generated the 1.6-million-pixel frame through
Mesa llvmpipe (software Vulkan, device type CPU), with PPM SHA-256
`8b2fbf907ed8f832240ab2c1def006e4455b81bea86306bb7716c0ed302494e6`.
Actual physical-GPU speed is not established by this run.

## Matched native Cicada vs C++

A separate [C++ reference](../benchmarks/reflective-room/room.cpp) executes
the same geometric intersections, lights, reflections, material values,
and display transfer in ordinary binary64 CPU code. The Cicada source is
compiled directly by Star Thought at O3; the C++ implementation uses
GCC 14.2 with `-O3 -fno-fast-math -ffp-contract=off`. Both 320×200 images
matched all 64,000 RGB pixels exactly before timing. Timing runs check
the same checksum on each invocation and include process startup plus
rendering/checksum, not compilation or image writing.

16 interleaved rounds per logical CPU, after three warm-up rounds:

| Logical CPU | Cicada native (ms, median) | C++ (ms, median) |
| --- | ---: | ---: |
| 5 | 29.869 | 21.868 |
| 8 | 29.565 | 21.853 |

C++ is about 1.36× faster in this particular single-core workload. Raw
o200k source counts were 2,447 for the complete native Cicada checksum
program (shader plus data/driver) and 1,774 for the complete C++ program
(including its optional pixel-output path). The authored C++ reference
uses a compact Vec3 structure and overloaded operations; Cicada's
shader expresses those operations with scalar components. The counts
are source measurements, not AI reasoning or billing. This is a
CPU-to-CPU comparison, not hardware-GPU throughput or overall language
performance.

```sh
python3 benchmarks/reflective-room/verify.py --verify-only
# When the host is idle, choose available CPU cores:
python3 benchmarks/reflective-room/verify.py --runs 16 --cpu 5 --cpu 8 --tokens
```

See the [raw benchmark receipt](../benchmarks/reflective-room/verification.json)
and [regression tests](../tests/test_reflective_room.py). The results
motivate first-class value-vector math and general register/SIMD
optimization, rather than a special-case room-rendering optimization.

## Value-vector follow-up

The [vector rewrite and matched comparison](reflective-room-vector.md)
reduces complete source from 2,447 to 1,920 o200k tokens while preserving
all pixels. It also compiles in both Vulkan shader precision profiles:
on the llvmpipe software adapter, the 1600×1000 f32 vector version
matched the scalar image byte-for-byte. The native C++ comparison and
hoisted scalar control are in the linked follow-up.
