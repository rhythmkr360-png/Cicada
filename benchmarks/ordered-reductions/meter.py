def sample(meter, slot):
    day, quarter = divmod(slot, 96)
    if (slot * 17 + meter * 23) % 139 < 3:
        return -1
    value = 180 + meter * 29 % 210 + (slot * slot + meter * slot + day * 11) % 137
    if 25 <= quarter < 38:
        value += 180
    if 66 <= quarter < 87:
        value += 310
    if day % 7 < 5 and 34 <= quarter < 68:
        value += 150
    if (day + meter) % 9 == 0 and 70 <= quarter < 76:
        value += 290
    return value


def tariff(slot):
    day, quarter = divmod(slot, 96)
    if day % 7 >= 5:
        return 12
    if 64 <= quarter < 84:
        return 31
    return 9 if quarter < 24 or quarter >= 88 else 17


def demand(readings, limit):
    best = start = events = longest = excess = rolling = streak = 0
    for j, reading in enumerate(readings):
        rolling += reading
        if j >= 4:
            rolling -= readings[j - 4]
        if j < 3:
            continue
        if rolling > best:
            best, start = rolling, j - 3
        if rolling >= 4 * limit:
            events += streak == 0
            streak += 1
            longest = max(longest, streak)
            excess += rolling - 4 * limit
        else:
            streak = 0
    return best, start, events, longest, excess


def trends(totals):
    peak = max(range(len(totals)), key=totals.__getitem__)
    rise = day = weekend = 0
    for j, total in enumerate(totals):
        if j and total - totals[j - 1] > rise:
            rise, day = total - totals[j - 1], j
        if j % 7 >= 5:
            weekend += total
    return peak, rise, day, weekend


def shift(readings, ceiling):
    days = volume = savings = 0
    for base in range(0, len(readings), 96):
        if base // 96 % 7 >= 5:
            continue
        cheap = min(range(base, base + 24), key=readings.__getitem__)
        peak = max(range(base + 64, base + 84), key=readings.__getitem__)
        amount = min(ceiling - readings[cheap], readings[peak] // 4)
        if amount > 0:
            days += 1
            volume += amount
            savings += amount * (tariff(peak) - tariff(cheap))
    return days, volume, savings


limit = 750
for meter in range(128):
    data = []
    last = missing = 0
    for slot in range(1344):
        reading = sample(meter, slot)
        if reading >= 0:
            last = reading
        else:
            missing += 1
        data.append(last)
    totals = [sum(data[j:j + 96]) for j in range(0, len(data), 96)]
    energy = sum(totals)
    cost = sum(value * tariff(j) for j, value in enumerate(data))
    print(meter, missing, energy, cost, sep="\n")
    print(*demand(data, limit), sep="\n")
    days = trends(totals)
    print(*days, totals[days[0]], sep="\n")
    print(*shift(data, 500), sep="\n")
