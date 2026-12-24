"""Hoist checked accesses for fixed-size records mapped through one or two buffers.

Only performs speculation whose failure returns to the original checked loop.
Buffer bases, not contents, are reused; aliases keep statement order.
"""
from native_x64 import A,L,s32
from optimizer import walk,writes,reads
from buffer_runtime import MAX_BUFFER
from buffer_ranges import _bump,_record_offset,_pure_limit,_Probe


def _exit_inline(node):
    """A syntactically inlined, unconditionally terminating exit helper."""
    if node.op!='inline':
        return False
    seq=node.a[0].a[0]
    return (len(seq)==2 and seq[0].op=='callstmt' and seq[0].a[0].op=='sys'
            and seq[0].a[0].a[0]==14 and seq[0].a[0].a[1][0].op=='int'
            and seq[1].op=='return' and seq[1].a[0].op=='int')


def plan(cond, body):
    if cond.op!='<' or cond.a[0].typ!='i' or cond.a[0].op!='var' or not _pure_limit(cond.a[1]):
        return None
    i=cond.a[0].a[0]; stmts=body.a[0]
    if not 3<=len(stmts)<=64 or _bump(stmts[-1],i)!=1:
        return None
    first=stmts[0]
    if first.op not in ('decl','set') or first.a[-1].op!='*':
        return None
    pos=first.a[0]; v,k=first.a[-1].a
    if v.op=='int':v,k=k,v
    if pos==i or v.op!='var' or v.a[0]!=i or k.op!='int' or not 1<=k.a[0]<=512:
        return None
    step=k.a[0]
    changed=writes(body)
    if reads(cond.a[1])&changed or any(writes(s)&{i,pos} for s in stmts[1:-1]):
        return None
    nodes=list(walk(body))
    if len(nodes)>260:return None
    # No operation can free/resize a buffer or clobber live pointer registers.
    # Exit-only inlines are terminal and execute only in their original branch.
    allowed_returns={id(n.a[0].a[0][1]) for n in nodes if _exit_inline(n)}
    spans={}; members={}
    for n in nodes:
        if (n.op in ('bytes','call','while','print') or n.op=='inline' and not _exit_inline(n)
            or n.op=='return' and id(n) not in allowed_returns):
            return None
        if n.op!='sys':continue
        op,args=n.a
        if op==14 and args[0].op=='int':continue
        if op not in (2,3,7,8,16,17) or args[0].op!='var':
            return None
        h=args[0].a[0]; loc=_record_offset(args[1])
        if h in changed or loc is None or loc[0]!=pos or loc[1]>127:
            return None
        width=1 if op in (2,3) else 8
        spans[h]=max(spans.get(h,0),loc[1]+width)
        members[id(n)]=(h,loc[1])
    if not 1<=len(spans)<=2 or len(members)<2:return None
    return i,pos,step,spans,members


def emit(c,cond,body):
    if getattr(c,'_indexed_records',None) or getattr(c,'_proved_span',None):
        return False
    p=plan(cond,body)
    if p is None:return False
    i,pos,step,spans,members=p
    m=c.m
    end,slow,again=m.new(),m.new(),m.new()
    c.compare_branch(cond,end,False)
    # Reject negative starts and huge limits only on the speculative branch.
    # A successful guard bounds every affine operation far below INT64_MAX.
    c.gload(i,0);m.code('48 85 c0');m.branch(L,slow)
    c.expr(cond.a[1]);m.code('48 3d');m.raw(s32(MAX_BUFFER));m.branch(A,slow)
    m.code('48 ff c8 48 69 c0');m.raw(s32(step))
    frames=c.allocate(1+len(spans));c.reg_frame(0,frames,True)
    regs={h:r for h,r in zip(spans,(11,10))}
    for j,(h,span) in enumerate(spans.items()):
        c.gload(h,7);_Probe(c,slow).check_body()
        c.reg_frame(0,frames+1+j,True)
        c.reg_frame(1,frames,False)
        m.code('48 81 c1');m.raw(s32(span))
        m.code('48 39 d1');m.branch(A,slow)
    for j,r in enumerate(regs.values()):
        c.reg_frame(r,frames+1+j,False)
    c._indexed_records={key:(regs[h],pos,disp) for key,(h,disp) in members.items()}
    try:
        m.label(again)
        c.block(body)
        c.compare_branch(cond,again,True)
    finally:
        c._indexed_records=None
    m.jump(end);m.label(slow)
    c._skip_span_proof=True
    try:
        c.loop(cond,body)
    finally:
        c._skip_span_proof=False
    m.label(end);c.free(1+len(spans))
    c.hit('checked_indexed_record_loops')
    c.hit('checked_indexed_record_accesses',len(members))
    return True
