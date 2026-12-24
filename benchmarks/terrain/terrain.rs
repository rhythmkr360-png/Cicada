// Indexed, single-threaded terrain rasterizer. See README.md for the shared
// fixed-point camera, i64 file format, coverage rule and depth convention.
use std::{env, fs, io::{self, BufWriter, Write}, path::Path};

const MAGIC: i64 = 0x54455252;
const RGB_RANGE: i64 = 1 << 24;

type Vertex = [i64; 3];
type Triangle = [i64; 4]; // three indices plus RGB24 face color
type Camera = [i64; 2];   // cosine and sine in Q8

fn word(data: &[u8], ix: usize) -> i64 {
    i64::from_le_bytes(data[ix * 8..ix * 8 + 8].try_into().unwrap())
}

fn project([x, y, z]: Vertex, [cos, sin]: Camera, w: i64, h: i64) -> Vertex {
    let rx = (x * cos - z * sin) / 256;
    let rz = (x * sin + z * cos) / 256;
    [w * 8 + rx, h * 8 + rz * 3 / 5 - y, 65536 + 2 * rz - y]
}

fn edge([ax, ay, _]: Vertex, [bx, by, _]: Vertex, px: i64, py: i64) -> i64 {
    (bx - ax) * (py - ay) - (by - ay) * (px - ax)
}

fn top_left([ax, ay, _]: Vertex, [bx, by, _]: Vertex) -> bool {
    by < ay || (by == ay && bx > ax)
}

fn raster(out: &mut [i64], w: i64, h: i64, a: Vertex, mut b: Vertex, mut c: Vertex, color: i64) {
    let mut area = edge(a, b, c[0], c[1]);
    if area == 0 { return; }
    if area < 0 {
        std::mem::swap(&mut b, &mut c);
        area = -area;
    }
    let x0 = ((a[0].min(b[0]).min(c[0]) + 7) / 16).max(0);
    let y0 = ((a[1].min(b[1]).min(c[1]) + 7) / 16).max(0);
    let x1 = ((a[0].max(b[0]).max(c[0]) - 8) / 16).min(w - 1);
    let y1 = ((a[1].max(b[1]).max(c[1]) - 8) / 16).min(h - 1);
    if x0 > x1 || y0 > y1 { return; }
    let (tl0, tl1, tl2) = (top_left(b, c), top_left(c, a), top_left(a, b));
    let px = x0*16+8;
    let py = y0*16+8;
    let (dx0,dx1,dx2) = (c[0]-b[0], a[0]-c[0], b[0]-a[0]);
    let (dy0,dy1,dy2) = (b[1]-c[1], c[1]-a[1], a[1]-b[1]);
    let (mut r0,mut r1,mut r2) = (
        dx0*(py-b[1])+dy0*(px-b[0]), dx1*(py-c[1])+dy1*(px-c[0]), dx2*(py-a[1])+dy2*(px-a[0]));
    let mut depth_row = r0*a[2] + r1*b[2] + r2*c[2];
    r0 -= i64::from(!tl0); r1 -= i64::from(!tl1); r2 -= i64::from(!tl2);
    if x0 == x1 && y0 == y1 {
        if r0 >= 0 && r1 >= 0 && r2 >= 0 {
            let cell = &mut out[(y0*w+x0) as usize];
            if *cell == 0 || depth_row < (*cell / RGB_RANGE)*area {
                *cell = (depth_row/area) * RGB_RANGE + color;
            }
        }
        return;
    }
    let depth_x = (dy0*a[2]+dy1*b[2]+dy2*c[2])*16;
    let depth_y = (dx0*a[2]+dx1*b[2]+dx2*c[2])*16;
    let (x_step0,x_step1,x_step2) = (dy0*16,dy1*16,dy2*16);
    let (y_step0,y_step1,y_step2) = (dx0*16,dx1*16,dx2*16);
    for y in y0..=y1 {
        let row = &mut out[(y * w) as usize..((y + 1) * w) as usize];
        let (mut e0, mut e1, mut e2, mut dep) = (r0, r1, r2, depth_row);
        for cell in &mut row[x0 as usize..=x1 as usize] {
            if e0 >= 0 && e1 >= 0 && e2 >= 0 {
                if *cell == 0 || dep < (*cell / RGB_RANGE) * area {
                    let depth = dep / area;
                    *cell = depth * RGB_RANGE + color;
                }
            }
            e0 += x_step0; e1 += x_step1; e2 += x_step2; dep += depth_x;
        }
        r0 += y_step0; r1 += y_step1; r2 += y_step2; depth_row += depth_y;
    }
}

fn render(data: &[u8]) -> Option<Vec<i64>> {
    if data.len() < 48 || word(data, 0) != MAGIC { return None; }
    let (w, h, nv, nt, nc) = (word(data, 1), word(data, 2), word(data, 3), word(data, 4), word(data, 5));
    if !(1..=1024).contains(&w) || !(1..=1024).contains(&h)
        || !(3..=66049).contains(&nv) || !(1..=131072).contains(&nt) || !(1..=4).contains(&nc)
        || data.len() != (6 + 3 * nv + 4 * nt + 2 * nc) as usize * 8 { return None; }

    let mut projected = vec![[0, 0, 0]; nv as usize];
    let mut output = vec![0; (w * h * nc) as usize];
    let camera_offset = (6 + 3 * nv + 4 * nt) as usize;
    for (view, pixels) in output.chunks_exact_mut((w * h) as usize).enumerate() {
        let camera = [word(data, camera_offset + 2 * view), word(data, camera_offset + 2 * view + 1)];
        if camera.iter().any(|v| !(-256..=256).contains(v)) { return None; }
        for (i, p) in projected.iter_mut().enumerate() {
            let vi = 6 + 3 * i;
            let v = [word(data, vi), word(data, vi + 1), word(data, vi + 2)];
            if v.iter().any(|v| !(-8192..=8192).contains(v)) { return None; }
            *p = project(v, camera, w, h);
        }
        for tri in 0..nt as usize {
            let offset = 6 + 3 * nv as usize + tri * 4;
            let [a, b, c, color]: Triangle = [word(data, offset), word(data, offset + 1), word(data, offset + 2), word(data, offset + 3)];
            if [a,b,c].iter().any(|v| !(0..nv).contains(v)) || !(0..RGB_RANGE).contains(&color) { return None; }
            raster(pixels, w, h, projected[a as usize], projected[b as usize], projected[c as usize], color);
        }
    }
    Some(output)
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = env::args_os().collect();
    if args.len() != 2 && args.len() != 3 { return Err("terrain input.bin [pixels.bin]".into()); }
    let data = fs::read(&args[1])?;
    let output = render(&data).ok_or("invalid terrain input")?;
    let mut checksum = 0_i64;
    for value in &output { checksum = checksum.wrapping_mul(31).wrapping_add(*value); }
    if args.len() == 3 {
        let mut f = BufWriter::new(fs::File::create(Path::new(&args[2]))?);
        for sample in &output { f.write_all(&sample.to_le_bytes())?; }
        f.flush()?;
    }
    let mut stdout = io::stdout().lock();
    writeln!(stdout, "{checksum}")?;
    Ok(())
}

fn main() {
    if let Err(e) = run() {
        eprintln!("{e}");
        std::process::exit(2);
    }
}
