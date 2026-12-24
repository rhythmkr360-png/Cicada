// Strict Rust controls: same row/sample order and SGD step as the Niral model.
use std::{env,fs};
use std::io::{self,Write};
fn read(p:&str)->Vec<f64>{fs::read(p).unwrap().chunks_exact(8).map(|b|f64::from_le_bytes(b.try_into().unwrap())).collect()}
fn save(p:&str,x:&[f64]){let mut f=io::BufWriter::new(fs::File::create(p).unwrap());for v in x{f.write_all(&v.to_le_bytes()).unwrap();}}
extern "C" {fn fflush(x:*const std::ffi::c_void)->i32;}
#[inline] fn mark(e:usize){if e==3{unsafe{fflush(std::ptr::null());}}}
#[cfg(tiled)] const TILE:usize=8;
#[cfg(not(tiled))] const TILE:usize=1;
fn proj<const K:usize,const M:usize,const RELU:bool>(x:&[f64],w:&[f64],b:&[f64],y:&mut[f64]){
 let x:&[f64;K]=x.try_into().unwrap();let (w,_)=w.as_chunks::<K>();let b=&b[..M];let y=&mut y[..M];
 for j in (0..M).step_by(TILE){let mut a=[0.;TILE];a.copy_from_slice(&b[j..j+TILE]);let rows:&[[f64;K];TILE]=(&w[j..j+TILE]).try_into().unwrap();
 for k in 0..K{for r in 0..TILE{a[r]+=x[k]*rows[r][k];}}
 for r in 0..TILE{y[j+r]=if RELU && a[r]<0.{0.}else{a[r]};}}
}
#[inline(always)] fn add(a:&mut[f64],s:f64,b:&[f64]){assert_eq!(a.len(),b.len());for (t,&v) in a.iter_mut().zip(b){*t+=s*v;}}
fn main(){
 let a:Vec<_>=env::args().collect();assert_eq!(a.len(),8);
 let x=read(&a[1]);let t=read(&a[2]);let mut w=read(&a[3]);let n=x.len()/128;assert!(n>0&&n*128==x.len()&&t.len()==n*8&&w.len()==8776);
 let mut g=vec![0.;8776];let mut h=vec![0.;n*64];let mut y=vec![0.;n*8];let mut dy=y.clone();let mut dh=h.clone();let mut l=[0.;4];
 for e in 0..4{mark(e);g.fill(0.);mark(e);
 for i in 0..n{proj::<128,64,true>(&x[i*128..i*128+128],&w[..8192],&w[8704..8768],&mut h[i*64..i*64+64]);proj::<64,8,false>(&h[i*64..i*64+64],&w[8192..8704],&w[8768..],&mut y[i*8..i*8+8]);}mark(e);
 let mut z=0.;for ((d,&yy),&tt) in dy.iter_mut().zip(&y).zip(&t){*d=yy-tt;z+=*d* *d;}l[e]=z*(0.5/n as f64);mark(e);
 for i in 0..n{let d=&mut dh[i*64..i*64+64];d.fill(0.);for j in 0..8{add(d,dy[i*8+j],&w[8192+j*64..8192+(j+1)*64]);}for (a,&hh) in d.iter_mut().zip(&h[i*64..i*64+64]){if hh<=0.{*a=0.;}}}mark(e);
 for i in 0..n{for j in 0..8{let v=dy[i*8+j];g[8768+j]+=v;add(&mut g[8192+j*64..8192+(j+1)*64],v,&h[i*64..i*64+64]);}
 for j in 0..64{let v=dh[i*64+j];g[8704+j]+=v;add(&mut g[j*128..(j+1)*128],v,&x[i*128..i*128+128]);}}
 mark(e);let lr=0.0078125/n as f64;for (ww,&gg) in w.iter_mut().zip(&g){*ww-=lr*gg;}mark(e);
 }save(&a[4],&w);save(&a[5],&g);save(&a[6],&l);save(&a[7],&y);}
