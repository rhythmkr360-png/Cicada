"""Opt-in parallelization of whole, statically independent record reductions.

Only normal -O3 Linux/x64 programs are eligible. Regular Niral functions
perform all arithmetic on both paths. The runtime only hands them disjoint
record ranges and propagates the submitting thread's SSE environment.
"""
from copy import deepcopy
from dataclasses import dataclass, replace
from buffer_runtime import MAX_BUFFER
from buffer_ranges import _Probe, _bump
from native_x64 import E,NE,A,B,s32
from optimizer import walk
from row_tiles import shape
from runtime_x64 import Runtime

REGS=(7,6,2,1,8,9)
BASE,CSR,FLAGS=8,3,2     # context at [rbp-72], params +0..32, CSR +40, flags +48
def affine(x,indices):
    """Exact integer affine form. No wrap possible on an accepted batch domain."""
    if x.typ!='i':return
    if x.op=='int':return (x.a[0],0,0,0)
    if x.op=='var':
        if x.a[0] not in indices:return
        return (0,*(int(i==x.a[0]) for i in indices))
    if x.op=='neg':
        v=affine(x.a[0],indices);return tuple(-a for a in v) if v else None
    if x.op not in ('+','-','*'):return
    left,right=(affine(n,indices) for n in x.a)
    if not left or not right:return
    if x.op=='+':return tuple(a+b for a,b in zip(left,right))
    if x.op=='-':return tuple(a-b for a,b in zip(left,right))
    if not any(left[1:]):return tuple(left[0]*v for v in right)
    if not any(right[1:]):return tuple(right[0]*v for v in left)

@dataclass
class Plan:
    count:int
    record:int
    # handle argument, set of (row stride, exclusive high byte inside row)
    spans:dict
    written:set
    products:int

def analyze(f):
    if (f.id<=0 or f.test or f.body.op!='block' or f.ret!='i' or len(f.args)>5
            or any(t!='i' for t in f.args)):return
    body=f.body.a[0]
    if len(body)!=3 or body[-1].op!='return' or body[-1].a[0].op!='int':return
    init,outer,_=body
    if init.op!='decl' or init.a[-1].op!='int' or init.a[-1].a[0]!=0 or outer.op!='while':return
    row=init.a[0];cond,seq=outer.a
    if (row<len(f.args) or cond.op!='<' or any(a.op!='var' for a in cond.a)
            or cond.a[0].a[0]!=row):return
    count=cond.a[1].a[0]
    if not 0<=count<len(f.args):return
    stmts=seq.a[0]
    if not 3<=len(stmts)<=17 or len(stmts)%2!=1 or _bump(stmts[-1],row)!=1:return
    spans={};written=set();products=0
    for t in range(0,len(stmts)-1,2):
        begin,loop=stmts[t:t+2]
        if loop.op!='while' or begin.op not in ('decl','set') or begin.a[-1].op!='int' or begin.a[-1].a[0]!=0:return
        p=shape(*loop.a)
        if (not p or p.bound.op!='int' or not 1<=p.bound.a[0]<=16384 or begin.a[0]!=p.row
                or len({row,p.row,p.k,p.acc})!=4 or min(p.row,p.k,p.acc)<len(f.args)):return
        # The initialization, inner scalar loop and optional clamp are exactly
        # those checked by row_tiles.shape. No other mutations/calls or errors.
        m=p.bound.a[0];products+=m*p.width
        def add(s,last_k):
            h,offset,_=s
            if not 0<=h<len(f.args) or h==count:return False
            co=affine(offset,(row,p.row,p.k))
            if not co or min(co)<0 or max(co)>MAX_BUFFER:return False
            base,rec,js,ks=co;high=base+js*(m-1)+ks*last_k+8
            if high>MAX_BUFFER:return False
            spans.setdefault(h,set()).add((rec,high));return True
        if not all(add(s,p.width-1) for s in p.streams):return
        if isinstance(p.bias,tuple) and not add(p.bias,0):return
        if not add(p.dst,0):return
        written.add(p.dst[0])
    # All reads AND writes of the same mutable handle stay inside a single
    # record's exclusive slab. Cross-argument aliases are checked at runtime.
    for h in written:
        ss=spans[h];strides={n for n,_ in ss}
        if len(strides)!=1 or any(hi>n for n,hi in ss):return
    return Plan(count,row,spans,written,products)

def eligible(c):
    return (c.batch_workers>1 and c.opt=='3' and c.target=='linux-x64'
        and not c.freestanding and c.inline_buffers and c.hoist_buffer_ranges and c.row_tiles
        and c.ordered_dots and not c.runtime_ops & {21,22,23})

def shard(f,p):
    # Replace the local initializing record=0 with an extra incoming argument.
    # A callee takes <=6 GPR arguments. Preserve unrelated source slot numbers.
    b=deepcopy(f.body);start=len(f.args)
    mx=max((n.a[0] for n in walk(b) if n.op in ('var','set','decl')),default=start)+1
    for x in walk(b):
        if x.op in ('var','set','decl'):
            k=x.a[0];k=start if k==p.record else mx if k==start else k
            x.a=(k,*x.a[1:])
    b.a=(b.a[0][1:],)
    return replace(f,id=-(2*f.id+2),args=f.args+'i',body=b)

def csr(r,slot,load=False):
    # STMXCSR /3, LDMXCSR /2 with RBP + signed disp32.
    r.code('0f ae '+('95' if load else '9d'));r.m.raw(s32(-8*(slot+1)))

def emit_function(c,f,p):
    m=c.m;r=Runtime(c);slow=m.new();serial=-(2*f.id+1);part=shard(f,p)
    rt='records_'+str(f.id)
    m.label('fn:'+str(f.id));r.frame(rt,24)
    for i in range(len(f.args)):r.save(BASE-i,REGS[i])
    # Use a power-of-two grain to avoid integer division. This is a
    # cost estimate, not a promise about CPU availability or speed.
    grain=1<<(((262144+p.products-1)//p.products)-1).bit_length()
    minimum=c.batch_min_records or (2*grain)
    r.load(BASE-p.count);r.code('48 3d');m.raw(s32(minimum));m.branch(B,slow)
    r.code('48 3d');m.raw(s32(MAX_BUFFER));m.branch(A,slow)
    r.code('48 83 f8 02');m.branch(B,slow)
    csr(r,CSR);r.load(CSR);r.code('25 80 1f 00 00 3d 80 1f 00 00');m.branch(NE,slow)
    for h in p.written:
        for other in sorted(p.spans):
            if h==other or (other in p.written and other<h):continue
            r.load(BASE-h);r.load(BASE-other,1);r.code('48 39 c8');m.branch(E,slow)
    for h,spans in sorted(p.spans.items()):
        r.load(BASE-h,7);_Probe(c,slow).check_body()  # len RDX (non-trapping)
        for stride,hi in sorted(spans):
            if stride:
                r.load(BASE-p.count);r.code('48 ff c8 48 69 c0');m.raw(s32(stride))
                r.code('48 05');m.raw(s32(hi))
            else:r.imm(hi)
            r.code('48 39 c2');m.branch(B,slow)
    if c.batch_min_records:
        r.imm(c.batch_workers);r.load(BASE-p.count,2);r.code('48 39 d0 48 0f 47 c2')
    else:
        # Small batches remain serial. Moderate batches use fewer helpers
        # and do not provision an idle team on the process's first such call.
        r.load(BASE-p.count)
        if grain!=1:r.code('48 c1 e8');m.raw(bytes([grain.bit_length()-1]))
        r.imm(c.batch_workers,1);r.code('48 39 c8 48 0f 47 c1')
    r.save(17)
    if not c.batch_min_records:
        go=m.new()
        m.rel('48 8b 05','rt:pool_seen');r.code('48 85 c0');m.branch(NE,go)
        r.imm(1);m.rel('48 89 05','rt:pool_seen')
        r.load(BASE-p.count);r.code('48 3d');m.raw(s32(4*grain*c.batch_workers));m.branch(B,slow)
        m.label(go)
    # One submitting Niral thread per process; pooled workers never call user
    # code with side effects, allocate, or reenter the pool. Preserve the private
    # typed-register convention across libc calls (callee-owned XMM8..15).
    for i in range(8,16):c.fsave(9+i-8,i)
    r.code('31 c0');r.save(FLAGS)
    m.rel('48 8d 3d','rt:'+rt+'_job');r.code('48 8d 75 b8')
    r.load(BASE-p.count,2);r.code('31 c9')
    r.load(17,8);r.call('pool_dispatch')
    for i in range(8,16):c.fload(9+i-8,i)
    r.load(FLAGS);r.code('83 e0 3f 09 45 e0');csr(r,CSR,True)
    r.imm(f.body.a[0][-1].a[0].a[0]);r.ret()
    m.label(slow)
    for i in range(len(f.args)):r.load(BASE-i,REGS[i])
    r.code('c9');m.jump('fn:'+str(serial))
    # Callback(context, begin, end); every call installs this job's MXCSR.
    r.frame(rt+'_job',6);r.save(0,7);r.save(1,6);r.save(2,2);csr(r,3)
    r.code('0f ae 57 28');r.mov(7,10)
    for i in range(len(f.args)):
        if i==p.count:r.load(2,REGS[i])
        else:
            reg=REGS[i];r.code('4d' if reg>=8 else '49');r.code('8b');m.raw(bytes((0x42+8*(reg&7),i*8)))
    r.load(1,REGS[len(f.args)]);m.call('fn:'+str(part.id))
    csr(r,4);r.load(4);r.code('83 e0 3f');r.load(0,7)
    # Single atomic flag union per range, not an operation per float.
    r.code('f0 09 47 30');csr(r,3,True);r.ret()
    c.parallel_records_used=True
    c.function(replace(f,id=serial));c.function(part);c.hit('parallel_record_functions')

def emit_runtime(r):
    """Reuse the proven semaphore pool; substitute a per-range worker."""
    r.frame('parallel_worker',0)
    r.code('48 8b 07 48 8b 77 10 48 8b 57 18 48 8b 7f 08 ff d0')
    r.ret()
    from parallel_pool import emit_pool
    emit_pool(r)
