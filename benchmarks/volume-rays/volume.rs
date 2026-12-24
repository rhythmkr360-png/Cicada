// Same resident u32 image and camera/density sampling as volume.nr.
use std::{env,fs,io,ptr};
unsafe extern "C"{fn fflush(p:*mut std::ffi::c_void)->i32;}
fn marker(){unsafe{fflush(ptr::null_mut());}}
const W:usize=256;const H:usize=144;
fn norm(a:f64,b:f64,c:f64)->f64{a*a+b*b+c*c}
fn tone(v:i32)->u32{v.clamp(0,255) as u32}
fn pixel(i:usize,grain:u32,seed:i64)->u32{
    let sx=((i%W) as i32-128) as f64/64.0;let sy=((i/W%H) as i32-72) as f64/64.0;let shift=(seed%17) as f64/32.0;
    let(mut warm,mut cool)=(0,0);
    for j in 0..48{
        let z=(j-24) as f64/16.0;let x=sx+z*0.125;let y=sy-z*0.0625;
        let a=0.765625-norm(x-0.375-shift,y+0.125,z+0.125);
        let b=0.5625-norm((x+0.625+shift)*0.75,(y-0.25)*1.25,z-0.25);
        if a>0.0{warm+=(a*16.0) as i32;}
        if b>0.0{cool+=(b*32.0) as i32;}
    }
    let k=(grain%5) as i32;
    0xff000000 | tone(10+k+warm+cool/8) | (tone(14+k+warm/2+cool/2)<<8) | (tone(25+k+warm/7+cool*2)<<16)
}
fn main()->io::Result<()>{
    let a:Vec<_>=env::args_os().collect();if a.len()!=4{return Err(io::Error::other("input config output"));}
    let raw=fs::read(&a[1])?;let cfg=fs::read(&a[2])?;
    if raw.len()!=W*H*4||cfg.len()<16||cfg.len()>65*8||cfg.len()%8!=0{return Err(io::Error::other("size"));}
    let cfg:Vec<i64>=cfg.chunks_exact(8).map(|b|i64::from_le_bytes(b.try_into().unwrap())).collect();
    if cfg[0]!=1{return Err(io::Error::other("single-core reference"));}
    let input:Vec<u32>=raw.chunks_exact(4).map(|b|u32::from_le_bytes(b.try_into().unwrap())).collect();
    let mut out=vec![0u32;W*H];
    marker();for &seed in &cfg[1..]{
        for (i,(dst,&src)) in out.iter_mut().zip(input.iter()).enumerate(){*dst=pixel(i,src,seed);}
        std::hint::black_box(&out[..]);marker();
    }
    let bytes:Vec<u8>=out.into_iter().flat_map(|v|v.to_le_bytes()).collect();fs::write(&a[3],bytes)
}
