// Same inverse smoothstep and unsigned-byte file interface as shadows.nr.
use std::{env,fs,io,ptr};
unsafe extern "C" { fn fflush(p:*mut std::ffi::c_void)->i32; }
fn mark(){unsafe{fflush(ptr::null_mut());}}
fn smooth(t:f64)->f64 { t*t*(3.0-2.0*t) }
fn main()->io::Result<()> {
    let a:Vec<_>=env::args_os().collect();
    if a.len()!=3{return Err(io::Error::other("input output required"));}
    let input=fs::read(&a[1])?; let mut out=vec![0u8;input.len()];
    mark();
    for (dst,&v) in out.iter_mut().zip(input.iter()){
        let t=(f64::from(v)+0.5)/256.0;
        *dst=(255.0*(1.0-smooth(t))) as u8;
    }
    std::hint::black_box(out.as_slice());mark();
    fs::write(&a[2],out)
}
