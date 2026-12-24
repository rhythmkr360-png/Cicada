"""Version simple sequential checked-buffer loops after a non-trapping range probe.

The compiled fast path is internal: there are no raw pointers or unchecked
accesses in the source language or packed format. A failing guard runs the
original loop, so it does not preempt the observable effects of a valid prefix.
"""
from dataclasses import dataclass

from buffer_runtime import MAX_BUFFER
from native_x64 import A, L, NE, s32
from optimizer import reads, walk, writes
from runtime_x64 import Runtime


@dataclass(frozen=True)
class SpanLoop:
    index: int
    inclusive: bool
    offset: int
    handle: int
    limit: object
    step: int
    # Access node ID -> constant displacement within its record.
    accesses: dict
    has_print: bool


def _pure_limit(x):
    if x.typ != 'i':
        return False
    if x.op in ('int', 'var'):
        return True
    return x.op in ('+', '-', '*', 'neg') and all(_pure_limit(a) for a in x.a)


def _bump(stmt, slot):
    if stmt.op != 'set' or stmt.a[0] != slot:
        return None
    value = stmt.a[1]
    if value.op != '+' or value.a[0].op != 'var' or value.a[0].a[0] != slot or value.a[1].op != 'int':
        return None
    return value.a[1].a[0]


def _record_offset(expr):
    """Recognize only pure, nonnegative i64 constant offsets from one slot."""
    if expr.op == 'var':
        return expr.a[0], 0
    if expr.op == '+':
        a, b = expr.a
        if a.op == 'int':
            a, b = b, a
        if a.op == 'var' and b.op == 'int' and b.a[0] >= 0:
            return a.a[0], b.a[0]
    return None


def plan(cond, body):
    if cond.op not in ('<', '<='):
        return None
    index, limit = cond.a
    if index.op != 'var' or index.typ != 'i' or not _pure_limit(limit):
        return None
    ctr = index.a[0]
    statements = body.a[0]
    if not 2 <= len(statements) <= 64:
        return None
    changed = writes(body)
    if any(x.op == 'var' and x.a[0] in changed for x in walk(limit)):
        return None
    handle = offset = None
    matches = []
    nodes = list(walk(body))
    # Limit duplication cost. Calls and nested loops conservatively take the
    # existing backend path; alloc/free/resize (even via alias) are impossible.
    if len(nodes) > 300:
        return None
    for x in nodes:
        if x.op in ('call', 'bytes', 'while', 'inline', 'return'):
            return None
        if x.op != 'sys':
            continue
        op, args = x.a
        if op not in (2, 3, 7, 8, 16, 17):
            return None
        h, i = args[:2]
        location = _record_offset(i)
        if h.op != 'var' or h.a[0] in changed or location is None:
            return None
        base, displacement = location
        if handle is None:
            handle, offset = h.a[0], base
        if handle != h.a[0] or offset != base:
            return None
        matches.append((id(x), displacement, 1 if op in (2, 3) else 8))
    if not matches:
        return None
    if ctr == offset:
        if cond.op != '<':
            return None
        prefix = statements[:-1]
        step = _bump(statements[-1], offset)
    else:
        # A raster/copy row may count elements separately from byte offsets.
        # Require the two positive increments at the end, after all accesses.
        if len(statements) < 3:
            return None
        one, two = statements[-2:]
        if _bump(one, ctr) == 1:
            step = _bump(two, offset)
        elif _bump(two, ctr) == 1:
            step = _bump(one, offset)
        else:
            return None
        prefix = statements[:-2]
    # Test every entire access, not just its starting byte. Keep the stride
    # small and a power of two so both guard shapes below are cheap and exact.
    if step not in (1, 2, 4, 8, 16) or any(d + width > step for _, d, width in matches):
        return None
    if any(writes(stmt) & {ctr, offset} for stmt in prefix):
        return None
    return SpanLoop(ctr, cond.op == '<=', offset, handle, limit, step,
                    {i: d for i, d, _ in matches},
                    any(x.op == 'print' for x in nodes))


class _Probe(Runtime):
    def __init__(self, compiler, slow):
        super().__init__(compiler)
        self.slow = slow

    def trap(self, cc, msg):
        self.m.branch(cc, self.slow)


def emit_proved_buffer_loop(c, cond, body):
    if c.opt != '3' or not c.inline_buffers or not c.hoist_buffer_ranges:
        return False
    if getattr(c, '_proved_span', None) is not None:
        return False
    p = plan(cond, body)
    if p is None:
        return False
    m = c.m
    # A checked, whole-record span has an exact end offset. Use it as the
    # induction bound when no user-visible operation consumes the extra
    # counter (restore its value at exit). R10/RDI are free here because
    # planned loops contain only matched accesses and no calls or prints.
    sep = p.index != p.offset
    prefix = body.a[0][:-2 if sep else -1]
    cursor = not p.has_print and (not sep or not any(p.index in reads(s) for s in prefix))
    slow, end, again = m.new(), m.new(), m.new()
    # In particular, an empty loop must not validate its handle.
    c.compare_branch(cond, end, False)
    # R11 is not used by scalar expressions or proved accesses. Calls,
    # nested loops and unproved syscalls are rejected by plan(); a print
    # can still call libc, so keep the frame-based path for those loops.
    register_base = not p.has_print
    depth = 1 if register_base else 2
    length_slot = c.allocate(depth)
    base_slot = None if register_base else length_slot + 1
    c.load_slot(p.handle, 7)
    _Probe(c, slow).check_body()  # RAX = data, RDX = length
    if register_base:
        c.move_reg(0, 11)
        c.hit('register_buffer_bases')
    else:
        c.reg_frame(0, base_slot, True)
    c.reg_frame(2, length_slot, True)
    if p.index == p.offset:
        c.load_slot(p.offset)
        m.code('48 85 c0')
        m.branch(L, slow)
        c.expr(p.limit)
        if cursor:c.move_reg(0, 10)
        c.reg_frame(1, length_slot, False)
        m.code('48 39 c8')
        m.branch(A, slow)
        if p.step != 1:
            # The end must be the next offset after the last complete record.
            # Check relative to the start: an unaligned byte buffer is valid.
            c.load_slot(p.offset, 1)
            m.code('48 29 c8 a8');m.raw(bytes([p.step - 1]))
            m.branch(NE, slow)
    else:
        # Constrain the counter and its bound to make the exact trip count
        # and byte multiplication nonwrapping. Other inputs still use the
        # original loop, not a newly introduced error.
        c.expr(p.limit)
        m.code('48 3d');m.raw(s32(MAX_BUFFER))
        m.branch(A, slow)
        c.load_slot(p.index, 1)
        m.code('48 85 c9');m.branch(L, slow)
        m.code('48 29 c8')
        if p.inclusive:
            m.code('48 ff c0')
        if p.step != 1:
            # Trip count <= MAX_BUFFER+1, so scaling by <=16 cannot overflow.
            m.code('48 c1 e0');m.raw(bytes([p.step.bit_length() - 1]))
        c.load_slot(p.offset, 1)
        m.code('48 85 c9');m.branch(L, slow)
        c.reg_frame(2, length_slot, False)
        m.code('48 39 d1');m.branch(A, slow)
        m.code('48 01 c8 48 39 d0');m.branch(A, slow)
        if cursor:c.move_reg(0, 10)
    regs = c.registers
    promote = {}
    if cursor:
        available = [7,6]
        if p.offset not in regs:
            promote[p.offset] = available.pop(0)
        # A scalar induction with a dynamic step otherwise does a frame
        # load/ALU/stack write every iteration. Callee scratch RSI/RDI are
        # unused once this region has a proved register byte cursor.
        for st in prefix:
            if st.op != 'set':continue
            k,x = st.a
            if k in regs or k in promote or not available:continue
            if x.typ == 'i' and x.op in ('+', '-') and x.a[0].op=='var' and x.a[0].a[0]==k and x.a[1].op=='var':
                promote[k]=available.pop(0)
        for k,r in promote.items():c.load_slot(k,r)
        c.registers = {**regs, **promote}
    m.label(again)
    c._proved_span = (p, base_slot)
    try:
        if cursor:
            from integer_registers import _group_imm, _ins, _reg
            from buffer_reductions import emit as emit_reduction
            from packed_bytes import emit as emit_packed
            from packed_doubles import emit as emit_doubles
            if not (emit_reduction(c,p,prefix) or emit_packed(c,p,prefix) or emit_doubles(c,p,prefix)):
                c.statements(prefix)
                off = c.registers[p.offset]
                _group_imm(c, 0, off, p.step)
                _ins(c, (0x3b,), off, _reg(10))
                m.branch(NE, again)
        else:
            c.block(body)
    finally:
        c.registers = regs
        c._proved_span = None
    if cursor:
        for k,r in promote.items():c.gsave(k,r)
        if len(promote) > (p.offset not in regs):c.hit('proved_register_recurrences')
        if sep:
            c.expr(p.limit)
            if p.inclusive:m.code('48 ff c0')
            c.save_slot(p.index)
        c.hit('proved_byte_cursor_loops')
    else:
        c.compare_branch(cond, again, True)
    m.jump(end)
    m.label(slow)
    # Compile the checked fallback with the original body and evaluation
    # order. Re-evaluating the pure comparator is not observable.
    c._skip_span_proof = True
    try:
        c.loop(cond, body)
    finally:
        c._skip_span_proof = False
    m.label(end)
    c.free(depth)
    c.hit('proved_buffer_range_loops')
    return True


def emit_proved_buffer_access(c, x):
    context = getattr(c, '_proved_span', None)
    member = (getattr(c, '_indexed_records', None) or {}).get(id(x))
    if member is not None:
        register_base,offset,displacement = member
        base_slot = None
    elif context is not None and id(x) in context[0].accesses:
        p,base_slot = context
        register_base,offset,displacement = 11,p.offset,p.accesses[id(x)]
    else:
        return False
    op,args=x.a
    # Proven record members use [base+index(+disp8)]. R11 is live only
    # across the call-free loop. With a frame base, RAX holds the pointer,
    # so a store stages its value in R8 instead.
    m = c.m
    write = op in (3, 8, 17)
    wide = op in (7, 8, 16, 17)
    value = 8 if write and base_slot is not None else 0
    if write:
        # Evaluate a nested store or other value first, before loading
        # volatile base/index operands. Preserve order and the byte trap.
        c.expr(args[2])
        c.move_reg(0, value)
        if not wide:
            m.code('49 81 f8 ff 00 00 00' if value else '48 3d ff 00 00 00')
            m.branch(A, c.trap('byte out of range'))
    if base_slot is None:
        base = register_base
        index = c.registers.get(offset)
        if index is None:
            index = 6
            c.load_slot(offset, index)
    else:
        base, index = 0, 6
        c.reg_frame(0, base_slot, False)
        c.load_slot(offset, index)
    rex = (0x40 | (8 if wide else 0) | (4 if value >= 8 else 0)
           | (2 if index >= 8 else 0) | (1 if base >= 8 else 0))
    if rex != 0x40:
        m.raw(bytes((rex,)))
    opcode = (b'\x89' if wide else b'\x88') if write else (b'\x8b' if wide else b'\x0f\xb6')
    m.raw(opcode + bytes(((0x44 if displacement else 0x04) | ((value & 7) << 3),
                          ((index & 7) << 3) | (base & 7))))
    if displacement:
        m.raw(bytes((displacement,)))
    if write:
        if op == 17:
            m.code('31 c0')
        else:
            c.move_reg(value, 0)
    c.hit('proved_buffer_range_accesses')
    return True
