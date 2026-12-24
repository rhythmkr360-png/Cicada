# Mesh bounding-box distribution and rejected optimization trials

The previous revision reduced repeated signed coverage comparisons. This
study measures which triangles contribute the candidate pixels, examines
alternative compiler and rasterizer strategies, and adds a larger
independent pixel oracle. No production compiler or renderer change is
shipped here: the alternatives did not meet the cross-workload performance
gate. The original renderer remains the reference.

## Distribution of actual work

Flight Helmet: 94,722 triangles over three views (284,166 face visits).
1,282 are degenerate, 51,429 have empty clipped bounds, 28,569 have exactly
one candidate center and 202,886 have multiple candidate centers. Among
single-candidate faces, 19,681 (68.9%) fail edge coverage. 680 face visits
have a bounding-box width of at least 32; these contain 1,556,539 candidate
pixels, 38.6% of all candidates. This is a count of candidate centers,
not visible or depth-winning fragments. Terrain contains no boxes of
width 32 or more in this fixture.

| Bounding width (pixels) | Helmet face visits | Candidate pixels |
|---|---:|---:|
| 1 | 85,049 | 223,997 |
| 2–3 | 92,859 | 713,406 |
| 4–7 | 46,861 | 854,898 |
| 8–15 | 4,977 | 357,852 |
| 16–31 | 1,029 | 325,752 |
| 32+ | 680 | 1,556,539 |

[Raw histogram](../benchmarks/real-world/mesh-coverage-histogram.json)
records fixture hashes, row counts and terrain distribution.

## Matched experiments (unmerged)

Each variant was checked against the same fixture output with every
timed checksum verified. Each percentage is the median paired
candidate/previous Niral elapsed time change. Negative = faster.
The trial runs used 24 rounds; the primary/repeat runs used 36.
Source changes were made in **both** Niral and Rust; compiler-only
changes use identical renderer source and one Rust binary.

| Candidate | Helmet | Terrain | Decision |
|---|---:|---:|---|
| Single-center early rejection / deferred depth | +0.21% | +0.38% | No gain |
| Also compute clipped bounds before winding | −0.40% | +2.24% | No gain |
| Boolean-guarded +/-1 updates | +2.13% | −1.99% | Mixed |
| Fuse signed index lower and upper bounds | +0.34% | +1.52% | No gain |
| Weight recurrence writes in register selection | −0.49% / −0.13% | −0.92% / −3.47% | Modest terrain result; broader regression checks needed |
| Wide-row clip (in rasterizer) | −4.39% / −0.81% | +7.46% / +3.76% | Regression |
| Wide-row clip (separate helper) | −5.00% / −2.47% | +3.42% / +2.03% | Tradeoff; keep off |

A wide row can be intersected with the three biased linear edge
inequalities to derive an inclusive horizontal range. If the starting
edge is negative but the ending edge is nonnegative, use the ceiling
of the crossing offset for the lower bound; if the signs are reversed,
use the floor for the upper bound. Endpoints with both signs negative
eliminate the row. Only surviving samples require depth checks, and
the depth recurrence starts at the clipped offset. The separate helper
reduces the perturbation to the ordinary rasterizer allocation, but the
remaining terrain regression is enough to reject it as the default.
The proof assumes the renderer's existing checked, bounded coordinates
and viewport dimensions. No unchecked accesses or altered depth/tie
rules are introduced.

[Experimental sources and raw timing receipts](../benchmarks/real-world/experiments/).
The experimental files are patches, not active compiler optimizations.
Apply only to a disposable checkout of d0eec0edb066e204b905e75a5cccfcb3d23ed15d.
Use the new driver documented below; the initial 24-round trials used
the earlier driver without the wide oracle. Later wide-row tests require
exact match on the new wide oracle as well.

## Additional verification

The benchmark now checks a second independent 96×40, three-view (11,520
packed samples) reference, including clipped large triangles, explicit
31/32/33-pixel box-width boundaries, shared edges and opposite winding.
The prior 4×4 and 16×13 fixtures remain. This exercises the large-row
path before timing any future optimization. It uses straightforward
sample-center edge tests without incremental raster stepping or span clipping.

```sh
# Obtain inputs as described in benchmarks/real-world/README.md.
python3 benchmarks/real-world/mesh_coverage_histogram.py /tmp/niral-real-input \
  --output /tmp/mesh-histogram.json
# Compare a disposable candidate with original d0eec0e code.
taskset -c 0 python3 benchmarks/real-world/bench_mesh.py /tmp/niral-real-input \
  --reference-root /path/to/reference --runs 36 --output /tmp/mesh-trial.json
```

Prioritize reducing per-fragment depth/offset computation and maintaining
small-box throughput simultaneously, rather than repeatedly reordering
triangle-level setup.
