"""Reusable x21 team for the Linux x86-64/glibc backend.

Only the Niral main thread submits. Kernel purity rules prohibit nested submits.
A worker owns a stable slot. A wake semaphore transfers its descriptor to the
worker; a matching done semaphore transfers its completed writes to the caller.
No shared non-atomic counters are modified by workers.
"""
from native_x64 import AE,B,E,NE
from parallel_jobs import MAX_WORKERS, INPUT_MAPS

# glibc's Linux x86-64 sem_t is 32 bytes. All semaphores are aligned to 32,
# slots to 128 relative to the BSS region (which starts at a 64-byte boundary).
STRIDE = 128
WAKE, DONE, TID, STOP = 64, 96, 40, 48


def pool_layout():
    return {'seen':0,'init':8,'size':16,'cell_bytes':24,'kernel':64,'data':72,'limit':80,
            'seed':88,'next':96,'grain':104,'slots':128}, 128 + (MAX_WORKERS-1)*STRIDE


def emit_pool(r):
    m=r.m
    input_contexts=bool(INPUT_MAPS & r.c.runtime_ops)
    def sym(name): return 'rt:pool_'+name
    def addr(name,reg=7): m.rel('48 8d '+format(5+8*reg,'02x'),sym(name))
    def read(name): m.rel('48 8b 05',sym(name))
    def write(name): m.rel('48 89 05',sym(name))
    def cmp(a,b): # cmp RAX,[slot b] via RCX; load slot a first
        r.load(a);r.load(b,1);r.code('48 39 c8')
    def add1(slot):
        r.load(slot);r.code('48 ff c0');r.save(slot)
    def at(slot,disp,reg=7):
        # LEA reg,[rax+disp8] (all fields <=96).
        r.load(slot);r.code('48 8d '+format(0x40+(reg<<3),'02x'));m.raw(bytes([disp]))
    def getslot(index, dest):
        r.load(index);r.code('48 c1 e0 07');addr('slots',1);r.code('48 01 c8');r.save(dest)
    def result_ok():
        r.code('85 c0');m.branch(NE,sym('fatal'))
    def init_sem(slot,disp):
        at(slot,disp);r.code('31 f6 31 d2');r.lib('sem_init');r.code('85 c0')
    def destroy(slot,disp):
        at(slot,disp);r.lib('sem_destroy');result_ok()
    def post(slot,disp):
        at(slot,disp);r.lib('sem_post');result_ok()

    # Critical sync errors cannot safely call exit or attempt to join a team
    # from one of its own workers / registered exit callback. Write the bounded
    # diagnostic directly and terminate the entire process with _Exit(70).
    m.label(sym('fatal'))
    msg='Niral trap: parallel pool synchronization failed\n'
    r.imm(1);r.imm(2,7);m.lea_string(msg,6);r.imm(len(msg),2)
    r.code('0f 05');r.imm(70,7);r.lib('_Exit');r.code('0f 0b')

    r.frame('pool_wait',1);r.save(0,7)
    again,good=m.new(),m.new()
    m.label(again);r.load(0,7);r.lib('sem_wait');r.code('85 c0');m.branch(E,good)
    r.lib('__errno_location');r.code('83 38 04');m.branch(E,again) # Linux EINTR
    m.jump(sym('fatal'));m.label(good);r.ret()

    # For larger maps, static ranges can strand the rest of the team behind
    # one expensive partition. Claim tiles from a per-map atomic cursor.
    # Descriptor layout at rbp-64: kernel, data, first, exclusive end, seed.
    r.frame('pool_execute',8);regular,claim,finished=m.new(),m.new(),m.new()
    r.code('48 83 7f 38 00');m.branch(E,regular)
    read('kernel');r.code('48 89 45 c0');read('data');r.code('48 89 45 c8')
    read('seed');r.code('48 89 45 e0')
    m.label(claim);read('grain');r.mov(0,2)
    m.rel('f0 48 0f c1 05',sym('next')) # lock xadd [cursor],rax: old unique first
    m.rel('48 8b 0d',sym('limit'));r.code('48 39 c8');m.branch(AE,finished)
    r.code('48 89 45 d0 48 01 c2 48 39 ca 48 0f 47 d1 48 89 55 d8')
    r.code('48 8d 7d c0');r.call('parallel_worker');m.jump(claim)
    m.label(regular);r.call('parallel_worker')
    m.label(finished);r.ret()

    # void *worker_main(void *slot). Block, receive one private descriptor and
    # publish completion after the last write. Do not retain its buffer/symbol.
    r.frame('pool_worker',1);r.save(0,7);start,bye=m.new(),m.new()
    m.label(start);at(0,WAKE);r.call('pool_wait')
    r.load(0);r.code('48 83 78 30 00');m.branch(NE,bye)
    r.mov(0,7);r.call('pool_execute')
    r.load(0);r.code('48 c7 00 00 00 00 00 48 c7 40 08 00 00 00 00')
    # An input-map runtime may carry a private borrowed input context
    # in this internal seed slot. Drop it before acknowledging completion.
    if input_contexts:r.code('48 c7 40 20 00 00 00 00')
    post(0,DONE);m.jump(start)
    m.label(bye);r.code('31 c0');r.ret()

    # A normal libc exit (including x14 and ordinary checked traps) calls
    # this only from the main thread, between completed maps. Wake everyone,
    # join exactly the initialized handles, then destroy now-unobserved sems.
    r.frame('pool_shutdown',3);I,D,SIZE=0,1,2
    read('size');r.save(SIZE);r.code('31 c0');r.save(I)
    wake,joinstart,join,finished=m.new(),m.new(),m.new(),m.new()
    m.label(wake);cmp(I,SIZE);m.branch(AE,joinstart)
    getslot(I,D);r.code('48 c7 40 30 01 00 00 00');post(D,WAKE)
    add1(I);m.jump(wake)
    m.label(joinstart);r.code('31 c0');r.save(I)
    m.label(join);cmp(I,SIZE);m.branch(AE,finished)
    getslot(I,D);r.code('48 8b 78 28 31 f6');r.lib('pthread_join');result_ok()
    destroy(D,DONE);destroy(D,WAKE);add1(I);m.jump(join)
    m.label(finished);r.code('31 c0');write('size');r.ret()

    # Demand-grow to <= requested helpers. A short create/init is not fatal:
    # keep the usable prefix and repartition across that prefix plus the caller.
    # If the next map again asks for more, growth is retried.
    r.frame('pool_ensure',3);W,D,I=0,1,2;r.save(W,7)
    grow,existing,none,regfail,one_sem,two_sem=m.new(),m.new(),m.new(),m.new(),m.new(),m.new()
    read('init');r.code('83 f8 02');m.branch(E,none);r.code('85 c0');m.branch(NE,grow)
    addr('shutdown');r.code('31 f6');r.lib('on_exit');r.code('85 c0');m.branch(NE,regfail)
    r.imm(1);write('init')
    m.label(grow);read('size');r.save(I);r.load(W,1);r.code('48 39 c8');m.branch(AE,existing)
    getslot(I,D);init_sem(D,WAKE);m.branch(NE,none)
    init_sem(D,DONE);m.branch(NE,one_sem)
    at(D,TID);r.code('31 f6');addr('worker',2);r.load(D,1)
    r.lib('pthread_create');r.code('85 c0');m.branch(NE,two_sem)
    r.load(I);r.code('48 ff c0');write('size');m.jump(grow)
    m.label(two_sem);destroy(D,DONE)
    m.label(one_sem);destroy(D,WAKE)
    m.label(none);read('size');r.ret()   # always < requested on a failed grow
    m.label(existing);r.load(W);r.ret() # a previous call may have used more
    m.label(regfail);r.imm(2);write('init');r.code('31 c0');r.ret()

    # Validated x21 arguments, W>=2. Allocate 1+actual_helpers contiguous
    # near-equal ranges. The main descriptor lives only in this stack frame.
    K,DATA,N,SEED,W,Q,REM,I,NEXT,D,H,TILES=range(12);r.frame('pool_dispatch',20)
    for k,reg in ((K,7),(DATA,6),(N,2),(SEED,1),(W,8)):r.save(k,reg)
    r.load(W,7);r.code('48 ff cf');r.call('pool_ensure');r.save(H)
    r.code('48 8d 48 01');r.load(N);r.code('31 d2 48 f7 f1');r.save(Q);r.save(REM,2)
    noqueue=m.new();r.code('31 c0');r.save(TILES)
    r.load(H);r.code('48 85 c0');m.branch(E,noqueue)
    r.load(Q);r.code('48 3d 00 04 00 00');m.branch(B,noqueue) # >=1024 cells / participant
    r.imm(1);r.save(TILES)
    for k,label in ((K,'kernel'),(DATA,'data'),(N,'limit'),(SEED,'seed')):
        r.load(k);write(label)
    r.code('31 c0');write('next')
    # ceil(n / (16 * participants)) <= n, with small bounded counts.
    r.load(H,1);r.code('48 ff c1 48 c1 e1 04');r.load(N)
    r.code('48 8d 44 08 ff 31 d2 48 f7 f1');write('grain')
    m.label(noqueue);r.code('31 c0');r.save(I);r.save(NEXT)
    dispatch,caller,fill,run_here,wait,done=(m.new() for _ in range(6))
    m.label(dispatch);cmp(I,H);m.branch(AE,caller);getslot(I,D);m.jump(fill)
    m.label(caller);r.code('48 8d 85 60 ff ff ff');r.save(D) # bottom of 160-byte frame
    m.label(fill);r.load(D,7);r.load(TILES);r.code('48 89 47 38')
    for k,off in ((K,0),(DATA,8),(NEXT,16),(SEED,32)):
        r.load(k);r.code('48 89 47');m.raw(bytes((off,)))
    r.load(NEXT,2);r.load(Q);r.code('48 01 c2')
    r.load(I);r.load(REM,1);r.code('48 39 c8 48 83 d2 00')
    r.code('48 89 57 18');r.save(NEXT,2)
    cmp(I,H);m.branch(AE,run_here)
    post(D,WAKE);add1(I);m.jump(dispatch)
    m.label(run_here);r.load(D,7);r.call('pool_execute')
    r.code('31 c0');r.save(I)
    m.label(wait);cmp(I,H);m.branch(AE,done);getslot(I,D);at(D,DONE)
    r.call('pool_wait');add1(I);m.jump(wait)
    m.label(done);r.code('31 c0');write('kernel');write('data')
    if input_contexts:write('seed')
    r.load(N);r.ret()
