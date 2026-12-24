// Keep the arithmetic in one place. Only a benchmark C ABI is exported.
#[allow(dead_code)]
mod existing {
    include!("../row-tiles/reference.rs");
    pub fn rows(x:&[f64],w:&[f64],y:&mut[f64]) { calc(x,w,y); }
}
#[no_mangle]
pub unsafe extern "C" fn reference_rows(x:*const f64,w:*const f64,y:*mut f64,n:usize) {
    let (k,m,ww) = if cfg!(matrix) {(97,77,97*77)} else {(128,8,8776)};
    existing::rows(std::slice::from_raw_parts(x,n*k),std::slice::from_raw_parts(w,ww),std::slice::from_raw_parts_mut(y,n*m));
}
