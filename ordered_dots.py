"""One non-trapping span guard per input to a strict binary64 dot-product loop.

Address expressions are affine under wrapping i64 arithmetic. Speculate only
the two contiguous read spans; every failed probe executes the original
checked loop. The fast loop does the original sequence of scalar mul/add or
mul/sub operations, with the original operand order and rounding at each op.
"""
from buffer_ranges import _Probe, _pure_limit
from buffer_runtime import MAX_BUFFER
from native_x64 import A, B, E, L, NE, s32
from optimizer import reads
from integer_registers import _group_imm


def _delta(x, steps):
    """Constant change of an address per iteration (mod 2**64)."""
    if x.typ != 'i':
        return None
    op,a=x.op,x.a
    if op=='int':
        return 0
    if op=='var':
        return steps.get(a[0],0)
    if op=='neg':
        v=_delta(a[0],steps)
        return None if v is None else -v
    if op not in ('+','-','*'):
        return None
    l,r=(_delta(i,steps) for i in a)
    if l is None or r is None:
        return None
    if op=='+':return l+r
    if op=='-':return l-r
    if not l and not r:return 0
    if a[0].op=='int':return a[0].a[0]*r
    if a[1].op=='int':return a[1].a[0]*l
    return None


def plan(cond,body):
    if cond.op!='<' or cond.a[0].op!='var' or cond.a[0].typ!='i' or not _pure_limit(cond.a[1]):
        return None
    i,limit=cond.a[0].a[0],cond.a[1]
    stmts=body.a[0]
    if not 2<=len(stmts)<=5 or stmts[0].op!='set':
        return None
    acc,s=stmts[0].a
    if (s.typ!='d' or s.op not in ('+','-') or s.a[0].op!='var' or s.a[0].a[0]!=acc
            or s.a[1].op!='*' or s.a[1].typ!='d'):
        return None
    streams=[]
    for v in s.a[1].a:
        if v.op!='sys' or v.a[0]!=16 or v.a[1][0].op!='var':return None
        streams.append((v.a[1][0].a[0],v.a[1][1]))
    steps={}
    for stmt in stmts[1:]:
        if stmt.op!='set':return None
        k,x=stmt.a
        if (k==acc or k in steps or x.typ!='i' or x.op!='+' or x.a[0].op!='var'
            or x.a[0].a[0]!=k or x.a[1].op!='int' or x.a[1].a[0] not in (1,2,4,8)):
            return None
        steps[k]=x.a[1].a[0]
    if i not in steps or reads(limit)&(set(steps)|{acc}):return None
    if any(h in steps or h==acc or _delta(offset,steps)!=8 for h,offset in streams):return None
    return i,limit,steps,acc,streams,s.op


def _scalar(c, displacement, sub):
    m=c.m
    # XMM0 = left term, then rounded product; XMM4 = ordered running sum.
    # Legacy scalar MOVSD/MULSD allow unaligned addresses. No aligned loads,
    # reassociation, contraction, or AVX assumptions even in the unrolled body.
    mod=0 if not displacement else 0x40
    for op,r in ((0x10,10),(0x59,11)):
        m.raw(bytes((0xf2,0x41,0x0f,op,mod|(r&7))))
        if displacement:m.raw(bytes((displacement,)))
    c.sse('f2',0x5c if sub else 0x58,4,0)


def emit(c,cond,body):
    if (not c.ordered_dots or c.target!='linux-x64' or c.freestanding or
        c.runtime_ops & {21,22,23} or getattr(c,'_proved_span',None) or getattr(c,'_indexed_records',None)):
        return False
    p=plan(cond,body)
    if p is None:return False
    i,limit,steps,acc,streams,op=p
    m=c.m
    slow,end,bulk,tail,left=(m.new() for _ in range(5))
    c.compare_branch(cond,end,False)    # Empty loops must not even probe.
    c.gload(i,0);m.code('48 85 c0');m.branch(L,slow)
    c.expr(limit);m.code('48 3d');m.raw(s32(MAX_BUFFER));m.branch(A,slow)
    c.gload(i,1);m.code('48 29 c8')    # positive, bounded by MAX_BUFFER
    step=steps[i]
    if step!=1:
        _group_imm(c,0,0,step-1)
        m.code('48 c1 e8');m.raw(bytes((step.bit_length()-1,)))
    # Save all values that must survive evaluating an invariant expression or
    # probing another handle. No fast-path source writes occur before both prove.
    trip=c.allocate(4);ptr0,ptr1,ofs=trip+1,trip+2,trip+3
    c.reg_frame(0,trip,True)
    for (h,x),ptr in zip(streams,(ptr0,ptr1)):
        c.expr(x);c.reg_frame(0,ofs,True)
        c.gload(h,7);_Probe(c,slow).check_body()   # data=rax, bytes=rdx
        c.reg_frame(1,ofs,False)
        m.code('48 39 d1');m.branch(A,slow)        # unsigned offset <= length
        m.code('48 29 ca')                        # available bytes (nonnegative)
        c.reg_frame(8,trip,False);m.code('49 c1 e0 03')
        m.code('4c 39 c2');m.branch(B,slow)        # available >= 8*trip
        m.code('48 01 c8');c.reg_frame(0,ptr,True)
    c.reg_frame(10,ptr0,False);c.reg_frame(11,ptr1,False)
    c.reg_frame(9,trip,False);c.fget(acc,4)
    # Eight original iterations per branch. Keeping each MULSD/ADDSD pair in
    # source order also preserves the first possible unmasked IEEE exception.
    c.move_reg(9,8);m.code('49 c1 e8 03');m.branch(E,tail)
    m.label(bulk)
    for d in range(0,64,8):_scalar(c,d,op=='-')
    _group_imm(c,0,10,64);_group_imm(c,0,11,64);_group_imm(c,5,8,1)
    m.branch(NE,bulk)
    m.label(tail);_group_imm(c,4,9,7);m.branch(E,left)
    remainder=m.new();m.label(remainder);_scalar(c,0,op=='-')
    _group_imm(c,0,10,8);_group_imm(c,0,11,8);_group_imm(c,5,9,1);m.branch(NE,remainder)
    m.label(left);c.fput(acc,4)
    # Restore every source induction, even if used after this loop. Addition
    # wraps exactly as the scalar source for non-controlling cursors.
    for k,n in steps.items():
        c.reg_frame(1,trip,False)
        if n!=1:
            m.code('48 c1 e1');m.raw(bytes((n.bit_length()-1,)))
        c.gload(k,0);m.code('48 01 c8');c.gsave(k,0)
    c.free(4);m.jump(end)
    m.label(slow)
    c._skip_span_proof=True
    try:c.loop(cond,body)
    finally:c._skip_span_proof=False
    m.label(end);c.hit('ordered_dot_loops');c.hit('ordered_dot_proved_streams',2)
    return True
