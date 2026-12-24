"""Speculate immutable buffer *metadata*, never a read or a write, across loops.

On an invalid handle install (null,zero) instead of taking a trap. Every byte
or word access still performs an unsigned bounds check at its source position.
Its shared cold edge chooses the original error using that null sentinel.
"""
from dataclasses import dataclass

from native_x64 import A, AE, E
from integer_registers import _ins
from buffer_ranges import _Probe

@dataclass(frozen=True)
class Descriptor:
    base: int
    byte_end: int | None
    word_end: int | None
    fault: str
    slots: int


def open_descriptor(c, handle, ops):
    """Probe a handle non-observably; return frame locations for the body."""
    m=c.m
    raw_needed=bool(ops & {1,2,3})
    wide_needed=bool(ops & {7,8,16,17})
    # Store (data, max_exclusive_byte_start, max_exclusive_word_start).
    # If a class is unused it needs no slot.
    slots=1+raw_needed+wide_needed
    base=c.allocate(slots)
    raw=base+1 if raw_needed else None
    wide=base+1+raw_needed if wide_needed else None
    invalid,ready,fault=m.new(),m.new(),m.new()
    c.load_slot(handle,7)
    _Probe(c,invalid).check_body()  # rax=data, rdx=length of a live buffer
    m.jump(ready)
    m.label(invalid);m.code('31 c0 31 d2')
    m.label(ready)
    c.reg_frame(0,base,True)
    if raw is not None:
        c.reg_frame(2,raw,True)
    if wide is not None:
        # max(0,len-7) is an exclusive bound for *complete* 8-byte words.
        m.code('48 8d 4a f9 31 f6 48 83 fa 07 48 0f 42 ce')
        c.reg_frame(1,wide,True)
    c.hit('eager_buffer_descriptors')
    return Descriptor(base,raw,wide,fault,slots)

def cold(c, info):
    # Invalid handle must win over out-of-bounds/byte value errors on the
    # first actual access only. A zero-size *valid* buffer has non-null data.
    c.m.label(info.fault)
    c.reg_frame(0,info.base,False)
    c.m.code('48 85 c0');c.m.branch(E,c.trap('invalid buffer handle'))
    c.m.jump(c.trap('buffer access out of bounds'))

def emit(c,x,info):
    m=c.m;op,args=x.a
    base,raw,wide,fault=info.base,info.byte_end,info.word_end,info.fault
    if op==1:
        c.reg_frame(0,base,False)
        m.code('48 85 c0');m.branch(E,c.trap('invalid buffer handle'))
        c.reg_frame(0,raw,False)
        c.hit('eager_descriptor_lengths');return
    word=op in (7,8,16,17)
    write=op in (3,8,17)
    # Respect the language's left-to-right order even on an invalid handle:
    # nested operations in the offset or value may have effects or trap first.
    c.expr(args[1])
    if write:
        if args[2].op in ('var','int','bool','float'):
            c.move_reg(0,6)
            c.expr(args[2])
        else:
            tmp=c.allocate();m.save(tmp)
            c.expr(args[2])
            c.reg_frame(6,tmp,False);c.free()
    # cmp rax/rsi, [rbp + bound]; jae rejects negatives, empty descriptors
    # and partial words without computing an overflowing end address.
    _ins(c,(0x3b,),6 if write else 0,(False,wide if word else raw))
    m.branch(AE,fault)
    if write and not word:
        m.code('48 3d ff 00 00 00');m.branch(A,c.trap('byte out of range'))
    c.reg_frame(7,base,False)
    if write:
        m.code('48 89 04 37' if word else '88 04 37')
        if op==17:m.code('31 c0')
    else:
        m.code('48 8b 04 07' if word else '0f b6 04 07')
    c.hit('eager_descriptor_accesses')
