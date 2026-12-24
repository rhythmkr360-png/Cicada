use std::{env,fs,io,ptr};
unsafe extern "C"{fn fflush(p:*mut std::ffi::c_void)->i32;}
fn mark(){unsafe{fflush(ptr::null_mut());}}
fn main()->io::Result<()>{
 let args:Vec<_>=env::args_os().collect();if args.len()!=3{return Err(io::Error::other("arguments"));}
 let b=fs::read(&args[1])?;if b.len()<16{return Err(io::Error::other("header"));}
 let w=i64::from_le_bytes(b[..8].try_into().unwrap());let h=i64::from_le_bytes(b[8..16].try_into().unwrap());
 if !(2..=1024).contains(&w)||!(1..=2048).contains(&h)||b.len()!=16+(3*w*h) as usize{return Err(io::Error::other("dimensions"));}
 let(w,h)=(w as usize,h as usize);let mut out=vec![0i64;2*(w-1)*h];mark();
 for y in 0..h{for x in 0..w-1{
  let i=16+3*(y*w+x);let r=b[i]as f64;let r1=b[i+3]as f64;let blue=b[i+2]as f64;let b1=b[i+5]as f64;
  let(mut a,mut c)=(r-160.,96.-blue);let(da,dc)=((r1-r)/32.,(blue-b1)/32.);let(mut u,mut v)=(0i64,0i64);
  for _ in 0..32{if a>0.{u+=(a*8.)as i64;}if c>0.{v+=(c*4.)as i64;}a+=da;c+=dc;}
  let k=2*(y*(w-1)+x);out[k]=u;out[k+1]=v;
 }}std::hint::black_box(&out);mark();let bytes:Vec<u8>=out.into_iter().flat_map(i64::to_le_bytes).collect();fs::write(&args[2],bytes)
}
