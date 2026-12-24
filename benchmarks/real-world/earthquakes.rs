// Same physical-record USGS subset and exact fixed-point arithmetic as Niral.
use std::{env, fs, process::ExitCode};
fn delimiter(b: &[u8], mut i: usize, target: u8) -> Result<usize, ()> {
    while i < b.len() {
        let v = b[i];
        if v == target { return Ok(i); }
        if v == b'\n' { return Err(()); }
        i += 1;
    }
    if target == b'\n' { Ok(i) } else { Err(()) }
}
fn run() -> Result<(), ()> {
    let mut a = env::args_os().skip(1);
    let input = a.next().ok_or(())?;
    let output = a.next();
    if a.next().is_some() { return Err(()); }
    let b = fs::read(input).map_err(|_| ())?;
    if b.len() > 64 * 1024 * 1024 { return Err(()); }
    let mut pos = delimiter(&b, 0, b'\n')? + 1;
    let mut summary = [[0_i64; 3]; 12];
    let mut total = 0;
    while pos < b.len() {
        if pos + 8 >= b.len() { return Err(()); }
        let tens = b[pos+5].wrapping_sub(b'0');
        let ones = b[pos+6].wrapping_sub(b'0');
        if tens > 1 || ones > 9 { return Err(()); }
        let month = usize::from(tens * 10 + ones);
        if !(1..=12).contains(&month) { return Err(()); }
        let mut start = pos;
        for _ in 0..4 { start = delimiter(&b, start, b',')? + 1; }
        let end = delimiter(&b, start, b',')?;
        let (mut whole, mut mag, mut dot, mut decimal) = (0, 0, false, 0);
        for &c in &b[start..end] {
            if c == b'.' {
                if dot || whole == 0 { return Err(()); }
                dot = true;
            } else {
                if !c.is_ascii_digit() { return Err(()); }
                if dot { decimal += 1; if decimal > 2 { return Err(()); } }
                else { whole += 1; if whole > 2 { return Err(()); } }
                mag = mag * 10 + i64::from(c-b'0');
            }
        }
        if whole == 0 || (dot && decimal == 0) { return Err(()); }
        mag *= [100,10,1][decimal];
        let s = &mut summary[month-1];
        s[0] += 1;
        if mag >= 600 { s[1] += 1; }
        s[2] += mag;
        total += mag;
        pos = delimiter(&b, end+1, b'\n')? + 1;
    }
    if let Some(path) = output {
        let mut data = Vec::with_capacity(288);
        for value in summary.into_iter().flatten() { data.extend(value.to_le_bytes()); }
        fs::write(path, data).map_err(|_| ())?;
    }
    println!("{total}");
    Ok(())
}
fn main() -> ExitCode { run().map_or(ExitCode::from(2), |()| ExitCode::SUCCESS) }
