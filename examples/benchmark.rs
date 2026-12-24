fn compute(mut count: i64) -> i64 {
    let mut state: i64 = 1;
    while count > 0 {
        state = (state * 1664525 + 1013904223) % 2147483647;
        count -= 1;
    }
    state
}

fn main() {
    println!("{}", compute(40000000));
}
