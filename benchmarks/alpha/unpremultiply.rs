// Exact integer conversion of valid premultiplied RGBA8; see bench_alpha.py.
use std::{env, fs, process::ExitCode};

fn convert() -> Result<(), u8> {
    let mut args = env::args_os().skip(1);
    let input = args.next().ok_or(2u8)?;
    let output = args.next();
    if args.next().is_some() {
        return Err(2);
    }
    let mut bytes = fs::read(input).map_err(|_| 2u8)?;
    if bytes.len() > 64 * 1024 * 1024 {
        return Err(2);
    }
    let (pixels, tail) = bytes.as_chunks_mut::<4>();
    if !tail.is_empty() {
        return Err(2);
    }
    let mut total = 0u64;
    for p in pixels {
        let a = u32::from(p[3]);
        if a == 0 {
            continue;
        }
        let r = (u32::from(p[0]) * 255 + a / 2) / a;
        let g = (u32::from(p[1]) * 255 + a / 2) / a;
        let b = (u32::from(p[2]) * 255 + a / 2) / a;
        p[0] = u8::try_from(r).map_err(|_| 70u8)?;
        p[1] = u8::try_from(g).map_err(|_| 70u8)?;
        p[2] = u8::try_from(b).map_err(|_| 70u8)?;
        total += u64::from(r + g + b);
    }
    if let Some(path) = output {
        fs::write(path, &bytes).map_err(|_| 2u8)?;
    }
    println!("{total}");
    Ok(())
}

fn main() -> ExitCode {
    convert().map_or_else(ExitCode::from, |()| ExitCode::SUCCESS)
}
