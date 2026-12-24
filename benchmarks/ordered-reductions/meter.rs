fn sample(meter: i64, slot: i64) -> i64 {
    let (day, quarter) = (slot / 96, slot % 96);
    if (slot * 17 + meter * 23) % 139 < 3 {
        return -1;
    }
    let mut value = 180 + meter * 29 % 210 + (slot * slot + meter * slot + day * 11) % 137;
    if (25..38).contains(&quarter) { value += 180; }
    if (66..87).contains(&quarter) { value += 310; }
    if day % 7 < 5 && (34..68).contains(&quarter) { value += 150; }
    if (day + meter) % 9 == 0 && (70..76).contains(&quarter) { value += 290; }
    value
}

fn tariff(slot: usize) -> i64 {
    let (day, quarter) = (slot / 96, slot % 96);
    if day % 7 >= 5 { return 12; }
    if (64..84).contains(&quarter) { return 31; }
    if !(24..88).contains(&quarter) { 9 } else { 17 }
}

fn demand(readings: &[i64], limit: i64) -> [i64; 5] {
    let (mut best, mut start, mut events, mut longest, mut excess) = (0, 0, 0, 0, 0);
    let (mut rolling, mut streak) = (0, 0);
    for (j, &v) in readings.iter().enumerate() {
        rolling += v;
        if j >= 4 { rolling -= readings[j - 4]; }
        if j < 3 { continue; }
        if rolling > best { best = rolling; start = j as i64 - 3; }
        if rolling >= 4 * limit {
            if streak == 0 { events += 1; }
            streak += 1;
            longest = longest.max(streak);
            excess += rolling - 4 * limit;
        } else {
            streak = 0;
        }
    }
    [best, start, events, longest, excess]
}

fn trends(totals: &[i64]) -> [i64; 4] {
    let (mut peak, mut rise, mut day, mut weekend) = (0, 0, 0, 0);
    for (j, &total) in totals.iter().enumerate() {
        if total > totals[peak] { peak = j; }
        if j > 0 && total - totals[j - 1] > rise {
            rise = total - totals[j - 1];
            day = j;
        }
        if j % 7 >= 5 { weekend += total; }
    }
    [peak as i64, rise, day as i64, weekend]
}

fn shift(readings: &[i64], ceiling: i64) -> [i64; 3] {
    let (mut days, mut volume, mut savings) = (0, 0, 0);
    for (day, row) in readings.chunks_exact(96).enumerate() {
        if day % 7 >= 5 { continue; }
        let cheap = (0..24).min_by_key(|&j| row[j]).unwrap();
        let peak = (64..84).max_by_key(|&j| row[j]).unwrap();
        let amount = (ceiling - row[cheap]).min(row[peak] / 4);
        if amount > 0 {
            days += 1;
            volume += amount;
            savings += amount * (tariff(day * 96 + peak) - tariff(day * 96 + cheap));
        }
    }
    [days, volume, savings]
}

fn main() {
    let limit = 750;
    for meter in 0..128 {
        let mut data = Vec::with_capacity(1344);
        let (mut last, mut missing) = (0, 0);
        for slot in 0..1344 {
            let reading = sample(meter, slot);
            if reading >= 0 {
                last = reading;
            } else {
                missing += 1;
            }
            data.push(last);
        }
        let totals: Vec<i64> = data.chunks_exact(96).map(|day| day.iter().sum()).collect();
        let energy: i64 = totals.iter().sum();
        let cost: i64 = data.iter().enumerate().map(|(j, &v)| v * tariff(j)).sum();
        for v in [meter, missing, energy, cost] { println!("{v}"); }
        for v in demand(&data, limit) { println!("{v}"); }
        let days = trends(&totals);
        for v in days { println!("{v}"); }
        println!("{}", totals[days[0] as usize]);
        for v in shift(&data, 500) { println!("{v}"); }
    }
}
