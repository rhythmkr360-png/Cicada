use std::{fs,env,hint::black_box};
extern "C"{fn fflush(f:*mut std::ffi::c_void)->i32;}
fn mark(){unsafe{fflush(std::ptr::null_mut());}}
fn load(p:&str)->Vec<f64>{let b=fs::read(p).unwrap();assert_eq!(b.len()%8,0);
    b.chunks_exact(8).map(|t|f64::from_le_bytes(t.try_into().unwrap())).collect()}
#[inline(always)]
fn project<const K:usize,const M:usize,const B:bool,const C:bool>(x:&[f64;K],w:&[[f64;K];M],bias:&[f64;M],y:&mut [f64;M]){
    let mut j=0;
    const L:usize=if cfg!(tile8){8}else{4};
    if cfg!(tiled){while j+L<=M{
        let mut a=[0.0;L];for t in 0..L{a[t]=if B{bias[j+t]}else{0.0};}
        for k in 0..K{for t in 0..L{a[t]+=x[k]*w[j+t][k];}}
        for t in 0..L{y[j+t]=if C&&a[t]<0.0{0.0}else{a[t]};}j+=L;
    }}
    while j<M{let mut a=if B{bias[j]}else{0.0};for k in 0..K{a+=x[k]*w[j][k];}
        y[j]=if C&&a<0.0{0.0}else{a};j+=1;}
}
fn calc(x:&[f64],w:&[f64],out:&mut[f64]){
    if cfg!(matrix){
        let ww:&[[f64;97];77]=w.as_chunks::<97>().0.try_into().unwrap();let b=[0.0;77];
        for (v,y) in x.as_chunks::<97>().0.iter().zip(out.as_chunks_mut::<77>().0){
            project::<97,77,false,false>(v,ww,&b,y);
        }
    }else{
        let w1:&[[f64;128];64]=w[..8192].as_chunks::<128>().0.try_into().unwrap();
        let w2:&[[f64;64];8]=w[8192..8704].as_chunks::<64>().0.try_into().unwrap();
        let b1=&w[8704..8768].try_into().unwrap();let b2=&w[8768..].try_into().unwrap();let mut h=[0.0;64];
        for (v,y) in x.as_chunks::<128>().0.iter().zip(out.as_chunks_mut::<8>().0){
            project::<128,64,true,true>(v,w1,b1,&mut h);project::<64,8,true,false>(&h,w2,b2,y);
        }
    }
}
fn main(){let a:Vec<_>=env::args().collect();assert_eq!(a.len(),4);let x=load(&a[1]);let w=load(&a[2]);
    let(k,m,nw)=if cfg!(matrix){(97,77,97*77)}else{(128,8,8776)};assert_eq!(x.len()%k,0);assert_eq!(w.len(),nw);
    let mut y=vec![0.0;x.len()/k*m];for _ in 0..3{calc(black_box(&x),black_box(&w),black_box(&mut y));black_box(&y);}
    mark();calc(black_box(&x),black_box(&w),black_box(&mut y));black_box(&y);mark();
    fs::write(&a[3],y.iter().flat_map(|v|v.to_le_bytes()).collect::<Vec<_>>()).unwrap();
}
