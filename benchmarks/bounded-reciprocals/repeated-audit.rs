fn main() {
    let (mut a,mut b,mut c,mut d,mut e)=(0,0,0,0,0);
    for r in 0i64..256 {
        let (mut total,mut large,mut index,mut longest,mut diff,mut streak,mut prev)=(0,0,0,0,0,0,0);
        let mut best=-1;
        let seed=r%101;
        for j in 0i64..1024 {
            let x=(j*17+j*j%97+seed)%101;
            total+=x;large+=(x>=70) as i64;
            if x>best {best=x;index=j;}
            streak=if x>=70 {streak+1} else {0};
            longest=longest.max(streak);
            if j>0 {diff+=(x-prev).abs();}
            prev=x;
        }
        a+=total;b+=large;c+=index;d+=longest;e+=diff;
    }
    println!("{a}\n{b}\n{c}\n{d}\n{e}");
}
