// Identical bounded terrain and face rules. 0 = serial loop; 1..64 = scoped map.
use std::{env,fs,hint::black_box,thread};
fn lattice(x:i64,z:i64,seed:i64)->i64 {
    let v=(x*127+z*311+seed*17)%65521;(v*v*59+v*31+7)%251
}
fn height(x:i64,z:i64,seed:i64)->i64 {
    let (gx,gz,tx,tz)=(x/8,z/8,x%8,z%8);
    let a=lattice(gx,gz,seed)*(8-tx)+lattice(gx+1,gz,seed)*tx;
    let b=lattice(gx,gz+1,seed)*(8-tx)+lattice(gx+1,gz+1,seed)*tx;
    3+((a*(8-tz)+b*tz)/64)*23/251
}
fn cell(i:i64,seed:i64)->i64 {
    let (c,l)=(i/4096,i%4096);
    let (x,y,z)=(32+c%8*16+l%16,c/8%2*16+l/16%16,32+c/16*16+l/256);
    let h=height(x,z,seed);if y>h{return 0}
    let mut b=64;
    if y>height(x-1,z,seed){b+=1} if y>height(x+1,z,seed){b+=2}
    if y==0{b+=4} if y==h{b+=8}
    if y>height(x,z-1,seed){b+=16} if y>height(x,z+1,seed){b+=32} b
}
fn fill(dst:&mut[i64],start:usize,seed:i64){
    for (j,v) in dst.iter_mut().enumerate(){*v=cell((start+j) as i64,seed);}
}
fn scoped(dst:&mut[i64],seed:i64,w:usize){
    let n=dst.len();let workers=n.min(w);if workers<=1{fill(dst,0,seed);return}
    let(q,rem)=(n/workers,n%workers);
    thread::scope(|s|{
        let mut tail=dst;let mut start=0;
        for j in 0..workers-1 {
            let len=q+usize::from(j<rem);
            let (part,rest)=tail.split_at_mut(len);tail=rest;
            s.spawn(move || fill(part,start,seed));
            start+=len;
        }
        fill(tail,start,seed);
    });
}
fn run()->Option<()> {
    let a:Vec<_>=env::args_os().collect();if !(2..=3).contains(&a.len()){return None}
    let data=fs::read(&a[1]).ok()?;if data.len()!=32{return None}
    let mut k=data.chunks_exact(8).map(|b|i64::from_le_bytes(b.try_into().unwrap()));
    let(n,seed,w,reps)=(k.next()?,k.next()?,k.next()?,k.next()?);
    if !(1..=8388608).contains(&n)||!(0..=1000000).contains(&seed)||!(0..=64).contains(&w)||!(1..=256).contains(&reps){return None}
    let mut out=vec![0;n as usize];let mut seen=0i64;
    for r in 0..reps{
        if w==0{fill(&mut out,0,seed+r)}else{scoped(&mut out,seed+r,w as usize)}
        black_box(&out);
        seen=seen.wrapping_mul(31).wrapping_add(out[(r%n) as usize]);
    }
    let hash=out.iter().fold(0i64,|a,&x|a.wrapping_mul(31).wrapping_add(x));
    println!("{seen}\n{hash}");
    if a.len()==3{let mut bytes=Vec::with_capacity(out.len()*8);for x in out{bytes.extend(x.to_le_bytes())}fs::write(&a[2],bytes).ok()?;}
    Some(())
}
fn main(){if run().is_none(){std::process::exit(2)}}
