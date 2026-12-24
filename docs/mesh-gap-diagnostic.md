# Where the CPU mesh gap remains

Follow-up to the [mesh rasterizer optimization](mesh-raster-shortcuts.md).
The shipped compiler and rasterizer are unchanged.

## Same-size no-fill control

Each Flight Helmet triangle was collapsed to its existing first vertex. The
vertex buffer, triangle count, input size, cameras and frame sizes are
unchanged. Both programs load the complete file, project all vertices,
validate indices, process each triangle and checksum the frames, but all
triangles have zero area and write no pixels. This keeps a substantial
amount of non-fill work while removing coverage traversal, depth tests and
pixel stores. Because the geometry and index locality differ, this is a
diagnostic control, not an isolated phase measurement or a time that should
be subtracted from the full run.

| Input / run | Niral | Rust |
|---|---:|---:|
| Original helmet, [primary](../benchmarks/real-world/mesh-diagnostic-primary.json) | 48.52 ms | 37.89 ms |
| No-fill control, [primary](../benchmarks/real-world/mesh-diagnostic-primary.json) | 13.45 ms | 9.59 ms |
| Original helmet, [repeat](../benchmarks/real-world/mesh-diagnostic-repeat.json) | 43.68 ms | 34.48 ms |
| No-fill control, [repeat](../benchmarks/real-world/mesh-diagnostic-repeat.json) | 14.17 ms | 9.89 ms |

Each row is the median of 36 interleaved samples on a single logical AMD EPYC
9V74 CPU. The repeat used a second logical CPU. The full color/depth outputs
match the prior renderer across both runs, and the degenerate control output
is independently verified to be all zero bytes. The 4×4 hand-worked fixture
is checked on both compilers before timing. Rust remains faster even without
drawing pixels: i64 buffer access, projection, per-triangle dispatch/setup and
whole-frame checksum are candidates to separate in a finer profile.

## Exact experiments not kept

- **Checked pixel address reuse.** A successful word read is enough to reuse
  its address for a subsequent matching write when there are no invalidating
  operations. The candidate matched the render but took roughly 3–8% more
  time than the current renderer on the tested helmet comparisons.
- **Shorter signed division by constants.** A sign-bias conditional move and
  arithmetic shift replace the absolute-value/sign-restore sequence. The
  first controlled helmet comparison was flat (about 1% slower paired).
- **Packed projected vertices.** A private 64-bit layout held two screen
  coordinates and depth, reducing 24 bytes to 8 per vertex without changing
  projected values. Fewer loads did not make up for unpacking and changed
  code generation in the tested helmet builds. Guard-proven nonnegative
  extraction still took about 5% more time in the paired run.

These experiments were not merged. The [phase-level follow-up](mesh-phase-profile.md) measures projection,
the triangle pass and checksumming separately.

```sh
# Flight Helmet download instructions are in benchmarks/real-world/README.md.
taskset -c 0 python3 benchmarks/real-world/diagnose_mesh.py /tmp/niral-real-input \
  --runs 36 --output /tmp/mesh-diagnostic.json
```
