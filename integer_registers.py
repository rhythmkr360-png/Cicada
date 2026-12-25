"""Register scheduling for pure wrapping i64 arithmetic on baseline x86-64.

This does not change Niral's private calling convention. Scratch registers
are used only inside trees with no calls, conversions, runtime effects or
traps; other expressions keep the ordinary sequencing/spill path.
"""
import struct
from itertools import islice

from native_x64 import CC_SIGN, p32, p64, s32
from optimizer import reads, walk

BIN = {
    '+': (0x03,),
    '-': (0x2b,),
    '*': (0x0f, 0xaf),
}
# Caller-clobbered scratch. None is used for an ordinary Niral local slot.
SCRATCH = (0, 1, 2, 8, 9)


def schedule(x, costs, precomputed=frozenset()):
    """Check purity and memoize each tree's estimated scratch pressure."""
    if x.typ != 'i':
        return False
    op, args = x.op, x.a
    if id(x) in precomputed or op in ('int', 'var'):
        n = 0
    elif op == 'neg' and schedule(args[0], costs, precomputed):
        n = costs[id(args[0])]
    elif (op in ('/','%') and (plan:=getattr(x,'_bounded_reciprocal',None)) is not None
            and not plan.signed and schedule(args[0],costs)):
        n=max(costs[id(args[0])],int(op=='%' and bool(plan.multiplier)))
    elif op in BIN and all(schedule(a, costs, precomputed) for a in args):
        l, r = (costs[id(a)] for a in args)
        n = max(l, r + (args[1].op not in ('int', 'var')), 1)
    else:
        return False
    costs[id(x)] = n
    return True


def _reg(reg):
    return (True, reg)


def _slot(c, slot):
    if slot in c.registers:
        return _reg(c.registers[slot])
    if slot not in c.fp_regs:
        return (False, c.slots[slot])
    return None


def _ins(c, opcodes, reg_field, location):
    isreg, x = location
    rex = 0x48 | (4 if reg_field >= 8 else 0)
    r = (reg_field & 7) << 3
    if isreg:
        rex |= 1 if x >= 8 else 0
        c.m.raw(bytes((rex, *opcodes, 0xc0 | r | (x & 7))))
    else:
        d = -8 * (x + 1)
        short = d >= -128
        c.m.raw(bytes((rex, *opcodes, (0x45 if short else 0x85) | r)))
        c.m.raw(struct.pack('<b', d) if short else s32(d))


def _imm(c, v, dst):
    cached = c.constregs.get(v)
    if cached is not None:
        c.move_reg(cached, dst)
    elif dst < 8:
        c.m.imm(v, dst)
    elif 0 <= v <= 0xffff_ffff:
        c.m.raw(bytes((0x41, 0xb8 + (dst & 7))) + p32(v))
    elif -(1 << 31) <= v < (1 << 31):
        c.m.raw(bytes((0x49, 0xc7, 0xc0 | (dst & 7))) + s32(v))
    else:
        c.m.raw(bytes((0x49, 0xb8 + (dst & 7))) + p64(v))


def _group_imm(c, group, dst, value):
    loc = _reg(dst) if isinstance(dst, int) else dst
    short = -128 <= value <= 127
    _ins(c, (0x83 if short else 0x81,), group, loc)
    c.m.raw(struct.pack('<b', value) if short else s32(value))


def _arith_imm(c, op, dst, value):
    if not -(1 << 31) <= value < (1 << 31):
        return False
    if op in ('+', '-'):
        _group_imm(c, 0 if op == '+' else 5, dst, value)
    elif value > 1 and value & (value - 1) == 0:
        _ins(c, (0xc1,), 4, _reg(dst))  # SHL preserves low wrapping bits.
        c.m.raw(bytes((value.bit_length() - 1,)))
    else:
        short = -128 <= value <= 127
        _ins(c, (0x6b if short else 0x69,), dst, _reg(dst))
        c.m.raw(struct.pack('<b', value) if short else s32(value))
    return True


def _direct_operand(c, x, precomputed):
    return (id(x) in precomputed or x.op == 'var' and _slot(c, x.a[0]) is not None
            or x.op == 'int' and -(1 << 31) <= x.a[0] < (1 << 31))


def _emit(c, x, dst, free, costs, preserve_lhs=False, precomputed=None):
    precomputed = {} if precomputed is None else precomputed
    if id(x) in precomputed:
        c.move_reg(precomputed[id(x)],dst);return
    op, args = x.op, x.a
    if op == 'int':
        _imm(c, args[0], dst)
        return
    if op == 'var':
        c.gload(args[0], dst)
        return
    if op == 'neg':
        _emit(c, args[0], dst, free, costs, precomputed=precomputed)
        _ins(c, (0xf7,), 3, _reg(dst))
        return
    if op in ('/','%'):
        plan=x._bounded_reciprocal
        _emit(c,args[0],dst,free,costs,precomputed=precomputed)
        from bounded_reciprocals import emit
        if op=='%' and plan.multiplier and not free:
            spill=c.allocate();c.reg_frame(dst,spill,True)
            emit(c,plan,False,dst)
            _arith_imm(c,'*',dst,plan.divisor)
            _ins(c,(0xf7,),3,_reg(dst));_ins(c,BIN['+'],dst,(False,spill))
            c.free();c.hit('integer_tree_spills')
        else:emit(c,plan,op=='%',dst,free[0] if free else 1)
        return
    l, r = args
    if not preserve_lhs and op in ('+', '*'):
        # Pure wrapping arithmetic lets us put a direct operand on the
        # machine's right side or schedule a heavier subtree first.
        if (_direct_operand(c, l, precomputed) and not _direct_operand(c, r, precomputed)
                or not _direct_operand(c, r, precomputed) and costs[id(l)] < costs[id(r)]):
            l, r = r, l
    _emit(c, l, dst, free, costs, precomputed=precomputed)
    if id(r) in precomputed:
        _ins(c,BIN[op],dst,_reg(precomputed[id(r)]));return
    if r.op == 'int' and _arith_imm(c, op, dst, r.a[0]):
        return
    if r.op == 'var':
        loc = _slot(c, r.a[0])
        if loc is not None:
            _ins(c, BIN[op], dst, loc)
            return
    if free:
        tmp, *scratch = free
        _emit(c, r, tmp, scratch, costs, precomputed=precomputed)
        _ins(c, BIN[op], dst, _reg(tmp))
        c.hit('integer_scratch_subtrees')
        return
    # Rare pressure fallback: hold the left value in a local frame slot.
    # Negating the right before adding restores order for subtraction,
    # including INT64_MIN where the arithmetic deliberately wraps.
    spill = c.allocate()
    c.reg_frame(dst, spill, True)
    _emit(c, r, dst, free, costs, precomputed=precomputed)
    if op == '-':
        _ins(c, (0xf7,), 3, _reg(dst))
        op = '+'
    _ins(c, BIN[op], dst, (False, spill))
    c.free()
    c.hit('integer_tree_spills')


def emit_quotient_tree(c,x):
    # A positive literal division/remainder cannot trap, including INT64_MIN.
    # Existing high-product sequences clobber fixed volatile registers. Lift
    # one such *pure* subtree ahead of the remaining wrapping arithmetic,
    # where no temporary values are live. Reserve R9 until the tree ends.
    if not c.scheduled_quotient_trees or x.op not in BIN:return False
    nodes=list(islice(walk(x),97))
    if not 7<=len(nodes)<=96:return False
    def wide(n):
        return (n.typ=='i' and n.op in ('/','%') and n.a[1].op=='int'
                and n.a[1].a[0]>1
                and ((p:=getattr(n,'_bounded_reciprocal',None)) is None or p.signed))
    choices=[n for n in nodes if wide(n)]
    if not choices:return False
    q=choices[0]
    if any(n!=q for n in choices[1:]) or not schedule(q.a[0],{}):return False
    locs={id(n):9 for n in choices};costs={}
    if not schedule(x,costs,locs):return False
    # Reject an expression with an effect or a potentially trapping
    # subexpression anywhere, even when the quotient itself is pure.
    c.expr(q)
    c.move_reg(0,9)
    _emit(c,x,0,[r for r in SCRATCH[1:] if r!=9],costs,precomputed=locs)
    c.hit('scheduled_quotient_trees')
    c.hit('scheduled_quotient_tree_uses',len(choices))
    return True


def emit_expr(c, x):
    if x.op not in ('neg', '/', '%', *BIN):
        return False
    costs = {}
    if not schedule(x, costs):
        return emit_quotient_tree(c,x)
    _emit(c, x, 0, SCRATCH[1:], costs)
    c.hit('scheduled_integer_expressions')
    return True


def emit_assignment(c, slot, x):
    if x.typ != 'i':
        return False
    loc = _slot(c, slot)
    if loc is None:
        return False
    if not loc[0]:
        # A stack-resident induction update needs no round trip through RAX.
        if (x.op in ('+', '-') and x.a[0].op == 'var' and x.a[0].a[0] == slot
                and x.a[1].op == 'int' and -128 <= x.a[1].a[0] <= 127):
            _group_imm(c, 0 if x.op == '+' else 5, loc, x.a[1].a[0])
            c.hit('direct_integer_stack_updates')
            return True
        return False
    costs = {}
    if not schedule(x, costs):
        return False
    # Writing the destination early is safe when it is not read, or when
    # the first action is a no-op read of that exact register. In the latter
    # case keep the normal operand order and evaluate the right in scratch.
    inplace = x.op in BIN and x.a[0].op == 'var' and x.a[0].a[0] == slot
    if not inplace and x.op != 'var' and slot in reads(x):
        return False
    _emit(c, x, loc[1], SCRATCH, costs, preserve_lhs=inplace)
    c.hit('direct_integer_assignments')
    return True


def _sign_chain(c, x, target, when):
    """Combine pure signed tests into one sign-bit branch."""
    operation = x.op
    if operation not in ('&&', '||'):
        return False
    # All nonnegative (AND) or any negative (OR): the sign bit of
    # the bitwise OR of the values captures the entire predicate.
    # Only ordinary scalar locals are read; never speculate effects.
    comparison = '>=' if operation == '&&' else '<'
    reversed_comparison = '<=' if operation == '&&' else '>'
    slots = []
    pending = [x]
    while pending:
        node = pending.pop()
        if node.op == operation:
            pending.extend(reversed(node.a))
            continue
        if node.op not in (comparison, reversed_comparison):
            return False
        l, r = node.a
        if node.op == reversed_comparison:
            l, r = r, l
        if l.op != 'var' or l.typ != 'i' or r.op != 'int' or r.a[0] != 0:
            return False
        loc = _slot(c, l.a[0])
        if loc is None:
            return False
        slots.append((l.a[0], loc))
    if len(slots) < 3:
        return False
    c.gload(slots[0][0], 0)
    for _, loc in slots[1:]:
        _ins(c, (0x0b,), 0, loc)  # OR rax, r/m64 (sets SF, clears OF)
    negative = (operation == '||') == when
    c.m.branch(8 if negative else 9, target)  # JS/JNS
    c.hit('combined_sign_branches')
    c.hit('combined_sign_tests', len(slots))
    return True


def emit_branch(c, x, target, when):
    if _sign_chain(c, x, target, when):
        return True
    if x.op not in CC_SIGN or x.a[0].typ not in ('i', 'b') or x.a[0].op != 'var':
        return False
    l, r = x.a
    lhs = _slot(c, l.a[0])
    if lhs is None:
        return False
    if r.op in ('int', 'bool') and -(1 << 31) <= r.a[0] < (1 << 31):
        _group_imm(c, 7, lhs, int(r.a[0]))
    elif r.op == 'var' and (rhs := _slot(c, r.a[0])) is not None:
        if lhs[0]:
            _ins(c, (0x3b,), lhs[1], rhs)  # CMP reg, r/m
        elif rhs[0]:
            _ins(c, (0x39,), rhs[1], lhs)  # CMP r/m, reg
        else:
            return False
    else:
        return False
    cc = CC_SIGN[x.op]
    c.m.branch(cc if when else cc ^ 1, target)
    c.hit('direct_integer_branches')
    c.hit('fused_branches')
    return True


def emit_conditional_select(c, stmt):
    """Lower pure integer min/max updates to a conditional move."""
    if stmt.op != 'if':
        return False
    cond, yes, no = stmt.a
    if cond.op not in ('<','<=','>','>=') or no.a[0] or len(yes.a[0]) != 1:
        return False
    assignment = yes.a[0][0]
    if assignment.op != 'set' or assignment.a[1].typ != 'i':
        return False
    slot, value = assignment.a
    l, r = cond.a
    op = cond.op
    # Select between the old target and the *same* scalar used by the
    # comparison. No calls, runtime reads, division or speculative traps.
    if r.op == 'var' and r.a[0] == slot:
        l, r = r, l
        op = {'<':'>','<=':'>=','>':'<','>=':'<='}[op]
    if (l.op != 'var' or l.a[0] != slot or l.typ != 'i' or r.typ != 'i'
            or r.op not in ('int','var') or r != value):
        return False
    dst = _slot(c, slot)
    if dst is None:
        return False
    if r.op == 'var':
        src = _slot(c, r.a[0])
        if src is None:
            return False
    else:
        _imm(c, r.a[0], 1)
        src = _reg(1)
    reg = dst[1] if dst[0] else 0
    if not dst[0]:
        c.gload(slot, reg)
    _ins(c, (0x3b,), reg, src)
    _ins(c, (0x0f, 0x40+CC_SIGN[op]), reg, src)
    if not dst[0]:
        c.gsave(slot, reg)
    c.hit('integer_conditional_selects')
    return True


def emit_conditional_delta(c,stmts,i):
    """If a stream field controls a tiny wrapping increment, select its delta."""
    if not c.branchless_integer_updates or not (c.slice_cache or c.eager_descriptors):return False
    x=stmts[i]
    if x.op!='if':return False
    cond,yes,no=x.a
    if (cond.op not in CC_SIGN or no.a[0] or len(yes.a[0])!=1
            or yes.a[0][0].op!='set'):return False
    slot,value=yes.a[0][0].a
    if value.typ!='i' or value.op not in ('+','-'):return False
    left,k=value.a
    if left.op!='var' or left.a[0]!=slot or k.op!='int':return False
    delta=k.a[0] if value.op=='+' else -k.a[0]
    if not -(1<<31)<=delta<(1<<31) or not delta:return False
    l,r=cond.a;op=cond.op
    if l.op=='int' and r.op=='var':
        l,r=r,l;op={'<':'>','>':'<','<=':'>=','>=':'<=','==':'==','!=':'!='}[op]
    if l.op!='var' or l.typ!='i' or r.typ!='i' or r.op not in ('var','int'):return False
    lhs=_slot(c,l.a[0]);dest=_slot(c,slot)
    rhs=_slot(c,r.a[0]) if r.op=='var' else None
    if lhs is None or dest is None or r.op=='var' and rhs is None:return False
    if set(c.registers.values()) & {0,1,2}:return False

    # A recent checked data load is a useful (conservative) profitability
    # signal: don't transform predictable induction/control-flow branches.
    # Stop following a local at its most recent write.
    wanted={l.a[0]} | ({r.a[0]} if r.op=='var' else set())
    from optimizer import writes
    found=False
    for st in reversed(stmts[max(0,i-24):i]):
        if not wanted:break
        if st.op in ('decl','set') and st.a[0] in wanted:
            v=st.a[-1]
            if (v.op=='sys' and v.a[0] in (2,7) and v.a[1][0].op=='var'
                    and c.has_buffer_descriptor(v.a[1][0].a[0])):
                found=True;break
        wanted-=writes(st)
    if not found:return False

    # Prepare the two pure alternative deltas before CMP sets flags. RAX
    # receives zero or delta with CMOV; the original target is changed only
    # by the final wrapping addition. An unselected zero is an exact no-op.
    m=c.m;m.code('31 c0');_imm(c,delta,2)
    if r.op=='int' and -(1<<31)<=r.a[0]<(1<<31):
        _group_imm(c,7,lhs,r.a[0])
    elif r.op=='int':
        _imm(c,r.a[0],1);_ins(c,(0x39,),1,lhs)
    elif lhs[0]:_ins(c,(0x3b,),lhs[1],rhs)
    elif rhs[0]:_ins(c,(0x39,),rhs[1],lhs)
    else:
        c.gload(l.a[0],1);_ins(c,(0x3b,),1,rhs)
    _ins(c,(0x0f,0x40+CC_SIGN[op]),0,_reg(2))
    _ins(c,(0x01,),0,dest)
    c.hit('branchless_integer_updates')
    return True
