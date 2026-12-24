# Real input benchmarks

Native Niral and optimized Rust run the same algorithms against three public
inputs. The default Niral build and the experimental
`--prove-division-ranges` build are both reported. No compiler changes are
part of this benchmark.

| Workload | Niral `-O3` | Niral + proof | Rust `-O3` |
|---|---:|---:|---:|
| Monthly aggregation of 7,643 earthquake records | 3.89 ms | 3.93 ms | 2.69 ms |
| Grayscale conversion of a 960×538 satellite image | 2.86 ms | 2.65 ms | 2.42 ms |
| CPU rasterization of 94,722 triangles, 3 views at 960×600 | 48.86 ms | 47.17 ms | 34.19 ms |

These are medians from [36 interleaved rounds on logical CPU 8](results-primary.json).
A [36-round repeat on logical CPU 5](results-repeat.json) also had Rust first
on all three workloads: CSV **3.88 / 4.09 / 2.72 ms**, grayscale **2.98 / 2.67 /
2.65 ms**, and mesh **45.00 / 47.24 / 33.72 ms** (same column order). The
machines exposed the same AMD EPYC 9V74 processor model. The grayscale
gap with the experimental flag was small in the repeat. Differences are
not extrapolated to full rendering engines or language-wide performance.

## What was verified

- **CSV / data processing.** The original USGS CSV is read directly by each
  executable. It groups monthly record counts, M≥6 counts and summed
  magnitudes in exact hundredths. All **36 output numbers** match Python's
  `csv.DictReader` and `decimal.Decimal` oracle. This is a reader for a
  specific catalog shape, not a general CSV library: it uses the first five
  fields, takes one physical line per record, and does not parse unused
  quoted fields after the magnitude. Exercise fixtures include CRLF,
  a comma in a quoted place, EOF without a newline, and rejected precision.
- **Photo / grayscale preview.** NASA's JPEG is decoded and resized once
  before timing with Pillow 13.0.0. Both programs then convert the same
  packed RGBA bytes using `(77R + 150G + 29B + 128) // 256` and preserve
  alpha. All **516,480 pixels** match an independent Python calculation.
  The timed step does not include JPEG decoding or encoding.
- **3D / software render.** Khronos' Flight Helmet sample supplies the
  **55,392 vertices and 94,722 indexed triangles**. A small input converter
  loads this sample's untransformed geometry and packs it before timing.
  The existing Niral/Rust rasterizers then project, clip, depth-test and
  draw with flat material colors, not the asset's textures, transparency
  or lighting. **1,728,000 color/depth samples** match Rust exactly,
  and both implementations independently pass a hand-worked 4×4 oracle.
  This is a CPU render kernel, not a full glTF renderer.

Samples include process startup, reading the same input, native computation
and a checksum. Builds, asset preparation and serialization of full output
files are not timed. Full outputs are checked before any timing; checksums
are rechecked every round. The fast alpha conversion measured earlier is a
different workload and does not predict these results.

## Reproduce

Use Linux x86-64 with glibc, Python with Pillow, and stable Rust with
`as_chunks_mut` support (tested with rustc 1.100.1). Download inputs:

```sh
mkdir -p /tmp/niral-real-input
d=/tmp/niral-real-input
curl -fLsS 'https://earthquake.usgs.gov/fdsnws/event/1/query?format=csv&starttime=2023-01-01&endtime=2024-01-01&minmagnitude=4.5&eventtype=earthquake&orderby=time-asc' -o "$d/usgs.csv"
curl -fLsS 'https://assets.science.nasa.gov/content/dam/science/cds/svs/a030000/a030600/a030614/blue_marble_modis_north_america_print.jpg' -o "$d/blue-marble.jpg"
assets=https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/ffb820137deee7f294941a40e090096d16856a19/Models/FlightHelmet/glTF
curl -fLsS "$assets/FlightHelmet.gltf" -o "$d/FlightHelmet.gltf"
curl -fLsS "$assets/FlightHelmet.bin" -o "$d/FlightHelmet.bin"
# Choose any idle logical CPU available to you:
taskset -c 0 python3 benchmarks/real-world/bench_real.py "$d" --runs 36 --output /tmp/niral-real-results
```

The output folder contains reports and locally generated grayscale, color and
depth previews. Source SHA-256 values are recorded in the JSON; the USGS
catalog may be revised upstream, so a later query can return a different hash
and match a different number of records. No source assets are redistributed
with these benchmarks.

Sources: [USGS Earthquake Catalog API](https://earthquake.usgs.gov/fdsnws/event/1/),
[NASA's Blue Marble 2002](https://science.nasa.gov/svs/blue-marble-2002/),
and [Khronos' Flight Helmet sample and credits](https://github.com/KhronosGroup/glTF-Sample-Assets/tree/main/Models/FlightHelmet).
