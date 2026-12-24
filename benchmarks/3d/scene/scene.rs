//! Same single-threaded scene and ordered f64 arithmetic as scene.c and scene.nr.
//! rustc --edition=2021 -C opt-level=3 scene.rs; add --cfg nr_hw_sqrt for the hardware variant.
//! Run: scene WIDTH HEIGHT [pixels]. The final line is the signed rolling checksum.
use std::env;
use std::io::{self, Write};
use std::process::ExitCode;

#[derive(Clone, Copy)]
struct V(f64, f64, f64);
type Color = u32;

const MISS: f64 = 10000.0;
const LIGHT: V = V(-0.48, 0.8, -0.36);
const SPHERES: [(V, f64); 4] = [
    (V(-1.25, 0.86, 1.35), 0.86),
    (V(0.53, 1.0, 2.2), 1.0),
    (V(1.68, 0.56, 0.58), 0.56),
    (V(-0.25, 0.44, 3.68), 0.44),
];

impl V {
    #[inline]
    fn dot(self, b: V) -> f64 { self.0*b.0 + self.1*b.1 + self.2*b.2 }
    #[inline]
    fn sub(self, b: V) -> V { V(self.0-b.0, self.1-b.1, self.2-b.2) }
    #[inline]
    fn add_scaled(self, b: V, t: f64) -> V { V(self.0+b.0*t, self.1+b.1*t, self.2+b.2*t) }
}

#[inline]
fn root(x: f64) -> f64 {
    if x <= 0.0 { return 0.0; }
    #[cfg(nr_hw_sqrt)]
    { x.sqrt() }
    #[cfg(not(nr_hw_sqrt))]
    {
        let mut g = 1.0;
        while g*g < x { g *= 2.0; }
        while g*g > x*4.0 { g *= 0.5; }
        for _ in 0..7 { g = (g+x/g)*0.5; }
        g
    }
}

#[inline]
fn intersect(o: V, d: V, (center, r): (V, f64)) -> f64 {
    let offset = o.sub(center);
    let a = d.dot(d);
    let b = offset.dot(d);
    let c = offset.dot(offset)-r*r;
    let disc = b*b-a*c;
    if disc < 0.0 { return MISS; }
    let q = root(disc);
    let near = (-b-q)/a;
    if near > 0.0001 { return near; }
    let far = (-b+q)/a;
    if far > 0.0001 { far } else { MISS }
}

#[inline]
fn clamp01(x: f64) -> f64 { x.clamp(0.0, 1.0) }
#[inline]
fn pack(r: f64, g: f64, b: f64) -> Color {
    let channel = |v| (clamp01(v)*255.0+0.5) as Color;
    (channel(r)<<16) | (channel(g)<<8) | channel(b)
}
#[inline]
fn floori(x: f64) -> i64 {
    let n = x as i64;
    if (n as f64) > x { n-1 } else { n }
}
#[inline]
fn shadow(p: V) -> bool {
    intersect(p,LIGHT,SPHERES[0]) < MISS || intersect(p,LIGHT,SPHERES[1]) < MISS ||
    intersect(p,LIGHT,SPHERES[2]) < MISS || intersect(p,LIGHT,SPHERES[3]) < MISS
}

fn trace(o: V, d: V, depth: u8) -> Color {
    let mut closest = MISS;
    let mut id = 0;
    if d.1 < -0.0001 {
        let t = -o.1/d.1;
        if t > 0.0001 && t < closest { closest=t; id=1; }
    }
    // Ordered visits preserve the reference's strict tie rule.
    for (i, &sphere) in SPHERES.iter().enumerate() {
        let t = intersect(o, d, sphere);
        if t < closest { closest=t; id=i+2; }
    }
    let sky = clamp01(0.5+d.1*0.65);
    let background = V(0.27+0.32*sky,0.34+0.37*sky,0.45+0.36*sky);
    if id == 0 { return pack(background.0,background.1,background.2); }
    let p = o.add_scaled(d, closest);
    let (n, albedo, refl) = match id {
        1 => {
            let color = if (floori(p.0)+floori(p.2))%2 == 0 {
                V(0.68,0.72,0.76)
            } else { V(0.12,0.16,0.21) };
            (V(0.0,1.0,0.0),color,0.24)
        },
        2 => (V((p.0+1.25)/0.86,(p.1-0.86)/0.86,(p.2-1.35)/0.86),V(0.91,0.28,0.20),0.20),
        3 => (V(p.0-0.53,p.1-1.0,p.2-2.2),V(0.12,0.73,0.68),0.34),
        4 => (V((p.0-1.68)/0.56,(p.1-0.56)/0.56,(p.2-0.58)/0.56),V(0.98,0.65,0.19),0.25),
        _ => (V((p.0+0.25)/0.44,(p.1-0.44)/0.44,(p.2-3.68)/0.44),V(0.24,0.35,0.88),0.25),
    };
    let surface = p.add_scaled(n,0.001);
    let mut diffuse = clamp01(n.dot(LIGHT));
    if diffuse > 0.0 && shadow(surface) { diffuse *= 0.13; }
    let lit = 0.19+0.81*diffuse;
    let dot = 2.0*d.dot(n);
    let reflected = V(d.0-dot*n.0,d.1-dot*n.1,d.2-dot*n.2);
    let mut spec = 0.0;
    if diffuse > 0.02 {
        spec = clamp01(reflected.dot(LIGHT)/root(d.dot(d)));
        for _ in 0..5 { spec *= spec; }
        spec *= 0.42;
    }
    let mut r = albedo.0*lit+spec;
    let mut g = albedo.1*lit+spec;
    let mut b = albedo.2*lit+spec;
    if depth != 0 {
        let other = trace(surface,reflected,depth-1);
        r=r*(1.0-refl)+f64::from(other>>16)/255.0*refl;
        g=g*(1.0-refl)+f64::from((other>>8)&255)/255.0*refl;
        b=b*(1.0-refl)+f64::from(other&255)/255.0*refl;
    }
    let fog = clamp01(closest/(closest+28.0))*0.36;
    pack(r*(1.0-fog)+background.0*fog,
         g*(1.0-fog)+background.1*fog,
         b*(1.0-fog)+background.2*fog)
}

#[inline]
fn sample(x: f64, y: f64, w: f64, h: f64) -> Color {
    let u = (x-w*0.5)/(h*0.5)*0.48;
    let v = (h*0.5-y)/(h*0.5)*0.48-0.11;
    trace(V(0.0,1.45,-4.0),V(u,v,1.0),1)
}

#[inline]
fn pixel(x: u32, y: u32, w: u32, h: u32) -> Color {
    let (x,y,w,h) = (f64::from(x),f64::from(y),f64::from(w),f64::from(h));
    let a=sample(x+0.25,y+0.25,w,h);
    let b=sample(x+0.75,y+0.25,w,h);
    let c=sample(x+0.25,y+0.75,w,h);
    let d=sample(x+0.75,y+0.75,w,h);
    let average = |shift:u32| (((a>>shift)&255)+((b>>shift)&255)+((c>>shift)&255)+((d>>shift)&255)+2)/4;
    (average(16)<<16) | (average(8)<<8) | average(0)
}

fn render<const EMIT: bool>(w: u32, h: u32, out: &mut impl Write) -> io::Result<()> {
    let mut hash = 0i64;
    for y in 0..h {
        for x in 0..w {
            let p = pixel(x,y,w,h);
            hash = hash.wrapping_mul(31).wrapping_add(i64::from(p));
            if EMIT { writeln!(out, "{}", p)?; }
        }
    }
    writeln!(out, "{}", hash)
}

fn main() -> ExitCode {
    let mut args = env::args().skip(1);
    let parse = |s: Option<String>, fallback: u32| {
        match s {Some(s)=>s.parse::<u32>().ok(),None=>Some(fallback)}
    };
    let w = parse(args.next(),640);
    let h = parse(args.next(),360);
    let emit = matches!(args.next().as_deref(),Some("pixels"));
    let sizes = match (w,h) {
        (Some(w @ 1..=4096),Some(h @ 1..=4096)) => Some((w,h)),
        _=>None,
    };
    let (w,h) = match sizes { Some(v)=>v, None=>return ExitCode::from(2) };
    let mut out = io::BufWriter::new(io::stdout().lock());
    let result = if emit {render::<true>(w,h,&mut out)} else {render::<false>(w,h,&mut out)};
    if result.and_then(|()| out.flush()).is_err() {ExitCode::FAILURE} else {ExitCode::SUCCESS}
}
