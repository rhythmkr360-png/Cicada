"""Linux x86-64 parallel map emitted as ordinary SysV code, without build tools.

pthread_create/join are in libc on glibc >= 2.34. Descriptors and join handles
are scoped to the caller's stack. A worker only owns its [begin,end) output.
"""
from buffer_runtime import MAX_BUFFER
from native_x64 import A,AE,B,E,NE,s32
from parallel_jobs import MAX_WORKERS, PAR_MAP, PAR_INPUT, PAR_U32, callee_id
from optimizer import walk

def emit_parallel(r):
    c,m=r.c,r.m
    # Emit the original schedule byte-for-byte for i64-only programs. Only a
    # mixed-width binary needs two loops or a width field. It is written by the
    # sole submitting thread before creating/signalling a worker and is never
    # changed until after all joins/completion semaphores.
    widths=([8] if c.runtime_ops & {PAR_MAP,PAR_INPUT} else [])+([4] if PAR_U32 in c.runtime_ops else [])
    mixed=len(widths)==2
    # At -O0/-Os Niral's original private ABI expects a descending frame
    # argument vector in R10 rather than the first two SysV integer registers.
    if c.opt not in ('2','3'):
        for fid in sorted({callee_id(n) for f in c.fs for n in walk(f.body) if n.op=='sys' and n.a[0]==PAR_MAP}):
            m.label('job:'+str(fid))
            r.code('55 48 89 e5 48 83 ec 10')
            r.save(0,7);r.save(1,6);m.lea_slot(0)
            m.call('fn:'+str(fid));r.ret()

    # void* start(void* descriptor): one i64 value per index. Register
    # contents persist across private calls; preserve SysV nonvolatile
    # registers on entry/exit for both pthread and the launching thread.
    r.frame('parallel_worker',5)
    for j,reg in enumerate((3,12,13,14,15)):r.save(j,reg)
    r.code('48 8b 1f 4c 8b 67 08 4c 8b 6f 10 4c 8b 77 18 4c 8b 7f 20')
    repeat,finished=m.new(),m.new()
    r.code('4d 39 f5');m.branch(AE,finished)
    if mixed:
        compact=m.new();m.rel('48 8b 05','rt:pool_cell_bytes');r.code('83 f8 04');m.branch(E,compact)
    for width in widths:
        loop=compact if mixed and width==4 else repeat
        m.label(loop)
        r.mov(13,7);r.mov(15,6);r.code('ff d3') # scalar callback(index,seed/context)
        # Each callback owns exactly one cell; a dword store explicitly retains
        # the low 32 result bits, never touching the next cell or output tail.
        r.code('43 89 04 ac' if width==4 else '4b 89 04 ec')
        r.code('49 ff c5 4d 39 f5');m.branch(B,loop)
        if mixed and width==8:m.jump(finished)
    m.label(finished)
    for j,reg in enumerate((3,12,13,14,15)):r.load(j,reg)
    r.code('31 c0');r.ret()

    # x21(kernel,output,count,seed,workers). Each descriptor contains 7
    # qwords: callback, output base, first, exclusive end, seed, pthread_t,
    # and a main-thread-only "created" bit. One fixed, bounded frame.
    locals_count=10
    frame_words=locals_count+MAX_WORKERS*7
    frame_bytes=(frame_words*8+15)&-16
    K,DATA,N,SEED,W,Q,REM,I,NEXT,D=range(locals_count)
    if mixed:validated=m.new()
    for width in widths:
        r.frame('parallel_u32' if width==4 else 21,frame_words)
        for k,reg in ((K,7),(DATA,6),(N,2),(SEED,1),(W,8)):r.save(k,reg)
        # Unsigned guards reject negative values before any shift/size arithmetic.
        r.code('48 81 fa');m.raw(s32(MAX_BUFFER//width));r.trap(A,'parallel count out of range')
        r.mov(8,0);r.code('48 ff c8 48 83 f8');m.raw(bytes((MAX_WORKERS-1,)));r.trap(A,'parallel workers out of range')
        r.load(DATA,7);r.call('check') # output pointer in RAX; byte length in RDX
        r.save(DATA,0);r.load(N,0);r.code('48 c1 e0');m.raw(bytes([2 if width==4 else 3]));r.code('48 39 d0')
        r.trap(A,'buffer access out of bounds')
        if mixed:
            r.imm(width);m.rel('48 89 05','rt:pool_cell_bytes')
            if width==8:m.jump(validated)
    if mixed:m.label(validated)
    done,spawn,local,next_range,joins,skip=m.new(),m.new(),m.new(),m.new(),m.new(),m.new()
    r.load(N,0);r.code('48 85 c0');m.branch(E,done)
    r.load(W,1);r.code('48 39 c1 48 0f 47 c8');r.save(W,1) # min(workers,count)
    # Do not start a permanent team for the only parallel job in a process.
    # Count qualifying maps only; zero and one-participant maps are unchanged.
    scope,prior=m.new(),m.new()
    r.code('48 83 f9 02');m.branch(B,scope)
    m.rel('48 8b 15','rt:pool_seen');r.code('48 85 d2');m.branch(NE,prior)
    r.imm(1,2);m.rel('48 89 15','rt:pool_seen');m.jump(scope)
    m.label(prior)
    for idx,reg in ((K,7),(DATA,6),(N,2),(SEED,1),(W,8)):r.load(idx,reg)
    r.call('pool_dispatch');r.ret()
    m.label(scope)
    r.code('31 d2 48 f7 f1');r.save(Q,0);r.save(REM,2) # n / effective_workers
    def reset_descriptors():
        r.code('48 8d 85');m.raw(s32(-frame_bytes));r.save(D,0)
        r.code('31 c0');r.save(I,0)
    def advance(target):
        r.load(D,0);r.code('48 83 c0 38');r.save(D,0)
        r.load(I,0);r.code('48 ff c0');r.save(I,0)
        r.load(W,1);r.code('48 39 c8');m.branch(B,target)
    reset_descriptors();r.save(NEXT,0)
    m.label(spawn);r.load(D,9)
    for slot,disp in ((K,0),(DATA,8),(NEXT,16),(SEED,32)):
        r.load(slot,0);r.code('49 89 41');m.raw(bytes((disp,)))
    r.load(NEXT,2);r.load(Q,0);r.code('48 01 c2')
    r.load(I,0);r.load(REM,1);r.code('48 39 c8 48 83 d2 00')
    r.code('49 89 51 18');r.save(NEXT,2)
    r.code('49 c7 41 30 00 00 00 00')
    r.load(I,0);r.code('48 ff c0');r.load(W,1);r.code('48 39 c8');m.branch(E,local)
    r.code('49 8d 79 28 31 f6');m.rel('48 8d 15','rt:parallel_worker')
    r.mov(9,1);r.lib('pthread_create')
    r.code('85 c0');m.branch(NE,local) # resource failure: compute this exact range here
    r.load(D,9);r.code('49 c7 41 30 01 00 00 00');m.jump(next_range)
    m.label(local);r.load(D,7);r.call('parallel_worker')
    m.label(next_range);advance(spawn)
    # The language cannot free/resize/access this output until all joins
    # succeed. A failed create has no pthread_t and must never be joined.
    reset_descriptors();m.label(joins);r.load(D,9)
    r.code('49 83 79 30 00');m.branch(E,skip)
    r.code('49 8b 79 28 31 f6');r.lib('pthread_join')
    r.code('85 c0');r.trap(NE,'parallel worker join failed')
    m.label(skip);advance(joins)
    m.label(done);r.load(N,0);r.ret()
    from parallel_pool import emit_pool
    emit_pool(r)
