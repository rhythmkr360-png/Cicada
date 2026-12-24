"""Four independent lanes for affine reductions over already checked records.

For acc := acc*k + value (or minus value), four adjacent records update four
subsequences in parallel with scale k**4. Arithmetic is wrapping i64; the
four states are then recombined in source order with scale k. No reads or
writes other than the single proved byte/word read are eligible.
"""

from integer_registers import _group_imm, _imm, _ins, _reg
from native_x64 import E, NE
from optimizer import wrap


def _plan(p, prefix):
    if len(prefix) != 1 or prefix[0].op != 'set':
        return None
    acc, expr = prefix[0].a
    if acc in (p.offset, p.index, p.handle) or expr.typ != 'i' or expr.op not in ('+', '-'):
        return None
    left, value = expr.a
    if expr.op == '+' and left.op == 'sys':
        left, value = value, left
    if value.op != 'sys' or value.a[0] not in (2, 7) or id(value) not in p.accesses:
        return None
    if left.op == 'var' and left.a[0] == acc:
        k = 1
    else:
        if left.op != '*':
            return None
        v, factor = left.a
        if v.op == 'int':
            v, factor = factor, v
        if v.op != 'var' or v.a[0] != acc or factor.op != 'int':
            return None
        k = factor.a[0]
    return acc, k, expr.op == '-', value.a[0] == 2, p.accesses[id(value)]


def _scale(c, reg, factor, factor_reg=9):
    if factor == 1:
        return
    if -(1 << 31) <= factor < (1 << 31):
        from integer_registers import _arith_imm
        _arith_imm(c, '*', reg, factor)
    else:
        _ins(c, (0x0f, 0xaf), reg, _reg(factor_reg))


def _member(c, lane, offset, disp, subtract, byte):
    # R11 is the proved data base. The single read is entirely within its
    # record even in the scalar tail. MOVZX for byte loads, folded qword
    # memory operands for word loads. Signed subtraction wraps as usual.
    reg = 9 if byte else lane
    rex = (0x49 if not byte else 0x41) | (4 if reg >= 8 else 0) | (2 if offset >= 8 else 0)
    op = (0x0f, 0xb6) if byte else ((0x2b,) if subtract else (0x03,))
    mod = (0x40 if disp else 0) | ((reg & 7) << 3) | 4
    sib = ((offset & 7) << 3) | 3
    c.m.raw(bytes((rex, *op, mod, sib)))
    if disp:
        c.m.raw(bytes((disp,)))
    if byte:
        _ins(c, (0x2b if subtract else 0x03,), lane, _reg(9))


def emit(c, p, prefix):
    plan = _plan(p, prefix)
    if plan is None:
        return False
    acc, k, subtract, byte, displacement = plan
    k4 = wrap(k**4)
    small4 = -(1 << 31) <= k4 < (1 << 31)
    # The byte path needs R9 for MOVZX. Fall back to the ordinary cursor
    # when this would conflict with a live 64-bit factor.
    if byte and not small4:
        return False
    off = c.registers[p.offset]
    if 6 in c.registers.values() or acc in c.fp_regs:
        return False
    m = c.m
    scalar, bulk, tail, done = (m.new() for _ in range(4))
    c.gload(acc, 0)
    c.move_reg(10, 6)  # exclusive end byte offset, existing span proof
    _ins(c, (0x2b,), 6, _reg(off))
    _group_imm(c, 4, 6, -4*p.step) # bytes in groups of four complete records
    m.branch(E, scalar)
    _ins(c, (0x03,), 6, _reg(off))
    # Seed the fourth (units) lane: recombining weights are k^3,k^2,k,1.
    c.move_reg(0, 8)
    m.code('31 c0 31 c9 31 d2')
    if not small4:
        _imm(c, k4, 9)
    m.label(bulk)
    for i,reg in enumerate((0,1,2,8)):
        _scale(c, reg, k4)
        _member(c, reg, off, displacement+i*p.step, subtract, byte)
    _group_imm(c, 0, off, 4*p.step)
    _ins(c, (0x3b,), off, _reg(6))
    m.branch(NE, bulk)
    if not -(1 << 31) <= k < (1 << 31):
        _imm(c, k, 9)
    for src in (1,2,8):
        _scale(c, 0, k)
        _ins(c, (0x03,), 0, _reg(src))
    m.label(scalar)
    _ins(c, (0x3b,), off, _reg(10))
    m.branch(E, done)
    m.label(tail)
    if not -(1 << 31) <= k < (1 << 31):
        _imm(c, k, 9)
    _scale(c, 0, k)
    _member(c, 0, off, displacement, subtract, byte)
    _group_imm(c, 0, off, p.step)
    _ins(c, (0x3b,), off, _reg(10))
    m.branch(NE, tail)
    m.label(done)
    c.gsave(acc, 0)
    c.hit('proved_affine_reductions')
    return True
