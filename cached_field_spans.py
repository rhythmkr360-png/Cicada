"""Check a descriptor-backed group of nearby scalar field reads once.

A group contains only local assignments from a single invariant handle and a
single unchanged offset local (or constants). Computing the union span does
not move any memory access past a store, branch, print, or trapping expression.
"""
from native_x64 import A,B,NE
from runtime_x64 import Runtime
from integer_registers import _group_imm


def location(x):
    if x.op=='int':return None,x.a[0]
    if x.op=='var':return x.a[0],0
    if x.op not in ('+','-'):return None
    lhs,rhs=x.a
    if x.op=='+' and lhs.op=='int':lhs,rhs=rhs,lhs
    if lhs.op=='var' and rhs.op=='int':
        d=rhs.a[0] if x.op=='+' else -rhs.a[0]
        if -(1<<31)<=d<(1<<31):return lhs.a[0],d
    return None


def field(stmt):
    if stmt.op not in ('decl','set'):return None
    dest,x=stmt.a[0],stmt.a[-1]
    if x.op!='sys' or x.a[0] not in (2,7,16):return None
    op,(h,off)=x.a
    if h.op!='var':return None
    loc=location(off)
    if loc is None:return None
    index,d=loc
    if dest in (index,h.a[0]):return None
    return h.a[0],index,d,dest,op


def emit(c,stmts,i):
    if (not c.cached_field_spans or not (c.slice_cache or c.eager_descriptors)
            or getattr(c,'_proved_span',None) or getattr(c,'_indexed_records',None)
            or getattr(c,'_fixed_buffer_region',None)):
        return 0
    f=field(stmts[i])
    if f is None or not c.has_buffer_descriptor(f[0]):return 0
    h,index=f[:2];fields=[];lo=hi=f[2]
    for st in stmts[i:i+16]:
        p=field(st)
        if p is None or p[:2]!=(h,index):break
        d,dst,op=p[2:];left=min(lo,d);right=max(hi,d+(1 if op==2 else 8))
        if right-left>128:break
        lo,hi=left,right;fields.append((d,dst,op))
    if len(fields)<3 or len({d for d,_,_ in fields})<2:return 0

    m=c.m;need=hi-lo
    if h in c.slice_cache:
        # A lazy descriptor is read/filled at the first actual use, so a
        # zero-trip loop and an untaken branch cannot introduce a fault.
        bs,ls=c.slice_cache[h]
        ready=m.new();c.reg_frame(0,bs,False);m.code('48 85 c0');m.branch(NE,ready)
        c.load_slot(h,7);Runtime(c).check_body()
        c.reg_frame(0,bs,True);c.reg_frame(2,ls,True)
        m.label(ready);c.move_reg(0,7);c.reg_frame(2,ls,False)
        fault=c.trap('buffer access out of bounds')
    else:
        desc=c.eager_descriptors[h];fault=desc.fault
        c.reg_frame(7,desc.base,False)
        if desc.byte_end is not None:
            c.reg_frame(2,desc.byte_end,False)
        else:
            # Word-only descriptors use max(0, length-7). Since the group
            # contains at least one word, subtracting need-7 is equivalent.
            c.reg_frame(2,desc.word_end,False);need-=7

    _group_imm(c,5,2,need);m.branch(B,fault)
    if index is None:m.imm(lo,6)
    else:
        c.load_slot(index,6)
        if lo:_group_imm(c,0,6,lo)
    # Treat (index + lowest displacement) as an unsigned, wrapping i64.
    # If this low address is valid, adding at most 127 cannot wrap:
    # live lengths are capped at MAX_BUFFER (64 MiB). If it is invalid,
    # an actual member at that lowest address would have trapped.
    m.code('48 39 d6');m.branch(A,fault);m.code('48 01 f7')
    for d,dst,op in fields:
        delta=d-lo
        fp=op==16 and dst in c.fp_regs
        r=c.fp_regs[dst] if fp else c.registers.get(dst,0)
        if fp:m.code('f2')
        c.rex(r,7,not fp and op!=2)
        m.raw(b'\x0f\x10' if fp else b'\x0f\xb6' if op==2 else b'\x8b')
        m.raw(bytes(((0x40 if delta else 0)|((r&7)<<3)|7,)))
        if delta:m.raw(bytes((delta,)))
        if not fp and dst not in c.registers:c.gsave(dst,r)
    c.hit('cached_field_spans')
    c.hit('cached_field_reads',len(fields))
    c.hit('inlined_checked_buffer_accesses',len(fields))
    c.hit('buffer_slice_cached_accesses',len(fields))
    return len(fields)
