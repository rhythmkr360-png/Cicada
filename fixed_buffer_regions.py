"""Version a short immutable-handle region on an exact fixed byte span.

Probe only metadata. A failed probe executes the original checked statements;
a successful probe shares the stable pointer, but never moves a load/store.
Unknown operations and any possibility of metadata mutation are barriers.
"""
from dataclasses import dataclass

from buffer_runtime import MAX_BUFFER
from buffer_ranges import _Probe
from native_x64 import A,B,s32
from optimizer import children,walk

# No residual call or loop, allocation, release, resize, I/O, or foreign code.
# Inline scalar bodies are inspected in full instead of assuming purity.
KNOWN=frozenset(('block','decl','set','return','if','callstmt','inline',
                 'sys','int','float','bool','var','cast','neg','not','sqrt',
                 'induction_lut','+','-','*','/','%','==','!=','<','<=','>','>=','&&','||'))
SAFE_SYS=frozenset((1,2,3,7,8,10,16,17))
FIXED_SYS=frozenset((2,3,7,8,16,17))
MAX_STATEMENTS=24
MAX_NODES=240
MAX_MODULE_NODES=4096

@dataclass(frozen=True)
class Access:
    op:int
    offset:int
    width:int

@dataclass(frozen=True)
class Piece:
    nodes:int
    writes:set
    byhandle:dict

@dataclass(frozen=True)
class Plan:
    end:int
    handle:int
    high:int
    nodes:int
    accesses:dict
    minimum:int

def inspect(stmt):
    byhandle={};writes=set();count=0
    for n in walk(stmt):
        count+=1
        if count>MAX_NODES or n.op not in KNOWN:return None
        if n.op in ('decl','set'):writes.add(n.a[0])
        if n.op!='sys':continue
        op,args=n.a
        if op not in SAFE_SYS:return None
        if op not in FIXED_SYS:continue
        h,offset=args[:2]
        width=1 if op in (2,3) else 8
        if h.op!='var' or offset.op!='int' or not 0<=offset.a[0]<=MAX_BUFFER-width:continue
        byhandle.setdefault(h.a[0],{})[id(n)]=Access(op,offset.a[0],width)
    return Piece(count,writes,byhandle)

def minimum(node,accesses):
    """Lower bound on accesses before the earliest normal exit of this tree.

    A return within an inline expression exits only that inline, while an
    outer return terminates the enclosing block. The RHS of a short circuit
    is optional. This is a profitability heuristic, not a safety proof.
    """
    op,a=node.op,node.a
    if op=='inline':return minimum(a[0],accesses)[0],False
    if op=='block':
        low=0
        for s in a[0]:
            n,exits=minimum(s,accesses);low+=n
            if exits:return low,True
        return low,False
    if op=='if':
        cond=minimum(a[0],accesses)[0];l,le=minimum(a[1],accesses);r,re=minimum(a[2],accesses)
        return cond+min(l,r),le or re
    if op=='return':return minimum(a[0],accesses)[0],True
    if op in ('&&','||'):return minimum(a[0],accesses)[0],False
    return int(id(node) in accesses)+sum(minimum(x,accesses)[0] for x in children(node)),False

def plan(c,stmts,start):
    first=inspect(stmts[start])
    if first is None:return None
    # Don't open a descriptor before the first relevant statement. Restrict
    # candidates to a small number of handle locals visible at that site.
    handles=[h for h in first.byhandle if h not in first.writes and not c.has_buffer_descriptor(h)][:3]
    if not handles:return None
    pieces=[first]
    for s in stmts[start+1:start+MAX_STATEMENTS]:
        p=inspect(s)
        if p is None:break
        pieces.append(p)
    best=None
    for h in handles:
        accesses={};nodes=0;low=0
        for i,p in enumerate(pieces):
            if h in p.writes or nodes+p.nodes>MAX_NODES:break
            matches=p.byhandle.get(h,{})
            accesses.update(matches);nodes+=p.nodes
            n,exits=minimum(stmts[start+i],matches);low+=n
            if matches and low>=3:
                high=max(v.offset+v.width for v in accesses.values())
                cand=Plan(start+i+1,h,high,nodes,dict(accesses),low)
                if best is None or (cand.minimum,len(cand.accesses),-cand.nodes)>(best.minimum,len(best.accesses),-best.nodes):
                    best=cand
            if exits:break
    return best

def _mem(c,code,base,reg,offset):
    mod=0 if not offset else 0x40 if offset<128 else 0x80
    c.m.raw(bytes((*code,mod|((reg&7)<<3)|base)))
    if mod==0x40:c.m.raw(bytes((offset,)))
    elif mod:c.m.raw(s32(offset))

def emit_access(c,x):
    context=getattr(c,'_fixed_buffer_region',None)
    if context is None:return False
    base,accesses=context
    p=accesses.get(id(x))
    if p is None:return False
    op,offset=p.op,p.offset
    if op in (3,8,17):
        # Handle/offset are effect-free and span-checked, but the store
        # value (including any nested access) must still be evaluated now.
        c.expr(x.a[1][2])
        if op==3:
            c.m.code('48 3d ff 00 00 00');c.m.branch(A,c.trap('byte out of range'))
        c.reg_frame(1,base,False)
        _mem(c,(0x88,) if op==3 else (0x48,0x89),1,0,offset)
        if op==17:c.m.code('31 c0')
    else:
        c.reg_frame(0,base,False)
        _mem(c,(0x0f,0xb6) if op==2 else (0x48,0x8b),0,0,offset)
    c.hit('fixed_buffer_region_accesses')
    return True

def emit_float(c,x,dst):
    context=getattr(c,'_fixed_buffer_region',None)
    if context is None:return False
    base,accesses=context;p=accesses.get(id(x))
    if p is None or p.op!=16:return False
    c.reg_frame(0,base,False)
    code=(0xf2,0x44,0x0f,0x10) if dst>=8 else (0xf2,0x0f,0x10)
    _mem(c,code,0,dst,p.offset)
    c.hit('fixed_buffer_region_accesses')
    return True

def emit(c,stmts,start):
    if (c.opt!='3' or not c.inline_buffers or not c.hoist_buffer_ranges or c.win or c.freestanding
            or not c.runtime_ops&FIXED_SYS or c.runtime_ops&{21,22,23}
            or getattr(c,'_fixed_buffer_region',None)
            or getattr(c,'_skip_fixed_buffer_region',False)
            or getattr(c,'_proved_span',None) or getattr(c,'_indexed_records',None)
            or getattr(c,'_skip_span_proof',False)
            or getattr(c,'_fixed_buffer_region_nodes',0)>=MAX_MODULE_NODES):
        return 0
    p=plan(c,stmts,start)
    if p is None or getattr(c,'_fixed_buffer_region_nodes',0)+p.nodes>MAX_MODULE_NODES:return 0
    c._fixed_buffer_region_nodes=getattr(c,'_fixed_buffer_region_nodes',0)+p.nodes
    m=c.m;slow,end=m.new(),m.new();base=c.allocate()
    c.load_slot(p.handle,7)
    _Probe(c,slow).check_body()
    m.code('48 81 fa');m.raw(s32(p.high));m.branch(B,slow)
    c.reg_frame(0,base,True)
    region=stmts[start:p.end]
    c._fixed_buffer_region=(base,p.accesses)
    try:c.statements(region)
    finally:c._fixed_buffer_region=None
    m.jump(end);m.label(slow)
    c._skip_fixed_buffer_region=True
    try:c.statements(region)
    finally:c._skip_fixed_buffer_region=False
    m.label(end);c.free()
    c.hit('fixed_buffer_regions')
    c.hit('fixed_buffer_region_nodes',p.nodes)
    return p.end-start
