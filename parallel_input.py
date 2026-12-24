"""Checked immutable input for the synchronous native map scheduler.

x22 reads/writes eight-byte i64 words. x23 reads unsigned four-byte words,
zero-extends to i64, and writes the low 32 result bits. Both use the same pool.
"""
from buffer_runtime import MAX_BUFFER
from native_x64 import A,E,s32
from optimizer import walk
from parallel_jobs import MAX_WORKERS, PAR_INPUT, PAR_U32, callee_id


def emit_input_map(r, op):
    assert op in (PAR_INPUT,PAR_U32)
    m,c=r.m,r.c
    shift=2 if op==PAR_U32 else 3
    label='jobu32:' if op==PAR_U32 else 'jobin:'
    # The public kernel accepts (index,value,seed). The scheduler continues to
    # call an internal (index,context) adapter. Context points to two immutable
    # words in the submitting call's stack frame: checked base, scalar seed.
    # It cannot escape: scoped threads are joined / pooled writes complete
    # before the dispatch returns. Kernels see values, never a handle/address.
    ids={callee_id(n) for f in c.fs for n in walk(f.body)
         if n.op=='sys' and n.a[0]==op}
    for fid in sorted(ids):
        m.label(label+str(fid));r.code('48 8b 06 48 8b 56 08') # RAX=base, RDX=seed
        # mov esi,[rax+rdi*4] zeroes the high half, including unsigned values >=2^31.
        r.code('8b 34 b8' if op==PAR_U32 else '48 8b 34 f8')
        if c.opt in ('2','3'):
            m.jump('fn:'+str(fid)) # already in the three integer argument registers
        else:
            r.code('55 48 89 e5 48 83 ec 20')
            for slot,reg in enumerate((7,6,2)):r.save(slot,reg)
            m.lea_slot(0);m.call('fn:'+str(fid));r.ret()

    # x22/x23(kernel, input, output, count, seed, workers) -> count.
    # Signed-invalid numbers are rejected by unsigned guards. Validate the
    # input span before the scheduler checks the output and starts any work.
    K,IN,OUT,N,W,SEED,IBASE=range(7)
    r.frame(op,7)
    for slot,reg in ((K,7),(IN,6),(OUT,2),(N,1),(W,9),(SEED,8)):r.save(slot,reg)
    r.code('48 81 f9');m.raw(s32(MAX_BUFFER >> shift));r.trap(A,'parallel count out of range')
    r.mov(9,0);r.code('48 ff c8 48 83 f8');m.raw(bytes((MAX_WORKERS-1,)));r.trap(A,'parallel workers out of range')
    r.load(IN,7);r.call('check');r.save(IBASE)
    r.load(N);r.code('48 c1 e0');m.raw(bytes([shift]));r.code('48 39 d0');r.trap(A,'parallel input buffer too short')
    r.load(IN);r.load(OUT,1);r.code('48 39 c8');r.trap(E,'parallel input and output must be distinct')
    # IBASE at rbp-56 and SEED at rbp-48. No per-element runtime handle
    # lookup; the scheduler supplies only 0 <= index < count.
    r.load(K,7);r.load(OUT,6);r.load(N,2);r.code('48 8d 4d c8');r.load(W,8)
    r.call('parallel_u32' if op==PAR_U32 else 21);r.ret()
