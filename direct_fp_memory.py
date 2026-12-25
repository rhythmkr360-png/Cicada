"""Keep checked binary64 memory traffic in XMM registers.

No unchecked pointers in source or changed handle/access semantics. Pure
offset/value trees need neither an offset stack temporary nor a roundtrip
through a general-purpose register for the floating bits.
"""
from native_x64 import AE,NE
from integer_registers import _ins,schedule
from runtime_x64 import Runtime

def emit(c,x,dest=None):
    if (not c.direct_fp_memory or not c.inline_buffers or not c.register_arithmetic
            or getattr(c,'_fixed_buffer_region',None) or getattr(c,'_proved_span',None)
            or getattr(c,'_indexed_records',None) or c.runtime_ops&{21,22,23}):
        return False
    if x.op!='sys':return False
    op,args=x.a
    if op not in (16,17) or (dest is None)!=(op==17):return False
    h,offset=args[:2]
    if h.op!='var' or not schedule(offset,{}):return False
    write=op==17
    if write and not c.fsafe(args[2]):return False
    slot=h.a[0];m=c.m
    # Handle is a pure unchanging scalar. The offset is evaluated before
    # the value, just as in the old emitter. Its wrapping integer tree
    # cannot call, trap, or alter the FP environment.
    c.expr(offset)
    if write:
        c.move_reg(0,6)
        v=args[2]
        if v.op=='var' and v.a[0] in c.fp_regs:dest=c.fp_regs[v.a[0]]
        else:
            # Only scalar SSE trees are accepted; they cannot touch RSI
            # (the induction table emitter uses R10/R11 instead).
            dest=0;c.fexpr(v,dest)
    if slot in c.eager_descriptors:
        d=c.eager_descriptors[slot]
        idx=6 if write else 0
        _ins(c,(0x3b,),idx,(False,d.word_end));m.branch(AE,d.fault)
        c.reg_frame(7,d.base,False);base=7
        c.hit('eager_descriptor_accesses')
        c.hit('buffer_slice_cached_accesses')
    else:
        if not write:c.move_reg(0,6)
        idx=6;base=0;rt=Runtime(c)
        if slot in c.slice_cache:
            bs,ls=c.slice_cache[slot]
            ready=m.new();c.reg_frame(0,bs,False)
            m.code('48 85 c0');m.branch(NE,ready)
            c.load_slot(slot,7);rt.check_body();c.reg_frame(0,bs,True);c.reg_frame(2,ls,True)
            m.label(ready);c.reg_frame(2,ls,False)
            c.hit('buffer_slice_cached_accesses')
        else:
            c.load_slot(slot,7);rt.check_body()
        rt.access_bounds(True)
    # MOVSD copies the exact 64 bits, including signed zero, denormals and
    # signalling NaN payloads, without executing FP arithmetic.
    start=m.pos();m.code('f2')
    rex=0x40|(4 if dest>=8 else 0)|(2 if idx>=8 else 0)|(1 if base>=8 else 0)
    if rex!=0x40:m.raw(bytes((rex,)))
    m.raw(bytes((0x0f,0x11 if write else 0x10,0x04|((dest&7)<<3),((idx&7)<<3)|(base&7))))
    if m.spill_ops is not None:
        from machine_spills import record
        record(m,start,use=1<<dest if write else 0,defs=0 if write else (1<<dest)|(1<<(dest+16)))
    if write:m.code('31 c0')
    c.hit('inlined_checked_buffer_accesses')
    c.hit('direct_fp_stores' if write else 'direct_fp_loads')
    return True
