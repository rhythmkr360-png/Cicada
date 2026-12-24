// Two moments of each 32-pixel horizontal window, same scalar formula.
use std::{env,fs,io,ptr};
unsafe extern "C"{fn fflush(p:*mut std::ffi::c_void)->i32;}
fn marker(){unsafe{fflush(ptr::null_mut());}}
fn main()->io::Result<()> {
 let args:Vec<_>=env::args_os().collect();
 if args.len()!=3{return Err(io::Error::other("input and output required"));}
 let raw=fs::read(&args[1])?;
 if raw.len()<16{return Err(io::Error::other("bad header"));}
 let w=i64::from_le_bytes(raw[..8].try_into().unwrap());let h=i64::from_le_bytes(raw[8..16].try_into().unwrap());
 if !(32..=4096).contains(&w)||!(1..=4096).contains(&h)||raw.len()!=16+(w*h) as usize{return Err(io::Error::other("dimensions"));}
 let(w,h)=(w as usize,h as usize);let mut out=vec![0i64;2*(w-31)*h];marker();
 for y in 0..h{for x in 0..w-31{
  let(mut a,mut b)=(0.,0.);
  let window=&raw[16+y*w+x..16+y*w+x+32];
  for (j,&pixel) in window.iter().enumerate(){
   let u=(2*j as i32-31) as f64/32.;let wt=1.-u*u;
   a+=f64::from(pixel)*wt;b+=f64::from(pixel)*(u*wt);
  }
  let k=(y*(w-31)+x)*2;out[k]=(a*1024.) as i64;out[k+1]=(b*32768.) as i64;
 }}
 std::hint::black_box(out.as_slice());marker();
 let bytes:Vec<u8>=out.into_iter().flat_map(i64::to_le_bytes).collect();fs::write(&args[2],bytes)
}
