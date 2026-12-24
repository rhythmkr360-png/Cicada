"""Share a live buffer lookup across consecutive checked scalar reads."""
from native_x64 import A, AE, B
from runtime_x64 import Runtime


def _pure_offset(x):
    return (x.typ == 'i' and
            (x.op in ('int', 'var') or
             x.op in ('+', '-', '*', 'neg') and all(_pure_offset(a) for a in x.a)))


def _read(stmt):
    if stmt.op not in ('decl', 'set'):
        return None
    slot, value = stmt.a[0], stmt.a[-1]
    if value.op != 'sys' or value.a[0] not in (2, 7):
        return None
    op, (h, offset) = value.a
    if h.op != 'var' or slot == h.a[0] or not _pure_offset(offset):
        return None
    return h.a[0], slot, offset, op == 7


def _span(items, start):
    """Return a run of unchanged variable or literal base + adjacent 8-byte word offsets."""
    _, slot, base, word = items[start]
    if not word or base.op not in ('var', 'int'):
        return 1
    base_slot = base.a[0] if base.op == 'var' else None
    if slot == base_slot:
        return 1
    count = 1
    for _, dest, offset, word in items[start+1:start+15]:
        if not word:
            break
        delta = count*8
        if base_slot is None:
            adjacent = offset.op == 'int' and offset.a[0] == base.a[0]+delta
        else:
            adjacent = (offset.op == '+' and offset.a[0].op == 'var' and
                        offset.a[0].a[0] == base_slot and
                        offset.a[1].op == 'int' and offset.a[1].a[0] == delta)
        if not adjacent:
            break
        count += 1
        if dest == base_slot:
            break
    return count


def emit_read_group(c, stmts, start):
    # Keep the existing guarded path for proven loops. This applies to
    # the otherwise independent accesses emitted for one straight-line run.
    if not c.enable_buffer_slices() or getattr(c, '_proved_span', None) or getattr(c, '_indexed_records', None):
        return 0
    first = _read(stmts[start])
    if first is None or c.has_buffer_descriptor(first[0]):
        return 0
    handle = first[0]
    items = [first]
    for idx in range(start+1, len(stmts)):
        item = _read(stmts[idx])
        if item is None or item[0] != handle:
            break
        items.append(item)
    if len(items) < 3:
        return 0
    all_words = all(item[3] for item in items)
    # If every read is in a span of the same width, compute the maximum
    # permitted starting offset once for the whole run, not once per record.
    widths = []
    at = 0
    while all_words and at < len(items):
        width = _span(items, at)
        if width < 3:
            break
        widths.append(width)
        at += width
    uniform = widths[0] if widths and at == len(items) and len(set(widths)) == 1 else 0
    rt = Runtime(c)
    m = c.m
    # R11 holds the base and R10 the length only for this run. The offset
    # expressions use scalar integer temporaries, never either register.
    # There are no calls or buffer mutations between reads.
    i = 0
    while i < len(items):
        _, slot, offset, word = items[i]
        c.expr(offset)
        if i == 0:
            c.move_reg(0, 6)
            c.load_slot(handle, 7)
            rt.check_body()  # preserves RSI; returns RAX=data, RDX=len
            c.move_reg(0, 11)
            c.move_reg(2, 10)
            if all_words:
                m.raw(bytes([0x49,0x83,0xea,uniform*8 if uniform else 8]))
                rt.trap(B, 'buffer access out of bounds')
        else:
            c.move_reg(0, 6)
        count = _span(items, i) if all_words else 1
        if count >= 3:
            # For mixed widths R10=len-8. Check it is at least the last
            # displacement before subtracting it. An unsigned base check
            # rejects negative offsets and proves the whole run in bounds,
            # including non-overflow of each offset addition. Reads have
            # no side effects and traps terminate with the same diagnostic.
            last = (count-1)*8
            if uniform:
                m.code('4c 39 d6')  # cmp rsi, r10 (already len-span)
            else:
                c.move_reg(10,0)
                m.raw(bytes([0x48,0x83,0xe8,last]))  # sub rax, last
                rt.trap(B, 'buffer access out of bounds')
                m.code('48 39 c6')  # cmp rsi, rax
            rt.trap(A, 'buffer access out of bounds')
            for j, (_, dest, _, _) in enumerate(items[i:i+count]):
                if j == 0:
                    m.code('49 8b 04 33')
                else:
                    m.raw(bytes([0x49,0x8b,0x44,0x33,j*8]))
                c.save_slot(dest)
            c.hit('shared_buffer_read_spans')
            c.hit('shared_buffer_span_words',count)
            i += count
            continue
        if word:
            # Check the full access before reading. Preserve the same first
            # failing operation and distinguish invalid handles from bounds.
            if all_words:
                m.code('4c 39 d6')
            else:
                m.code('49 83 fa 08')
                rt.trap(B, 'buffer access out of bounds')
                m.code('49 8d 42 f8 48 39 c6')
            rt.trap(A, 'buffer access out of bounds')
            m.code('49 8b 04 33')  # mov rax, [r11+rsi]
        else:
            m.code('4c 39 d6')
            rt.trap(AE, 'buffer access out of bounds')
            m.code('41 0f b6 04 33')  # movzx eax, byte [r11+rsi]
        c.save_slot(slot)
        i += 1
    c.hit('shared_buffer_read_groups')
    c.hit('shared_buffer_reads',len(items))
    return len(items)
