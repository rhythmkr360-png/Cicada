"""Independent reference: table-driven profile, prefix-independent direct windows and runs."""
from itertools import accumulate, groupby

WEEKDAY = tuple(9 if q < 24 or q >= 88 else 31 if 64 <= q < 84 else 17 for q in range(96))
ZONE = tuple((180 if q in range(25, 38) else 0) + (310 if q in range(66, 87) else 0) for q in range(96))

def expected(m, limit, slots=1344):
    assert slots % 96 == 0 and slots >= 96
    raw = []
    for d in range(slots // 96):
        for q in range(96):
            t = 96*d + q
            missing = (17*t + 23*m) % 139 in (0,1,2)
            base = 180 + (29*m) % 210 + (t*(t+m) + 11*d) % 137
            profile = ZONE[q] + 150 * (d%7 <= 4 and q in range(34,68)) + 290 * ((d+m)%9 == 0 and q in range(70,76))
            raw.append(None if missing else base + profile)
    carry = list(accumulate(raw, lambda previous,current: previous if current is None else current, initial=0))[1:]
    rows = [carry[t:t+96] for t in range(0,slots,96)]
    totals = list(map(sum,rows))
    cost = sum(sum(v*r for v,r in zip(row, WEEKDAY if d%7<5 else (12,)*96)) for d,row in enumerate(rows))
    windows = [sum(carry[j:j+4]) for j in range(slots-3)]
    runs = [sum(1 for _ in segment) for above,segment in groupby(v>=4*limit for v in windows) if above]
    high = max(windows)
    gains = [0]+[b-a for a,b in zip(totals,totals[1:])]
    peak, rise = max(totals), max(gains)
    shift = [max(0,min(500-min(row[:24]), max(row[64:84])//4)) for d,row in enumerate(rows) if d%7<5]
    return [m, raw.count(None), sum(carry), cost,
            high, windows.index(high), len(runs), max(runs,default=0), sum(max(0,v-4*limit) for v in windows),
            totals.index(peak), rise, gains.index(rise), sum(v for d,v in enumerate(totals) if d%7>=5), peak,
            sum(bool(v) for v in shift), sum(shift), (31-9)*sum(shift)]

def output(limit):
    return ''.join(f'{v}\n' for m in range(128) for v in expected(m,limit)).encode()

if __name__=='__main__':
    import sys
    sys.stdout.buffer.write(output(int(sys.argv[1])))
