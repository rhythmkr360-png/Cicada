// Same byte-image central differences as ../bound-inlining/gradient.nr.
use std::{env,fs,process::ExitCode};
fn main() -> ExitCode {
    let args: Vec<_>=env::args_os().collect();
    if args.len()!=2 && args.len()!=3 {return ExitCode::from(2);}
    let Ok(data)=fs::read(&args[1]) else {return ExitCode::from(2);};
    if data.len()<16 {return ExitCode::from(2);}
    let w=u64::from_le_bytes(data[0..8].try_into().unwrap());
    let h=u64::from_le_bytes(data[8..16].try_into().unwrap());
    if !(3..=4096).contains(&w) || !(3..=4096).contains(&h) || 16+w*h!=data.len() as u64 {
        return ExitCode::from(2);
    }
    let (w,h)=(w as usize,h as usize);
    let src=&data[16..]; let mut out=vec![0u8;w*h]; let mut sum=0u64;
    for y in 1..h-1 { for x in 1..w-1 {
        let i=y*w+x;
        let dx=src[i+1] as i32-src[i-1] as i32;
        let dy=src[i+w] as i32-src[i-w] as i32;
        let v=((dx*dx+dy*dy)/64).min(255) as u8;
        out[i]=v;sum+=v as u64;
    }}
    println!("{sum}");
    if args.len()==3 && fs::write(&args[2],out).is_err() {return ExitCode::from(2);}
    ExitCode::SUCCESS
}
