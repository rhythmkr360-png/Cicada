"""Linux x64 byte-buffer runtime, emitted directly as machine instructions.

No assembler, C compiler, VM, or Python process is needed by the resulting
binary. The runtime uses ordinary libc allocation and file functions.
"""
from native_x64 import E,NE,B,AE,A,L,LE,G,s32
from buffer_runtime import MAX_BUFFER,MAX_HANDLES

class Runtime:
    def __init__(self,c):
        self.c=c;self.m=c.m
    def code(self,h):self.m.code(h)
    def checked_heap_code(self,h,gdefs=0xffff):
        start=self.m.pos();self.code(h)
        if self.m.spill_ops is not None:
            from machine_spills import record
            record(self.m,start,gdefs=gdefs)
    def frame(self,name,n=0):
        self.m.label('rt:'+str(name));self.code('55 48 89 e5 48 81 ec')
        self.m.raw(s32((n*8+15)&-16))
    def ret(self):self.code('c9 c3')
    def save(self,k,reg=0):self.c.reg_frame(reg,k,True)
    def load(self,k,reg=0):self.c.reg_frame(reg,k,False)
    def mov(self,src,dst):self.c.move_reg(src,dst)
    def imm(self,v,r=0):self.m.imm(v,r)
    def call(self,name):self.m.call('rt:'+str(name))
    def lib(self,name):self.m.imp(name,'libc.so.6')
    def trap(self,cc,msg):self.m.branch(cc,self.c.trap(msg))
    def nonzero(self,msg):self.code('48 85 c0');self.trap(E,msg)
    def zero(self,msg):self.code('48 85 c0');self.trap(NE,msg)
    def size(self,r=7):
        # Unsigned compare rejects negative i64 values too.
        self.code('48 81 '+format(0xf8+r,'02x'));self.m.raw(s32(MAX_BUFFER))
        self.trap(A,'buffer size out of range')
    def table(self):self.m.rel('4c 8d 1d','rt:table')
    def check_body(self):
        # RDI=handle -> RAX=data, RDX=byte length, R11=table entry.
        # Preserve RSI (offset) and R8 (staged value for inline stores).
        self.code('48 83 ff 01');self.trap(B,'invalid buffer handle')
        self.code('48 81 ff');self.m.raw(s32(MAX_HANDLES));self.trap(A,'invalid buffer handle')
        self.table();self.code('48 8d 4f ff 48 c1 e1 04 49 01 cb');self.checked_heap_code('49 8b 03',1)
        self.nonzero('invalid buffer handle')
        self.checked_heap_code('49 8b 53 08',4)
    def check(self):
        self.frame('check');self.check_body();self.ret()
    def access_bounds(self,wide):
        # Unsigned comparisons also reject negative offsets; subtract only
        # after proving the full field can fit, avoiding overflow.
        if wide:
            self.code('48 83 fa 08');self.trap(B,'buffer access out of bounds')
            self.code('48 83 ea 08 48 39 d6');self.trap(A,'buffer access out of bounds')
        else:
            self.code('48 39 d6');self.trap(AE,'buffer access out of bounds')
    def inline_access(self,op,cache=None,load_handle=None):
        # Called only from a compiler-managed aligned frame, with arguments
        # already evaluated into the same registers as the runtime entry point.
        # Uses only volatile GPRs; no heap/table semantics are elided.
        if op==10:
            self.m.rel('48 8b 05','rt:argc');return
        write=op in (3,8,17);wide=op in (7,8,16,17)
        if write:self.mov(2,8)
        if cache is None:self.check_body()
        else:
            # Only the compiler uses this path: the handle is invariant and
            # nothing can free or resize any buffer while this cache is live.
            # A zero cached pointer means no access has yet checked the handle.
            base,length=cache
            ready=self.m.new()
            self.load(base,0);self.code('48 85 c0');self.m.branch(NE,ready)
            load_handle()
            self.check_body()
            self.save(base,0);self.save(length,2)
            self.m.label(ready)
            self.load(length,2)
        if op==1:self.mov(2,0);return
        self.access_bounds(wide)
        if write:
            if not wide:
                self.code('49 81 f8 ff 00 00 00');self.trap(A,'byte out of range')
            self.checked_heap_code('4c 89 04 30' if wide else '44 88 04 30',0)
            if op==17:self.code('31 c0')
            else:self.mov(8,0)
        else:self.checked_heap_code('48 8b 04 30' if wide else '0f b6 04 30',1)
    def alloc(self):
        self.frame(0,1);self.size();self.save(0,7)
        self.m.rel('48 8b 05','rt:next');self.code('48 3d');self.m.raw(s32(MAX_HANDLES));self.trap(AE,'buffer handle limit')
        self.imm(1,7);self.load(0,6);self.code('48 ff c6');self.lib('calloc');self.nonzero('allocation failed')
        self.mov(0,2);self.m.rel('48 8b 05','rt:next');self.table()
        self.code('48 89 c1 48 c1 e1 04 49 01 cb 49 89 13')
        self.load(0,2);self.code('49 89 53 08 48 ff c0')
        # Internal return contract: RAX=live handle, R11=its table entry.
        # A proven fresh initial-store group can use the checked allocation's
        # address immediately, without changing any handle-table semantics.
        self.m.rel('48 89 05','rt:next');self.ret()
    def access(self,op):
        write=op in (3,8,17);wide=op in (7,8,16,17)
        self.frame(op,1 if write else 0)
        if write:self.save(0,2)
        self.call('check') # RSI=offset unchanged by check
        self.access_bounds(wide)
        if write:
            self.load(0,1)
            if not wide:
                self.code('48 81 f9 ff 00 00 00');self.trap(A,'byte out of range')
            self.code('48 89 0c 30' if wide else '88 0c 30');self.mov(1,0)
            if op==17:self.code('31 c0')
        else:self.code('48 8b 04 30' if wide else '0f b6 04 30')
        self.ret()
    def length(self):
        self.frame(1);self.call('check');self.mov(2,0);self.ret()
    def free(self):
        self.frame(4);self.call('check')
        self.code('49 c7 03 00 00 00 00 49 c7 43 08 00 00 00 00')
        self.mov(0,7);self.lib('free');self.code('31 c0');self.ret()
    def range_ptr(self,offset_slot,count_slot):
        # check already called; rax=ptr, rdx=len.
        self.load(offset_slot,1);self.code('48 39 d1');self.trap(A,'buffer access out of bounds')
        self.code('48 29 ca');self.load(count_slot,6)
        self.code('48 39 d6');self.trap(A,'buffer access out of bounds')
        self.code('48 01 c8') # rax += offset
    def copy(self):
        self.frame(9,6)
        for slot,r in enumerate((7,6,2,1,8)):self.save(slot,r)
        self.call('check');self.range_ptr(1,4);self.save(5)
        self.load(2,7);self.call('check');self.range_ptr(3,4)
        self.mov(0,6);self.load(5,7);self.load(4,2);self.lib('memmove')
        self.load(4);self.ret()
    def literal(self):
        # Internal operation: RDI is a trusted address, RSI is byte length.
        self.frame('literal',3);self.save(0,7);self.save(1,6)
        self.mov(6,7);self.call(0);self.save(2)
        self.mov(0,7);self.call('check');self.mov(0,7);self.load(0,6);self.load(1,2)
        self.lib('memcpy');self.load(2);self.ret()
    def path(self):
        self.frame('path',1);self.call('check');self.save(0)
        self.mov(0,7);self.imm(0,6);self.lib('memchr')
        self.zero('embedded NUL in path');self.load(0);self.ret()
    def seek(self,file_slot,whence):
        self.load(file_slot,7);self.imm(0,6);self.imm(whence,2)
        self.lib('fseek');self.code('85 c0');self.trap(NE,'file seek failed')
    def close(self,file_slot):
        self.load(file_slot,7);self.lib('fclose');self.code('85 c0');self.trap(NE,'file close failed')
    def read(self):
        self.frame(5,3);self.call('path');self.mov(0,7)
        self.m.lea_string('rb',6);self.lib('fopen');self.nonzero('file open failed');self.save(0)
        self.seek(0,2);self.load(0,7);self.lib('ftell')
        self.code('48 85 c0');self.trap(L,'file seek failed');self.mov(0,7);self.size();self.save(1)
        self.seek(0,0);self.load(1,7);self.call(0);self.save(2)
        self.mov(0,7);self.call('check');self.mov(0,7);self.imm(1,6);self.load(1,2);self.load(0,1)
        self.lib('fread');self.load(1,1);self.code('48 39 c8');self.trap(NE,'file read failed')
        self.close(0);self.load(2);self.ret()
    def write(self,op=6):
        self.frame(op,4);self.save(0,6);self.call('path');self.save(1)
        self.load(0,7);self.call('check');self.save(0);self.save(2,2)
        self.load(1,7);self.m.lea_string('wb' if op==6 else 'wbx',6);self.lib('fopen');self.nonzero('file open failed');self.save(3)
        self.load(0,7);self.imm(1,6);self.load(2,2);self.load(3,1);self.lib('fwrite')
        self.load(2,1);self.code('48 39 c8');self.trap(NE,'file write failed')
        if op==18:
            self.load(3,7);self.lib('fflush');self.code('85 c0');self.trap(NE,'file permission failed')
            self.load(3,7);self.lib('fileno');self.code('85 c0');self.trap(L,'file permission failed')
            self.mov(0,7);self.imm(448,6);self.lib('fchmod');self.code('85 c0');self.trap(NE,'file permission failed')
        self.close(3);self.load(2);self.ret()
    def argc(self):
        self.frame(10);self.m.rel('48 8b 05','rt:argc');self.ret()
    def argv(self):
        self.frame(11,1);self.m.rel('48 3b 3d','rt:argc');self.trap(AE,'argument index out of range')
        self.m.rel('48 8b 05','rt:argv');self.code('48 8b 3c f8') # rdi=[rax+rdi*8]
        self.save(0,7);self.lib('strlen');self.mov(0,6);self.load(0,7);self.call('literal');self.ret()
    def stream(self,op,fd):
        self.frame(op,3);self.call('check');self.save(0);self.save(1,2);self.save(2,2)
        # Flush buffered printf first to preserve mixed text/byte output order.
        self.imm(0,7);self.lib('fflush');self.code('85 c0');self.trap(NE,'file write failed')
        start=self.m.new();done=self.m.new();self.m.label(start)
        self.load(1,2);self.code('48 85 d2');self.m.branch(E,done)
        self.load(0,6);self.imm(fd,7);self.imm(1);self.code('0f 05')
        self.code('48 83 f8 fc');self.m.branch(E,start) # EINTR
        self.code('48 85 c0');self.trap(LE,'file write failed')
        self.load(0,1);self.code('48 01 c1');self.save(0,1)
        self.load(1,1);self.code('48 29 c1');self.save(1,1);self.m.jump(start)
        self.m.label(done);self.load(2);self.ret()
    def exit(self):
        self.frame(14);self.code('48 81 ff ff 00 00 00');self.trap(A,'exit status out of range')
        self.lib('exit');self.code('0f 0b')
    def resize(self):
        self.frame(13,6);self.save(0,7);self.size(6);self.save(1,6)
        self.call('check');self.save(2);self.save(3,2);self.save(4,11)
        self.imm(1,7);self.load(1,6);self.code('48 ff c6');self.lib('calloc');self.nonzero('allocation failed');self.save(5)
        self.mov(0,7);self.load(2,6);self.load(3,2);self.load(1,1)
        self.code('48 39 ca 48 0f 47 d1') # min(old,new) unsigned
        self.lib('memcpy');self.load(2,7);self.lib('free')
        self.load(4,11);self.load(5);self.code('49 89 03')
        self.load(1,2);self.code('49 89 53 08');self.load(0);self.ret()
    def parse_f64_bits(self):
        self.frame(20,3)
        self.call('path');self.save(0);self.mov(0,7)
        self.code('48 8d 75 f0') # RSI=&endptr
        self.lib('strtod')
        self.code('66 48 0f 7e c0');self.save(2)
        self.load(1);self.load(0,1);self.code('48 39 c8');self.trap(E,'invalid finite float')
        self.code('80 38 00');self.trap(NE,'invalid finite float')
        self.load(2);self.imm(0x7ff0000000000000,1)
        self.code('48 21 c8 48 39 c8');self.trap(E,'invalid finite float')
        self.load(2);self.ret()
    def emit(self,ops,literals):
        # Expand transitive internal runtime dependencies.
        need=set(ops)
        if literals or 11 in need:need.add(0);literals=True
        if 5 in need:need.add(0)
        self.check()
        if need & {21,22,23}:
            from parallel_runtime import emit_parallel
            emit_parallel(self)
            need.discard(21)
        for op in sorted(need & {22,23}):
            from parallel_input import emit_input_map
            emit_input_map(self,op);need.remove(op)
        if 0 in need:self.alloc()
        if literals:self.literal()
        if need&{5,6,18,19,20}:self.path()
        table={1:self.length,4:self.free,5:self.read,6:self.write,
               9:self.copy,10:self.argc,11:self.argv,12:lambda:self.stream(12,1),13:self.resize,14:self.exit,15:lambda:self.stream(15,2),18:lambda:self.write(18),19:lambda:self.write(19),20:self.parse_f64_bits}
        for op in sorted(need-{0}):
            if op in (2,3,7,8,16,17):self.access(op)
            else:table[op]()
