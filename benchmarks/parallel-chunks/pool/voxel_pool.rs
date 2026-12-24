// Reference: std::thread scoped lifetimes + bounded channels. Each long-lived
// helper exclusively borrows one disjoint chunk of the single output array.
// This benchmark fixes the destination and worker count for a process.
use std::{env,fs,hint::black_box,sync::mpsc::sync_channel,thread};
#[allow(dead_code)]
mod terrain {
    include!("../chunks.rs");
    pub fn fill_part(dst:&mut[i64],start:usize,seed:i64){fill(dst,start,seed)}
    pub fn once(dst:&mut[i64],seed:i64,w:usize){scoped(dst,seed,w)}
}
use terrain::{fill_part,once};
extern "C" {fn fflush(stream:*mut std::ffi::c_void)->i32;}
fn stamp(){assert_eq!(unsafe{fflush(std::ptr::null_mut())},0);}
fn record(r:usize,n:usize,seen:&mut i64,v:i64,reps:usize){
    *seen=seen.wrapping_mul(31).wrapping_add(v);
    if r==0||r==1||r+1==reps {stamp();}
    debug_assert!(n>0);
}
fn scoped_all(dst:&mut[i64],seed:i64,w:usize,reps:usize)->i64{
    let mut seen=0i64;let n=dst.len();stamp();
    for r in 0..reps{
        once(dst,seed+r as i64,w);black_box(&*dst);
        record(r,n,&mut seen,dst[r%n],reps);
    }
    seen
}
// For larger uneven maps, match Niral's 16 tiles per participant. A Relaxed
// fetch-add provides distinct tile indices; channels provide the per-map
// barrier. Mutex guards express disjoint mutable cell access in safe Rust.
// Each tile is claimed once, so its mutex is not contended.
fn tiled(dst:&mut[i64],seed:i64,w:usize,reps:usize,mut seen:i64)->i64{
    use std::sync::{Mutex,atomic::{AtomicUsize,Ordering}};
    let n=dst.len();let grain=n.div_ceil(w*16);
    let parts=dst.chunks_mut(grain).map(Mutex::new).collect::<Vec<_>>();
    let next=AtomicUsize::new(0);
    let drain=|s:i64,k:usize| {
        let mut result=None;
        loop {let j=next.fetch_add(1,Ordering::Relaxed);if j>=parts.len(){break}
              let mut a=parts[j].lock().unwrap();let start=j*grain;
              fill_part(&mut a,start,s);black_box(&**a);
              if let Some(v)=k.checked_sub(start).and_then(|i|a.get(i)){result=Some(*v);}
        }
        result
    };
    thread::scope(|scope|{
        let mut channels=Vec::with_capacity(w-1);
        for _ in 0..w-1{
            let(send,recv)=sync_channel::<(i64,usize)>(1);let(reply,done)=sync_channel::<Option<i64>>(1);
            let work=&drain;scope.spawn(move||{while let Ok((s,k))=recv.recv(){reply.send(work(s,k)).unwrap();}});
            channels.push((send,done));
        }
        for r in 1..reps {
            let k=r%n;let s=seed+r as i64;next.store(0,Ordering::Relaxed);
            for(tx,_)in &channels{tx.send((s,k)).unwrap();}
            let mut sample=drain(s,k);
            for(_,rx)in &channels{if let Some(v)=rx.recv().unwrap(){assert!(sample.is_none());sample=Some(v);}}
            record(r,n,&mut seen,sample.unwrap(),reps);
        }
    });seen
}
fn pooled(dst:&mut[i64],seed:i64,w:usize,reps:usize)->i64{
    let n=dst.len();let w=w.min(n);if w<=1{return scoped_all(dst,seed,1,reps);}
    let mut seen=0i64;stamp();
    // Match Niral's single scoped first call then lazily establish the pool.
    once(dst,seed,w);black_box(&*dst);record(0,n,&mut seen,dst[0],reps);
    if n/w>=1024{return tiled(dst,seed,w,reps,seen);}
    thread::scope(|scope|{
        let mut channels=Vec::with_capacity(w-1);
        let mut start=0;let mut tail=dst;
        for j in 0..w-1 {
            let len=n/w+usize::from(j<n%w);
            let(part,rest)=tail.split_at_mut(len);tail=rest;
            let(send,recv)=sync_channel::<(i64,usize)>(1);let(reply,done)=sync_channel::<Option<i64>>(1);
            scope.spawn(move||{
                while let Ok((s,k))=recv.recv(){
                    fill_part(part,start,s);black_box(&*part);
                    reply.send(k.checked_sub(start).and_then(|j|part.get(j)).copied()).unwrap();
                }
            });
            channels.push((send,done));start+=len;
        }
        for r in 1..reps{
            let k=r%n;let s=seed+r as i64;
            for (tx,_) in &channels {tx.send((s,k)).unwrap();}
            fill_part(tail,start,s);black_box(&*tail);
            let mut sample=k.checked_sub(start).and_then(|j|tail.get(j)).copied();
            for (_,rx) in &channels {if let Some(v)=rx.recv().unwrap(){assert!(sample.is_none());sample=Some(v);}}
            record(r,n,&mut seen,sample.unwrap(),reps);
        }
        // Dropping all senders signals stop; scope joins every helper.
    });seen
}
fn main(){
    let a:Vec<_>=env::args_os().collect();assert!((3..=4).contains(&a.len()));
    let data=fs::read(&a[2]).unwrap();assert_eq!(data.len(),32);
    let mut k=data.chunks_exact(8).map(|b|i64::from_le_bytes(b.try_into().unwrap()));
    let(n,s,w,reps)=(k.next().unwrap(),k.next().unwrap(),k.next().unwrap(),k.next().unwrap());
    assert!((1..=8388608).contains(&n)&&(0..=1000000).contains(&s)&&(1..=64).contains(&w)&&(3..=256).contains(&reps));
    let mut out=vec![0;n as usize];
    let seen=if a[1]=="pool"{pooled(&mut out,s,w as usize,reps as usize)}else{assert_eq!(a[1],"scoped");scoped_all(&mut out,s,w as usize,reps as usize)};
    let hash=out.iter().fold(0i64,|a,&x|a.wrapping_mul(31).wrapping_add(x));
    println!("{seen}\n{hash}");
    if a.len()==4{let mut bytes=Vec::with_capacity(out.len()*8);for x in out{bytes.extend(x.to_le_bytes())}fs::write(&a[3],bytes).unwrap();}
}
