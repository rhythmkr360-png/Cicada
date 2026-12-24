// No SIMD intrinsics. The inert fflush calls are only benchmark timestamps.
use std::{env,fs,ffi::c_void};
extern "C" { fn fflush(stream: *mut c_void) -> i32; }
fn marker(){ unsafe { fflush(std::ptr::null_mut()); } }
fn d(b:&[u8])->f64 { f64::from_le_bytes(b.try_into().unwrap()) }
fn main() {
    let arg:Vec<_>=env::args_os().collect();
    let mut a=fs::read(&arg[1]).unwrap(); let cfg=fs::read(&arg[2]).unwrap(); let x=d(&cfg[..8]);
    #[cfg(uv)] let y=d(&cfg[8..16]);
    #[cfg(uv)] assert_eq!(a.len()%16,0);
    #[cfg(not(uv))] assert_eq!(a.len()%8,0);
    marker();
    #[cfg(uv)]
    for p in a.chunks_exact_mut(16) {
        let u=d(&p[..8]);let v=d(&p[8..]);
        p[..8].copy_from_slice(&(u*0.375-v*0.125+x).to_le_bytes());
        p[8..].copy_from_slice(&(u*0.125+v*0.375+y).to_le_bytes());
    }
    #[cfg(not(uv))] {
        let gain=1.0+x;
        for p in a.chunks_exact_mut(8) {
            let v=d(p);p.copy_from_slice(&((v*gain)/(v+x)).to_le_bytes());
        }
    }
    marker();fs::write(&arg[3],&a).unwrap();
}
