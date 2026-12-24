use std::{env,fs,io,ptr};
unsafe extern "C"{fn fflush(p:*mut std::ffi::c_void)->i32;}
fn mark(){unsafe{fflush(ptr::null_mut());}}
fn main()->io::Result<()>{
 let args:Vec<_>=env::args_os().collect();if args.len()!=3{return Err(io::Error::other("input and output required"));}
 let b=fs::read(&args[1])?;if b.len()<16{return Err(io::Error::other("header"));}
 let w=i64::from_le_bytes(b[0..8].try_into().unwrap());let h=i64::from_le_bytes(b[8..16].try_into().unwrap());
 if !(3..=1024).contains(&w)||!(1..=2048).contains(&h)||b.len()!=16+(w*h) as usize{return Err(io::Error::other("dimensions"));}
 let (w,h)=(w as usize,h as usize);let spans=(w-1)/2;let mut out=vec![0u8;spans*h*32];mark();
 for y in 0..h{for k in 0..spans{
  let i=16+y*w+2*k;let(a,d,c)=(b[i] as f64,b[i+1] as f64,b[i+2] as f64);
  let slice=&mut out[(y*spans+k)*32..(y*spans+k+1)*32];
  for(j,dst)in slice.iter_mut().enumerate(){let t=j as f64/32.;let u=1.-t;let v=u*u*a+(2.*u*t)*d+t*t*c;*dst=v as i64 as u8;}
 }}
 std::hint::black_box(&out);mark();fs::write(&args[2],out)
}
