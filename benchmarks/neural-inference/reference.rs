use std::{env,fs,hint::black_box};
extern "C"{fn fflush(f:*mut std::ffi::c_void)->i32;}
fn mark(){unsafe{fflush(std::ptr::null_mut());}}
fn load(p:&str)->Vec<f64>{
    let b=fs::read(p).unwrap();assert_eq!(b.len()%8,0);
    b.chunks_exact(8).map(|x|f64::from_le_bytes(x.try_into().unwrap())).collect()
}
fn forward(x:&[f64],w:&[f64;8776],output:&mut [f64]){
    let mut h=[0.0;64];
    for (input,out) in x.chunks_exact(128).zip(output.chunks_exact_mut(8)){
        for j in 0..64{
            let mut s=w[8704+j];
            for k in 0..128{s+=input[k]*w[j*128+k];}
            h[j]=if s<0.0{0.0}else{s};
        }
        for j in 0..8{
            let mut s=w[8768+j];
            for k in 0..64{s+=h[k]*w[8192+j*64+k];}
            out[j]=s;
        }
    }
}
fn main(){
    let a:Vec<_>=env::args().collect();assert_eq!(a.len(),4);
    let x=load(&a[1]);assert_eq!(x.len()%128,0);let w=load(&a[2]);
    let w=w.as_slice().try_into().unwrap();let mut out=vec![0.0;x.len()/128*8];
    for _ in 0..3{forward(black_box(&x),black_box(w),black_box(&mut out));black_box(&out);}
    mark();forward(black_box(&x),black_box(w),black_box(&mut out));black_box(&out);mark();
    fs::write(&a[3],out.iter().flat_map(|v|v.to_le_bytes()).collect::<Vec<_>>()).unwrap();
}
