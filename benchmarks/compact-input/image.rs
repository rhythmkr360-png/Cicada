// The shared i64 formula consumes zero-extended little-endian RGBA8 directly.
use std::{env,fs,hint::black_box,sync::{Mutex,atomic::{AtomicUsize,Ordering},mpsc::sync_channel},thread};
type Word=[u8;4];
fn word(v:Word)->i64 {i64::from(u32::from_le_bytes(v))}
extern "C"{fn fflush(stream:*mut std::ffi::c_void)->i32;}
fn stamp(){assert_eq!(unsafe{fflush(std::ptr::null_mut())},0);}
fn pixel(_index:usize,p:i64,s:i64)->i64{
    let(r,g,b,a)=(p%256,p/256%256,p/65536%256,p/16777216%256);
    let y=(77*r+150*g+29*b+128)/256;let c=256-s;
    (r*c+y*s+128)/256+256*((g*c+y*s+128)/256)+65536*((b*c+y*s+128)/256)+16777216*a
}
fn fill(src:&[Word],out:&mut[Word],i:usize,s:i64){
    for(k,(v,z))in src.iter().zip(out.iter_mut()).enumerate(){*z=(pixel(i+k,word(*v),s) as u32).to_le_bytes();}
}
fn scoped(src:&[Word],out:&mut[Word],s:i64,w:usize){
    let n=out.len();if w<=1{fill(src,out,0,s);return}
    thread::scope(|scope|{
        let mut start=0;let mut tail=out;
        for j in 0..w-1{
            let len=n/w+usize::from(j<n%w);let(part,rest)=tail.split_at_mut(len);tail=rest;
            let inp=&src[start..start+len];scope.spawn(move||fill(inp,part,start,s));start+=len;
        }fill(&src[start..],tail,start,s);
    });
}
fn blend(r:usize)->i64{((r*61+31)%257)as i64}
fn sample(r:usize,n:usize)->usize{(r*5171+3)%n}
fn record(seen:&mut i64,r:usize,v:i64){*seen=seen.wrapping_mul(31).wrapping_add(v);if r<2{stamp();}}
fn runmaps(src:&[Word],out:&mut[Word],w:usize,reps:usize)->i64{
    let n=out.len();let mut seen=0i64;
    if w<=1{
        for r in 0..reps{fill(src,out,0,blend(r));black_box(&*out);record(&mut seen,r,word(out[sample(r,n)]));}
        stamp();return seen
    }
    let w=w.min(n);scoped(src,out,blend(0),w);black_box(&*out);record(&mut seen,0,word(out[sample(0,n)]));
    // Same tile shape as Niral on this large image; with small fixtures use
    // contiguous ranges, which can all run serially if there is just one cell.
    let dynamic=n/w>=1024;let grain=if dynamic{n.div_ceil(16*w)}else{n.div_ceil(w)};
    let parts:Vec<_>=out.chunks_mut(grain).map(Mutex::new).collect();let next=AtomicUsize::new(0);
    let work=|worker:usize,s:i64,k:usize|{
        let mut result=None;
        loop{
            let j=if dynamic{next.fetch_add(1,Ordering::Relaxed)}else{worker};if j>=parts.len(){break}
            let at=j*grain;let mut a=parts[j].lock().unwrap();let len=a.len();fill(&src[at..at+len],&mut a,at,s);black_box(&**a);
            if let Some(v)=k.checked_sub(at).and_then(|i|a.get(i)){result=Some(word(*v));}
            if !dynamic{break}
        }result
    };
    thread::scope(|scope|{
        let mut channels=Vec::with_capacity(w-1);
        for j in 0..w-1{
            let(send,recv)=sync_channel::<(i64,usize)>(1);let(reply,done)=sync_channel::<Option<i64>>(1);
            let f=&work;scope.spawn(move||{while let Ok((s,k))=recv.recv(){reply.send(f(j,s,k)).unwrap();}});channels.push((send,done));
        }
        for r in 1..reps{
            let s=blend(r);let k=sample(r,n);next.store(0,Ordering::Relaxed);
            for(tx,_)in &channels{tx.send((s,k)).unwrap();}
            let mut val=work(w-1,s,k);
            for(_,rx)in &channels{if let Some(v)=rx.recv().unwrap(){assert!(val.is_none());val=Some(v);}}
            record(&mut seen,r,val.unwrap());
        }
        stamp(); // Match Niral's completion point; Rust joins retained workers on scope exit.
    });seen
}
fn run()->Option<()>{
    let a:Vec<_>=env::args_os().collect();if !(3..=4).contains(&a.len()){return None}
    let bytes=fs::read(&a[1]).ok()?;let cfg=fs::read(&a[2]).ok()?;if cfg.len()!=24{return None}
    let mut k=cfg.chunks_exact(8).map(|x|i64::from_le_bytes(x.try_into().unwrap()));
    let(w,reps,layout)=(k.next()?,k.next()?,k.next()?);if !(0..=64).contains(&w)||!(3..=256).contains(&reps)||layout!=1{return None}
    let(input,tail)=bytes.as_chunks::<4>();if !tail.is_empty()||!(1..=16777216).contains(&input.len()){return None}
    let mut out=vec![[0u8;4];input.len()];stamp();stamp();
    let seen=runmaps(input,&mut out,w as usize,reps as usize);stamp();stamp();
    let total=out.iter().fold(0i64,|acc,b|acc.wrapping_add(word(*b)));
    println!("{seen}\n{total}");
    if a.len()==4{fs::write(&a[3],out.as_flattened()).ok()?;}Some(())
}
fn main(){if run().is_none(){std::process::exit(2);}}
