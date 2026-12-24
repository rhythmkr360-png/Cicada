use std::{env, fs, process::ExitCode};
fn run() -> Result<(), ()> {
    let mut args=env::args_os().skip(1);
    let name=args.next().ok_or(())?;
    if args.next().is_some() { return Err(()); }
    let bytes=fs::read(name).map_err(|_| ())?;
    if bytes.len()>64*1024*1024 { return Err(()); }
    let n=bytes.iter().filter(|&&v| v==0).count();
    println!("{n}");
    Ok(())
}
fn main() -> ExitCode {run().map_or(ExitCode::from(2),|()|ExitCode::SUCCESS)}
