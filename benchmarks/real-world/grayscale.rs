// In-place integer luma preview on packed RGBA8. Retain the alpha byte.
use std::{env, fs, process::ExitCode};
fn run() -> Result<(), ()> {
    let mut a = env::args_os().skip(1);
    let input = a.next().ok_or(())?;
    let output = a.next();
    if a.next().is_some() { return Err(()); }
    let mut pixels = fs::read(input).map_err(|_| ())?;
    if pixels.len() > 64 * 1024 * 1024 { return Err(()); }
    let (rgba, tail) = pixels.as_chunks_mut::<4>();
    if !tail.is_empty() { return Err(()); }
    let mut sum = 0_u64;
    for p in rgba {
        let l = (77 * u32::from(p[0]) + 150 * u32::from(p[1])
            + 29 * u32::from(p[2]) + 128) / 256;
        p[..3].fill(l as u8);
        sum += u64::from(l);
    }
    if let Some(path) = output { fs::write(path, &pixels).map_err(|_| ())?; }
    println!("{sum}");
    Ok(())
}
fn main() -> ExitCode { run().map_or(ExitCode::from(2), |()| ExitCode::SUCCESS) }
