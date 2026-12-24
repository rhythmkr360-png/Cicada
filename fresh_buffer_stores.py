"""Use a successfully checked allocation's result for its pure initial stores.

Every allocation and release remains a real checked runtime operation. A
constant byte size and consecutive fixed-offset writes with scalar leaf values
prove that no store in this run can invalidate the newly allocated handle or
fail a bounds/value check. Stop before any unproved statement.
"""
from buffer_runtime import MAX_BUFFER
from native_x64 import s32

def leaf(x):
    if x.op in ('int','bool','float','var'):return True
    return (x.op=='cast' and x.a[0]=='i' and x.a[1].typ=='b'
            and x.a[1].op in ('bool','var'))

def plan(stmts,start):
    alloc=stmts[start]
    if alloc.op not in ('decl','set'):return None
    h=alloc.a[0];init=alloc.a[-1]
    if init.op!='sys' or init.a[0]!=0:return None
    size=init.a[1][0]
    if size.op!='int' or not 1<=size.a[0]<=MAX_BUFFER:return None
    found=[]
    for s in stmts[start+1:]:
        if s.op!='callstmt':break
        op=s.a[0]
        if op.op!='sys' or op.a[0] not in (3,8,17):break
        k,args=op.a;ref,offset,value=args
        if ref.op!='var' or ref.a[0]!=h or offset.op!='int':break
        width=1 if k==3 else 8
        at=offset.a[0]
        if not 0<=at<=size.a[0]-width or not leaf(value):break
        # Byte stores validate the value before writing, unlike words.
        if k==3 and not (value.op=='int' and 0<=value.a[0]<=255):break
        found.append((k,at,value))
    if len(found)<2:return None
    return h,init,found

def store(c,op,at,v):
    # MOV/MOVSD only: no floating arithmetic or conversion, including for
    # signaling NaN, signed zero, and subnormal bits.
    if op==17:
        reg=c.fp_regs.get(v.a[0]) if v.op=='var' else None
        if reg is None:c.fexpr(v,0);reg=0
        code=(0xf2,0x41|(4 if reg>=8 else 0),0x0f,0x11)
    else:
        reg=c.registers.get(v.a[0]) if v.op=='var' and op==8 else None
        if reg is None:c.expr(v);reg=0
        code=(0x49|(4 if reg>=8 else 0),0x89) if op==8 else (0x41,0x88)
    mod=0 if at==0 else 0x40 if at<128 else 0x80
    c.m.raw(bytes((*code,mod|((reg&7)<<3)|3)))
    if mod==0x40:c.m.raw(bytes((at,)))
    elif mod:c.m.raw(s32(at))

def emit(c,stmts,start):
    if (c.opt!='3' or not c.inline_buffers or c.win or c.freestanding
            or c.runtime_ops&{21,22,23}
            or getattr(c,'_proved_span',None) or getattr(c,'_indexed_records',None)):
        return 0
    p=plan(stmts,start)
    if p is None:return 0
    h,init,stores=p
    if c.has_buffer_descriptor(h):return 0
    # rt:0 returns a new live handle in RAX and its table entry in R11.
    # The ordinary typed call wrapper's FP restores touch only XMMs/RBP.
    c.expr(init);c.save_slot(h)
    c.m.code('4d 8b 1b')  # mov r11, [r11] (new data pointer)
    for op,offset,v in stores:store(c,op,offset,v)
    c.hit('fresh_buffer_store_groups')
    c.hit('fresh_buffer_stores',len(stores))
    return 1+len(stores)
