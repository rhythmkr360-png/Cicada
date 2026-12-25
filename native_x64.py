"""Direct x86-64 machine-code emitter and ELF64/PE32+ executable writers.

No C, assembler, linker or external compiler is used by this backend.
Platform runtime functions are resolved by the OS dynamic loader for I/O.
"""
from __future__ import annotations
import struct
from bisect import bisect_right
import sys
from functools import lru_cache
from optimizer import optimize, walk, reads, writes, total

class NativeError(ValueError):
    pass

def align(v,a): return (v+a-1)&-a
def p32(v): return struct.pack('<I', v)
def s32(v): return struct.pack('<i', v)
def p64(v): return struct.pack('<Q', v & ((1<<64)-1))

class Machine:
    def __init__(self):
        self.buf=bytearray()
        self.labels={}
        self.fix=[]
        self.serial=0
        self.strings={}
        self.imports={}
        self.branches=[];self.shortfix=[];self.runtime_data=False
        self.spill_ops=None
    def code(self,h): self.buf.extend(bytes.fromhex(h))
    def raw(self,b): self.buf.extend(b)
    def pos(self): return len(self.buf)
    def label(self,name):
        if name in self.labels: raise NativeError(f'duplicate native label {name}')
        self.labels[name]=self.pos()
    def new(self):
        self.serial+=1
        return 'L'+str(self.serial)
    def rel(self,h,name):
        self.code(h); self.fix.append((self.pos(),name)); self.raw(b'\0'*4)
    def jump(self,name):
        start=self.pos();self.rel('e9',name)
        self.branches.append((start,self.pos(),name,0xeb))
    def branch(self,cc,name):
        start=self.pos();self.rel('0f '+format(0x80+cc,'02x'),name)
        self.branches.append((start,self.pos(),name,0x70+cc))
    def relax(self):
        # Shrink only explicit internal branch instructions; absolute labels
        # and all other RIP relative displacements move with the code.
        # Run before data/constants are appended so their alignment is intact.
        selected={}
        def shifts():
            ends=[];sums=[0]
            for start,(end,_,_,size) in sorted(selected.items()):
                ends.append(end);sums.append(sums[-1]+end-start-size)
            return lambda off:off-sums[bisect_right(ends,off)]
        for _ in range(32):
            changed=False;shift=shifts()
            for start,end,target,opcode in self.branches:
                if target not in self.labels:continue
                dest=self.labels[target]
                existing=selected.get(start)
                if opcode==0xeb and shift(dest)==shift(end):
                    # Jump to the next instruction: eliminate completely.
                    if not existing or existing[3]:
                        selected[start]=(end,target,opcode,0);changed=True
                elif existing is None:
                    # A forward target moves along with this branch's shrink.
                    # A backward target stays put.
                    d=shift(dest)-shift(end)
                    if dest<=start:d+=end-start-2
                    if -128<=d<=127:
                        selected[start]=(end,target,opcode,2);changed=True
            if not changed:break
        if not selected:return 0,0
        shift=shifts();buf=bytearray();pos=0;removed=0
        old_offsets={end-4 for end,_,_,_ in selected.values()}
        for start,(end,target,opcode,size) in sorted(selected.items()):
            buf.extend(self.buf[pos:start])
            if size:
                buf.append(opcode);self.shortfix.append((len(buf),target));buf.append(0)
            else:removed+=1
            pos=end
        buf.extend(self.buf[pos:]);self.buf=buf
        self.fix=[(shift(off),name) for off,name in self.fix if off not in old_offsets]
        self.labels={k:shift(v) for k,v in self.labels.items()}
        return len(selected)-removed,removed
    def call(self,name): self.rel('e8',name)
    def imp(self,name,dll):
        if name in self.imports and self.imports[name]!=dll: raise NativeError('import name collision')
        self.imports[name]=dll
        self.rel('ff 15','imp:'+name)
    def string(self,s):
        b=s.encode('utf-8')+b'\0'
        if b not in self.strings: self.strings[b]='str:'+str(len(self.strings))
        return self.strings[b]
    def append_strings(self):
        for b,label in self.strings.items():
            self.label(label); self.raw(b)
    def finalize(self,base,external):
        loc={k:base+v for k,v in self.labels.items()}; loc.update(external)
        for off,name in self.fix:
            if name not in loc: raise NativeError(f'unknown native label {name}')
            self.buf[off:off+4]=s32(loc[name]-(base+off+4))
        for off,name in self.shortfix:
            d=loc[name]-(base+off+1)
            if not -128<=d<=127:raise NativeError('short branch out of range')
            self.buf[off:off+1]=struct.pack('<b',d)
        return bytes(self.buf)
    def imm(self,v,reg=0):
        # RAX/RCX/RDX/RDI, full 64-bit value (including raw float bits).
        v &= (1<<64)-1
        signed=v if v<(1<<63) else v-(1<<64)
        if 0<=v<=0xffffffff: self.raw(bytes([0xb8+reg])+p32(v))
        elif -(1<<31)<=signed<(1<<31): self.raw(bytes([0x48,0xc7,0xc0+reg])+s32(signed))
        else: self.raw(bytes([0x48,0xb8+reg])+p64(v))
    def frame_access(self,slot,store=False):
        start=self.pos()
        d=-8*(slot+1)
        self.raw(bytes([0x48,0x89 if store else 0x8b,0x45 if d>=-128 else 0x85]))
        self.raw(struct.pack('<b',d) if d>=-128 else s32(d))
        if self.spill_ops is not None:
            from machine_spills import gpr_frame
            gpr_frame(self,start,slot,store)
    def load(self,slot): self.frame_access(slot)
    def save(self,slot): self.frame_access(slot,True)
    def lea_slot(self,slot):
        d=-8*(slot+1)
        if d>=-128: self.code('4c 8d 55'); self.raw(struct.pack('<b',d))
        else: self.code('4c 8d 95'); self.raw(s32(d))
    def lea_string(self,s,reg):
        # RIP-relative address to RDI (7), RSI (6), RCX (1), or RDX (2).
        self.rel('48 8d '+format(0x05+(reg<<3),'02x'),self.string(s))
    def setcc(self,cc): self.code('0f '+format(0x90+cc,'02x')+' c0 0f b6 c0')

# x86 condition codes
E,NE,B,AE,BE,A,L,GE,LE,G,P,NP=4,5,2,3,6,7,12,13,14,15,10,11
CC_SIGN={'==':E,'!=':NE,'<':L,'<=':LE,'>':G,'>=':GE}
CC_FLOAT={'==':E,'!=':NE,'<':B,'<=':BE,'>':A,'>=':AE}
FLOAT_OP={'+':'58','-':'5c','*':'59','/':'5e'}
INT_OP={'+':'48 01 c8','-':'48 29 c8','*':'48 0f af c1'}

@lru_cache(maxsize=4096)
def signed_magic(d):
    # Signed reciprocal from integer quotient bounds: choose multiplier and
    # shift such that high64(m*n), with a sign correction, truncates exactly.
    n=1<<63;anc=n-1-n%d;p=63
    q1,r1=divmod(n,anc);q2,r2=divmod(n,d)
    while True:
        p+=1;q1*=2;r1*=2;q2*=2;r2*=2
        if r1>=anc:q1+=1;r1-=anc
        if r2>=d:q2+=1;r2-=d
        delta=d-r2
        if q1>delta or (q1==delta and r1!=0):break
    magic=q2+1
    if magic>=1<<63:magic-=1<<64
    return magic,p-64

class Compiler:
    def __init__(self,fs,target,tests=False,opt='3',freestanding=False,report=None,*,inline_buffers=True,hoist_buffer_ranges=True,register_arithmetic=True,prove_division_ranges=False, prove_indexed_records=False, bind_reused_args=True, split_slots=True, exact_fp_scales=True, eager_buffer_descriptors=True, packed_bytes=True, packed_doubles=True, ordered_dots=True, row_tiles=True, array_streams=True, batch_workers=1, batch_min_records=0, schedule_float_inlines=True, bounded_reciprocals=True, extra_fp_registers=True, local_lane_simd=True, cached_field_spans=True, scheduled_quotient_trees=True, branchless_integer_updates=True, direct_fp_memory=True, affine_streams=True, machine_spill_allocation=False, machine_value_dce=False, vector_chains=False):
        self.m=Machine()
        self.fs=fs
        self.target=target
        self.win=target=='windows-x64'
        self.tests=tests
        self.freestanding=freestanding
        self.opt=opt
        self.inline_buffers=inline_buffers
        self.hoist_buffer_ranges=hoist_buffer_ranges
        self.register_arithmetic=register_arithmetic
        self.bounded_reciprocals=bounded_reciprocals
        self.extra_fp_registers=extra_fp_registers
        self.local_lane_simd=local_lane_simd
        self.prove_division_ranges=prove_division_ranges
        self.prove_indexed_records=prove_indexed_records
        self.split_slots=split_slots
        self.exact_fp_scales=exact_fp_scales
        self.eager_descriptors_enabled=eager_buffer_descriptors
        self.packed_bytes=packed_bytes
        self.packed_doubles=packed_doubles
        self.ordered_dots=ordered_dots
        self.row_tiles=row_tiles
        self.array_streams=array_streams
        self.batch_workers=batch_workers; self.batch_min_records=batch_min_records; self.parallel_records_used=False
        self.cached_field_spans=cached_field_spans
        self.scheduled_quotient_trees=scheduled_quotient_trees
        self.branchless_integer_updates=branchless_integer_updates
        self.affine_streams=affine_streams
        self.machine_spill_allocation=machine_spill_allocation
        self.machine_value_dce=machine_value_dce
        self.vector_chains=vector_chains
        self.direct_fp_memory=direct_fp_memory
        self.schedule_float_inlines=schedule_float_inlines
        self.report=report if report is not None else {}
        self.constregs={}
        self.traps={}
        self.slots={}; self.registers={}; self.saved=[]
        self.used=0; self.maximum=0
        self.runtime_ops={z.a[0] for f in fs for z in walk(f.body) if z.op=='sys'}
        self.runtime_literals=any(z.op=='bytes' for f in fs for z in walk(f.body))
        if self.runtime_ops or self.runtime_literals:
            if self.win or self.freestanding:raise NativeError('memory/file runtime currently supports normal Linux x64 builds only')
            self.m.runtime_data=True
    def hit(self,name,n=1): self.report[name]=self.report.get(name,0)+n
    def allocate(self,count=1):
        k=self.used; self.used+=count; self.maximum=max(self.used,self.maximum)
        return k
    def free(self,count=1): self.used-=count
    def reg_frame(self,reg,slot,store):
        start=self.m.pos()
        d=-8*(slot+1)
        self.m.raw(bytes([0x48|(4 if reg>=8 else 0),0x89 if store else 0x8b,(0x45 if d>=-128 else 0x85)|((reg&7)<<3)]))
        self.m.raw(struct.pack('<b',d) if d>=-128 else s32(d))
        if self.m.spill_ops is not None:
            from machine_spills import gpr_frame
            gpr_frame(self.m,start,slot,store,reg)
    def move_reg(self,source,dest):
        if source!=dest:
            self.m.raw(bytes([0x48|(4 if source>=8 else 0)|(1 if dest>=8 else 0),0x89,0xc0|((source&7)<<3)|(dest&7)]))
    def machine_imm(self,v,reg=0):
        if v in self.constregs: self.move_reg(self.constregs[v],reg)
        else: self.m.imm(v,reg)
    def enter(self,slots,hot=(),constants=()):
        pool=[12,13,14,15,3]
        self.registers={slot:reg for slot,reg in zip(hot,pool)}
        spare=pool[len(self.registers):]
        self.constregs={value:reg for value,reg in zip(constants,spare)}
        self.slots={v:i for i,v in enumerate(v for v in slots if v not in self.registers)}
        self.saved=[(reg,len(self.slots)+i) for i,reg in enumerate([*self.registers.values(),*self.constregs.values()])]
        self.used=self.maximum=len(self.slots)+len(self.saved)
        m=self.m
        m.code('55 48 89 e5 48 81 ec')
        self.framepatch=m.pos(); m.raw(b'\0'*4)
        for reg,slot in self.saved: self.reg_frame(reg,slot,True)
        for value,reg in self.constregs.items():
            m.imm(value); self.move_reg(0,reg)
        self.hit('register_slots',len(self.registers))
        self.hit('hoisted_constants',len(self.constregs))
    def leave(self):
        for reg,slot in self.saved: self.reg_frame(reg,slot,False)
        self.m.code('c9 c3')
    def load_slot(self,slot,reg=0):
        if slot in self.registers: self.move_reg(self.registers[slot],reg)
        elif reg==0: self.m.load(self.slots[slot])
        else:
            d=-8*(self.slots[slot]+1)
            self.m.raw(bytes([0x48,0x8b,(0x45 if d>=-128 else 0x85)|(reg<<3)]))
            self.m.raw(struct.pack('<b',d) if d>=-128 else s32(d))
    def save_slot(self,slot):
        if slot in self.registers: self.move_reg(0,self.registers[slot])
        else: self.m.save(self.slots[slot])
    def dec_slot(self,slot):
        if slot in self.registers:
            r=self.registers[slot]
            self.m.raw(bytes([0x48|(1 if r>=8 else 0),0xff,0xc8|(r&7)]))
        else:
            d=-8*(self.slots[slot]+1)
            self.m.raw(bytes([0x48,0xff,0x4d if d>=-128 else 0x8d]))
            self.m.raw(struct.pack('<b',d) if d>=-128 else s32(d))
    def cmp_slot_one(self,slot):
        if slot in self.registers:
            r=self.registers[slot]
            self.m.raw(bytes([0x48|(1 if r>=8 else 0),0x83,0xf8|(r&7),1]))
        else:
            self.load_slot(slot); self.m.code('48 83 f8 01')
    def finish_frame(self):
        size=align(self.maximum*8,16)
        if self.win and size>4080:
            raise NativeError('Windows direct backend currently limits a function stack frame to 4080 bytes')
        self.m.buf[self.framepatch:self.framepatch+4]=p32(size)
    def extern(self,name,dll=None):
        m=self.m
        if self.win:
            m.code('48 83 ec 20')
            m.imp(name,dll or 'msvcrt.dll')
            m.code('48 83 c4 20')
        else: m.imp(name,dll or 'libc.so.6')
    def trap(self,message):
        if message not in self.traps: self.traps[message]=self.m.new()
        return self.traps[message]
    def positive_constant_division(self,divisor,remainder,bounds=None):
        m=self.m
        self.hit('strength_reductions')
        if divisor==1:
            if remainder: m.code('31 c0')
            return
        nonnegative=bounds is not None and bounds[0]>=0
        # For a proven nonnegative bounded n and divisor 2**k-1,
        # (n & divisor)+(n >> k) is congruent to n modulo divisor.
        # This range bound guarantees the folded sum is <2*divisor.
        k=divisor.bit_length()
        if remainder and nonnegative and divisor==(1<<k)-1 and k<=31 and bounds[1]>>k<divisor:
            m.code('48 89 c1 48 c1 e9');m.raw(bytes([k]))
            m.code('48 25');m.raw(s32(divisor))
            m.code('48 01 c8 48 8d 90');m.raw(s32(-divisor))
            m.code('48 3d');m.raw(s32(divisor));m.code('48 0f 43 c2')
            self.hit('range_modulo_reductions');return
        if divisor&(divisor-1)==0 and nonnegative:
            if remainder:
                self.machine_imm(divisor-1,1);m.code('48 21 c8')
            else:
                m.code('48 c1 e8');m.raw(bytes([divisor.bit_length()-1]))
            self.hit('range_strength_reductions');return
        if divisor&(divisor-1)==0:
            # Two's complement absolute value, unsigned shift/mask, sign restore.
            m.code('49 89 c0 49 c1 f8 3f 4c 31 c0 4c 29 c0')
            if remainder:
                self.machine_imm(divisor-1,1);m.code('48 21 c8')
            else:
                m.code('48 c1 e8');m.raw(bytes([divisor.bit_length()-1]))
            m.code('4c 31 c0 4c 29 c0');return
        magic,shift=signed_magic(divisor)
        m.code('49 89 c0') # save original dividend in R8
        if not nonnegative:m.code('49 89 c1 49 c1 f9 3f') # R9=n>>63, schedule before multiplication
        # Signed high multiplication computes reciprocal quotient.
        if magic in self.constregs:
            r=self.constregs[magic]
            m.raw(bytes([0x48|(1 if r>=8 else 0),0xf7,0xe8|(r&7)]))
        else:
            m.imm(magic,1);m.code('48 f7 e9')
        if magic<0: m.code('4c 01 c2')
        if shift: m.code('48 c1 fa');m.raw(bytes([shift]))
        if not nonnegative:m.code('4c 29 ca') # subtract sign of original dividend
        else:self.hit('range_strength_reductions')
        if remainder:
            # For a Mersenne multiplier, shift/subtract has a shorter
            # dependency chain than general multiplication.
            k=divisor.bit_length()
            if divisor==(1<<k)-1:
                m.code('48 89 d0 48 c1 e0');m.raw(bytes([k]));m.code('48 29 d0 48 89 c2')
            elif divisor<1<<31:
                m.code('48 69 d2');m.raw(s32(divisor))
            else:
                self.machine_imm(divisor,1);m.code('48 0f af d1')
            m.code('4c 89 c0 48 29 d0')
        else: m.code('48 89 d0')

    def leaf(self,x,reg=0):
        if x.op=='var': self.load_slot(x.a[0],reg);return True
        if x.op=='int':self.machine_imm(x.a[0],reg);return True
        if x.op=='bool':self.m.imm(int(x.a[0]),reg);return True
        if x.op=='float':self.m.imm(struct.unpack('<Q',struct.pack('<d',x.a[0]))[0],reg);return True
        return False
    def operands(self,l,r):
        # Safe local scheduling: leaves cannot call, trap, or mutate a slot.
        # Put a complex RHS first if the LHS is a pure leaf to eliminate a spill.
        m=self.m
        if self.opt!='0' and r.op in ('var','int','bool','float'):
            self.expr(l);self.leaf(r,1)
        elif self.opt in ('2','3','s') and l.op in ('var','int','bool','float'):
            self.expr(r);m.code('48 89 c1');self.leaf(l);self.hit('scheduled_operands')
        else:
            self.expr(l);tmp=self.allocate();m.save(tmp)
            self.expr(r);m.code('48 89 c1');m.load(tmp);self.free()
    def compare_branch(self,x,target,when=True):
        # Compare-and-branch directly, avoiding temporary boolean and TEST.
        m=self.m;op,a=x.op,x.a
        if self.opt in ('2','3','s'):
            if op=='bool':
                if a[0]==when:m.jump(target)
                return
            if op=='not':self.compare_branch(a[0],target,not when);return
            if op in ('&&','||'):
                if (op=='&&' and not when) or (op=='||' and when):
                    self.compare_branch(a[0],target,when);self.compare_branch(a[1],target,when)
                else:
                    end=m.new();self.compare_branch(a[0],end,not when);self.compare_branch(a[1],target,when);m.label(end)
                return
            if op in CC_SIGN and a[0].typ!='d':
                if a[1].op=='int' and -(1<<31)<=a[1].a[0]<(1<<31):
                    self.expr(a[0]);m.code('48 3d');m.raw(s32(a[1].a[0]))
                else:self.operands(a[0],a[1]);m.code('48 39 c8')
                cc=CC_SIGN[op];m.branch(cc if when else cc^1,target)
                self.hit('fused_branches');return
        self.expr(x);m.code('48 85 c0');m.branch(NE if when else E,target)
    def runtime_invoke(self,name):
        self.m.call('rt:'+str(name))
    def runtime_expr(self,x):
        if x.op=='bytes':
            text=x.a[0];self.m.lea_string(text,7);self.m.imm(len(text.encode('utf-8')),6)
            self.runtime_invoke('literal');return
        op,args=x.a
        if op in (21,22,23):
            # No raw pointers in the source/packed format. The type-checked
            # literal resolves directly to a code label; other args are
            # evaluated once in source order before validating the job.
            fid=args[0].a[0];n=len(args)-1;k=self.allocate(n)
            for i,a in enumerate(args[1:]):self.expr(a);self.m.save(k+i)
            for i,r in enumerate((6,2,1,8,9)[:n]):self.reg_frame(r,k+i,False)
            label=('jobu32:' if op==23 else 'jobin:' if op==22 else 'fn:' if self.opt in ('2','3') else 'job:')+str(fid)
            self.m.rel('48 8d 3d',label)
            self.runtime_invoke(op);self.free(n);return
        k=self.allocate(len(args))
        for i,arg in enumerate(args):self.expr(arg);self.m.save(k+i)
        for i,r in enumerate((7,6,2,1,8)[:len(args)]):self.reg_frame(r,k+i,False)
        self.runtime_invoke(op);self.free(len(args))
    def expr(self,x):
        m=self.m; op,a=x.op,x.a
        if op in ('sys','bytes'):self.runtime_expr(x);return
        if self.leaf(x):return
        if op=='call':
            fid,args=a
            k=self.allocate(len(args))
            for i,arg in enumerate(args):
                self.expr(arg); m.save(k+i)
            if args: m.lea_slot(k)
            m.call('fn:'+str(fid))
            self.free(len(args))
            return
        if op=='sqrt':
            self.expr(a[0]);m.code('66 48 0f 6e c0 f2 0f 51 c0 66 48 0f 7e c0');return
        if op=='cast':
            to,val=a; self.expr(val)
            fr=val.typ
            if to==fr or fr=='b' and to=='i': return
            if to=='b':
                if fr=='d': m.code('48 d1 e0') # remove sign: +/-zero equal false
                m.code('48 85 c0'); m.setcc(NE)
            elif to=='d':
                m.code('f2 48 0f 2a c0 66 48 0f 7e c0')
            elif to=='i' and fr=='d':
                # CVTTSD2SI gives INT64_MIN for an unrepresentable result.
                # Exactly -2**63 is valid, and is the only valid f64 with that truncated result.
                m.code('48 89 c2 66 48 0f 6e c0 f2 48 0f 2c c0')
                m.imm(1<<63,1); m.code('48 39 c8')
                done=m.new(); m.branch(NE,done)
                m.imm(0xc3e0000000000000,1); m.code('48 39 ca')
                m.branch(NE,self.trap('float to integer out of range')); m.label(done)
            else: raise NativeError('unsupported cast')
            return
        if op in ('neg','not'):
            self.expr(a[0])
            if op=='not': m.code('48 85 c0'); m.setcc(E)
            elif x.typ=='d': m.code('48 0f ba f8 3f') # btc rax,63
            else: m.code('48 f7 d8')
            return
        if op in ('&&','||'):
            self.expr(a[0]); m.code('48 85 c0')
            end=m.new(); m.branch(E if op=='&&' else NE,end)
            self.expr(a[1]); m.label(end); return
        if op not in (*INT_OP,'/','%',*CC_SIGN):
            raise NativeError('unsupported expression '+op)
        rhs=a[1]
        if self.opt in ('2','3') and (plan:=getattr(x,'_bounded_reciprocal',None)) is not None:
            self.expr(a[0])
            from bounded_reciprocals import emit
            emit(self,plan,op=='%');return
        if self.opt in ('2','3') and op in ('/','%') and a[0].typ=='i' and rhs.op=='int' and rhs.a[0]>0:
            bounds=getattr(a[0],'_range',None)
            if self.prove_division_ranges:
                proved=getattr(x,'_proved_dividend_bounds',None)
                if proved is not None and (bounds is None or proved[1]-proved[0] < bounds[1]-bounds[0]):
                    bounds=proved
                    self.hit('proved_constant_dividends')
            self.expr(a[0]);self.positive_constant_division(rhs.a[0],op=='%',bounds);return
        if self.opt in ('2','3','s') and rhs.op=='int' and -(1<<31)<=rhs.a[0]<(1<<31):
            value=rhs.a[0];direct={'+':'48 05','-':'48 2d','*':'48 69 c0'}
            if op in direct:
                self.expr(a[0]);m.code(direct[op]);m.raw(s32(value));return
            if op in CC_SIGN:
                self.expr(a[0]);m.code('48 3d');m.raw(s32(value));m.setcc(CC_SIGN[op]);return
        self.operands(a[0],rhs)
        if a[0].typ=='d':
            m.code('66 48 0f 6e c0 66 48 0f 6e c9') # xmm0=lhs, xmm1=rhs
            if op in FLOAT_OP:
                m.code('f2 0f '+FLOAT_OP[op]+' c1 66 48 0f 7e c0')
            else:
                m.code('66 0f 2e c1') # ucomisd, NaN sets parity.
                cc=CC_FLOAT[op]
                m.code('0f '+format(0x90+cc,'02x')+' c0')
                if op in ('==','<','<='):
                    m.code('0f 9b c2 20 d0') # setnp dl; and al,dl
                elif op=='!=':
                    m.code('0f 9a c2 08 d0') # setp dl; or al,dl
                m.code('0f b6 c0')
        elif op in INT_OP: m.code(INT_OP[op])
        elif op in CC_SIGN:
            m.code('48 39 c8'); m.setcc(CC_SIGN[op])
        else:
            proof = getattr(x, '_division_proof', None) if self.prove_division_ranges and self.opt in ('2', '3') else None
            if proof is not None and proof.nonzero:
                self.hit('proved_divisor_nonzero')
            else:
                m.code('48 85 c9'); m.branch(E,self.trap('division by zero' if op=='/' else 'remainder by zero'))
            end = None
            if proof is not None and proof.no_overflow:
                self.hit('proved_division_no_overflow')
            else:
                normal=m.new(); end=m.new()
                m.code('48 83 f9 ff'); m.branch(NE,normal)
                m.imm(1<<63,2); m.code('48 39 d0'); m.branch(NE,normal)
                if op=='/': m.jump(self.trap('division overflow'))
                else: m.code('31 c0'); m.jump(end)
                m.label(normal)
            if proof is not None and proof.unsigned16:
                # Input AX is zero-extended by its proven range, so a u16
                # quotient already leaves all high bits of RAX clear.
                m.code('31 d2 66 f7 f1')  # xor edx,edx; div cx
                if op=='%': m.code('89 d0')  # high bits of RDX are clear
                self.hit('proved_u16_divisions')
            elif proof is not None and proof.unsigned32:
                # Both *values*, not merely their low words, fit u32.
                m.code('31 d2 f7 f1')  # xor edx,edx; div ecx
                if op=='%': m.code('89 d0')
                self.hit('proved_u32_divisions')
            else:
                m.code('48 99 48 f7 f9') # cqo; idiv rcx
                if op=='%': m.code('48 89 d0')
            if end is not None: m.label(end)

    def puts(self,s):
        self.m.lea_string(s,1 if self.win else 7); self.extern('puts')
    def printf_i(self,fmt):
        m=self.m
        if self.win: m.code('48 89 c2'); m.lea_string(fmt,1)
        else: m.code('48 89 c6'); m.lea_string(fmt,7); m.code('31 c0')
        self.extern('printf')
    def printval(self,ty):
        m=self.m
        if ty=='i':
            self.printf_i('%I64d\n' if self.win else '%lld\n')
        elif ty=='d':
            if self.win: m.code('48 89 c2 66 48 0f 6e c8'); m.lea_string('%.17g\n',1)
            else: m.code('66 48 0f 6e c0'); m.lea_string('%.17g\n',7); m.code('b0 01')
            self.extern('printf')
        else:
            no=m.new(); done=m.new()
            m.code('48 85 c0'); m.branch(E,no)
            self.puts('true'); m.jump(done); m.label(no); self.puts('false'); m.label(done)
    def counted(self,cond,body):
        if self.opt not in ('2','3'):return None
        if cond.op!='>' or cond.a[0].op!='var' or cond.a[0].typ!='i' or cond.a[1].op!='int' or cond.a[1].a[0]!=0:return None
        stmts=body.a[0]
        if not stmts:return None
        slot=cond.a[0].a[0]; last=stmts[-1]
        if last.op!='set' or last.a[0]!=slot:return None
        val=last.a[1]
        if val.op!='-' or val.a[0].op!='var' or val.a[0].a[0]!=slot or val.a[1].op!='int' or val.a[1].a[0]!=1:return None
        if any(slot in writes(t) for t in stmts[:-1]):return None
        return slot,stmts[:-1]
    def pack_lanes(self,a,b,xmm):
        # RAX/RCX scalar bits -> packed SSE2 register, two independent 64-bit lanes.
        m=self.m;self.leaf(a,0);self.leaf(b,1)
        m.code('66 48 0f 6e '+format(0xc0|(xmm<<3),'02x'))
        m.code('66 48 0f 6e d1') # XMM2 = RCX
        m.code('66 0f 6c '+format(0xc2|(xmm<<3),'02x'))
    def unpack_lanes(self,a,b):
        m=self.m
        m.code('66 48 0f 7e c0');self.save_slot(a)
        m.code('66 0f 73 d8 08 66 48 0f 7e c0');self.save_slot(b)
    def simd_countdown(self,slot,prefix,end):
        # Auto-vectorize paired independent scalar recurrences. The two states
        # remain in XMM0 across iterations; invariant factors stay in XMM1.
        if self.opt!='3' or len(prefix)!=2 or any(t.op!='set' for t in prefix):return False
        l,r=prefix;xs,xe=l.a;ys,ye=r.a
        if xs==ys or slot in (xs,ys) or xe.op!=ye.op or xe.typ!=ye.typ:return False
        op=xe.op
        if xe.typ=='d' and op in FLOAT_OP:opcode='66 0f '+FLOAT_OP[op]+' c1'
        elif xe.typ=='i' and op in ('+','-'):opcode='66 0f '+('d4' if op=='+' else 'fb')+' c1'
        else:return False
        for v,x in ((xs,xe),(ys,ye)):
            if x.a[0].op!='var' or x.a[0].a[0]!=v:return False
            factor=x.a[1]
            if factor.op not in ('var','int','float') or reads(factor)&{xs,ys,slot}:return False
        m=self.m
        self.pack_lanes(xe.a[0],ye.a[0],0)
        self.pack_lanes(xe.a[1],ye.a[1],1)
        start=m.new();m.label(start);m.code(opcode);self.dec_slot(slot);m.branch(NE,start)
        self.unpack_lanes(xs,ys);m.label(end)
        self.hit('simd_loops');self.hit('simd_lanes',2)
        return True
    def loop(self,cond,body):
        m=self.m; counted=self.counted(cond,body)
        if counted:
            slot,prefix=counted;end=m.new();start=m.new()
            self.compare_branch(cond,end,False)
            if self.simd_countdown(slot,prefix,end):return
            self.hit('counted_loops')
            # Pair unroll only modest loop bodies that contain no early return.
            if self.opt=='3' and prefix and sum(sum(1 for _ in walk(z)) for z in prefix)<=40 and not any(z.op=='return' for t in prefix for z in walk(t)):
                tail=m.new();self.cmp_slot_one(slot);m.branch(LE,tail)
                m.label(start)
                for _ in range(2):self.statements(prefix);self.dec_slot(slot)
                self.cmp_slot_one(slot);m.branch(G,start)
                m.label(tail);self.load_slot(slot);m.code('48 85 c0');m.branch(E,end)
                self.statements(prefix);self.dec_slot(slot)
                self.hit('unrolled_loops')
            else:
                m.label(start);self.statements(prefix);self.dec_slot(slot);m.branch(NE,start)
            m.label(end);return
        start=m.new();end=m.new()
        if self.opt in ('2','3'):
            self.compare_branch(cond,end,False)
            m.label(start);self.block(body);self.compare_branch(cond,start,True);m.label(end)
            self.hit('rotated_loops')
        else:
            m.label(start);self.compare_branch(cond,end,False);self.block(body);m.jump(start);m.label(end)
    def statements(self,stmts):
        m=self.m
        for s in stmts:
            op,a=s.op,s.a
            if op=='decl':
                self.expr(a[2]);self.save_slot(a[0])
            elif op=='set':
                self.expr(a[1]);self.save_slot(a[0])
            elif op=='return':
                self.expr(a[0]);self.leave()
            elif op=='print':
                self.expr(a[0]);self.printval(a[0].typ)
            elif op=='callstmt':self.expr(a[0])
            elif op=='block':self.block(s)
            elif op=='if':
                no=m.new();end=m.new();self.compare_branch(a[0],no,False)
                self.block(a[1]);m.jump(end);m.label(no);self.block(a[2]);m.label(end)
            elif op=='while':self.loop(a[0],a[1])
            else:raise NativeError('unsupported statement '+op)
    def block(self,b):self.statements(b.a[0])
    def collect(self,node,slots):
        if node.op in ('decl','set','var'):slots.add(node.a[0])
        for part in node.a:
            if hasattr(part,'op'):self.collect(part,slots)
            elif isinstance(part,tuple):
                for child in part:
                    if hasattr(child,'op'):self.collect(child,slots)
    def frequency(self,node,counts,constants,weight=1):
        if node.op in ('var','decl','set'):
            slot=node.a[0];counts[slot]=counts.get(slot,0)+weight
        if weight>1 and node.op in ('/','%') and node.typ=='i' and node.a[1].op=='int' and not hasattr(node,'_bounded_reciprocal'):
            d=node.a[1].a[0]
            b=getattr(node.a[0],'_range',None);k=d.bit_length()
            folded=node.op=='%' and d>1 and b is not None and b[0]>=0 and d==(1<<k)-1 and k<=31 and b[1]>>k<d
            if d>1 and d&(d-1) and not folded:
                v,_=signed_magic(d);constants[v]=constants.get(v,0)+weight
        if node.op=='while':weight=min(4096,weight*16)
        for part in node.a:
            if hasattr(part,'op'):self.frequency(part,counts,constants,weight)
            elif isinstance(part,tuple):
                for child in part:
                    if hasattr(child,'op'):self.frequency(child,counts,constants,weight)
    def function(self,f):
        m=self.m;m.label('fn:'+str(f.id))
        slots=set(range(len(f.args)));self.collect(f.body,slots)
        counts={};constants={};self.frequency(f.body,counts,constants)
        hot=sorted(counts,key=lambda v:(-counts[v],v))[:5] if self.opt in ('2','3') else []
        cached=sorted(constants,key=lambda v:-constants[v]) if self.opt in ('2','3') else []
        self.enter(sorted(slots),hot,cached)
        for i in range(len(f.args)):
            # Custom internal ABI: R10 points to descending 8-byte arg slots.
            d=-8*i
            if d>=-128: m.code('49 8b 42');m.raw(struct.pack('<b',d))
            else: m.code('49 8b 82');m.raw(s32(d))
            self.save_slot(i)
        if f.body.op=='block':
            self.block(f.body)
            m.code('0f 0b')  # impossible fallthrough after static return checking
        else: self.expr(f.body); self.leave()
        self.finish_frame()
    def main(self):
        m=self.m; m.label('main')
        if m.runtime_data:
            m.code('89 f8');m.rel('48 89 05','rt:argc');m.rel('48 89 35','rt:argv')
        self.enter([0] if self.tests else [])
        if self.tests:
            tests=[f for f in self.fs if f.test]
            if not tests: raise NativeError('no tests; define &ID=boolean_expression')
            m.imm(0); m.save(0)
            for f in tests:
                m.call('fn:'+str(f.id)); m.code('48 85 c0')
                no=m.new(); end=m.new(); m.branch(E,no)
                m.load(0); m.code('48 ff c0'); m.save(0)
                self.puts('PASS &'+str(f.id)); m.jump(end); m.label(no)
                self.puts('FAIL &'+str(f.id)); m.label(end)
            m.load(0); self.printf_i(('%I64d' if self.win else '%lld')+f'/{len(tests)} passed\n')
            m.load(0); m.imm(len(tests),1); m.code('48 39 c8'); m.setcc(NE)
        else:
            if not any(f.id==0 for f in self.fs): raise NativeError('missing entry function @0()i')
            m.call('fn:0')
            m.code('48 3d ff 00 00 00'); m.branch(A,self.trap('exit status out of range'))
        if self.win:
            m.code('48 89 c1'); self.extern('exit'); m.code('0f 0b')
        else: self.leave()
        self.finish_frame()
    def handlers(self):
        m=self.m
        for msg,label in self.traps.items():
            m.label(label)
            text='Niral trap: '+msg+'\n'
            # Each handler is entered with 16-byte aligned RSP.
            if not self.win:
                m.imm(1); m.imm(2,7); m.lea_string(text,6); m.imm(len(text.encode()),2); m.code('0f 05')
                m.imm(70,7)
                if self.freestanding: m.imm(60); m.code('0f 05')
                else: self.extern('exit')
            else:
                # GetStdHandle(STD_ERROR_HANDLE), then WriteFile with its fifth
                # argument in stack slot 32 and a local bytes-written at slot 40.
                m.imm(-12,1); self.extern('GetStdHandle','kernel32.dll')
                m.code('48 89 c1'); m.lea_string(text,2)
                m.code('41 b8'); m.raw(p32(len(text.encode())))
                m.code('48 83 ec 30 4c 8d 4c 24 28 48 c7 44 24 20 00 00 00 00')
                m.imp('WriteFile','kernel32.dll'); m.code('48 83 c4 30')
                m.imm(70,1); self.extern('exit')
            m.code('0f 0b')
    def generate(self):
        m=self.m
        if self.freestanding:
            if self.win or self.tests:
                raise NativeError('freestanding mode supports Linux x64 executable builds, not Windows or test runners')
            def has_print(node):
                if node.op=='print': return True
                return any(has_print(p) if hasattr(p,'op') else any(has_print(x) for x in p if hasattr(x,'op')) if isinstance(p,tuple) else False for p in node.a)
            if any(has_print(f.body) for f in self.fs):
                raise NativeError('freestanding mode currently supports computation without print instructions')
            m.label('entry'); m.code('31 ed 48 83 e4 f0')
            m.call('main'); m.code('89 c7'); m.imm(60); m.code('0f 05 0f 0b')
        elif not self.win:
            # System V ELF entry ABI. Delegate C runtime initialization to the
            # glibc startup entry; all program instructions are generated here.
            m.label('entry')
            m.code('31 ed 49 89 d1 5e 48 89 e2 48 83 e4 f0 50 54 45 31 c0 31 c9')
            m.rel('48 8d 3d','main')
            m.imp('__libc_start_main','libc.so.6'); m.code('f4')
        for f in self.fs:
            if f.body.op == 'foreign':
                from foreign_abi import emit
                emit(self, f, self.opt in ('2','3'))
            else:
                self.function(f)
        self.main()
        if m.runtime_data:
            from runtime_x64 import Runtime
            Runtime(self).emit(self.runtime_ops,self.runtime_literals)
        if self.parallel_records_used:
            from parallel_records import emit_runtime
            from runtime_x64 import Runtime
            emit_runtime(Runtime(self))
        self.handlers()
        if self.opt=='3':
            n,k=m.relax();self.hit('shortened_branches',n);self.hit('removed_jumps',k)
        m.append_strings()
        return make_static_elf(m) if self.freestanding else make_pe(m) if self.win else make_elf(m)

def make_static_elf(m):
    if m.imports: raise NativeError('unexpected external import in freestanding mode')
    base=0x400000; phoff=64; nph=2; codeoff=align(phoff+nph*56,16)
    code=m.finalize(base+codeoff,{})
    size=codeoff+len(code)
    eh=struct.pack('<16sHHIQQQIHHHHHH',b'\x7fELF\x02\x01\x01'+b'\0'*9,2,62,1,base+codeoff+m.labels['entry'],phoff,0,0,64,56,nph,0,0,0)
    load=struct.pack('<IIQQQQQQ',1,5,0,base,base,size,size,0x1000)
    stack=struct.pack('<IIQQQQQQ',0x6474e551,6,0,0,0,0,0,16)
    return (eh+load+stack).ljust(codeoff,b'\0')+code

def make_elf(m):
    base=0x400000; code_off=0x1000
    data_off=align(code_off+m.pos(),0x1000)
    data_base=base+data_off
    data=bytearray()
    def add(b,alignment=1):
        data.extend(b'\0'*(align(len(data),alignment)-len(data)))
        k=len(data); data.extend(b); return k
    rt_globals=add(b'\0'*24,8) if m.runtime_data else None
    strs=bytearray(b'\0')
    def name(s):
        k=len(strs); strs.extend(s.encode()+b'\0'); return k
    # Preserve libc-only layout exactly; add one DT_NEEDED per extra SONAME.
    needed=[name(lib) for lib in dict.fromkeys(('libc.so.6',*m.imports.values()))]
    names={n:name(n) for n in m.imports}
    str_off=add(strs)
    sym=b'\0'*24+b''.join(struct.pack('<IBBHQQ',o,0x12,0,0,0,0) for o in names.values())
    sym_off=add(sym,8)
    count=len(names)+1
    chains=[0]+[i+1 if i<count-1 else 0 for i in range(1,count)]
    hash_off=add(struct.pack('<'+'I'*(3+count),1,count,1 if count>1 else 0,*chains),4)
    got_off=add(b'\0'*(8*len(names)),8)
    slots={'imp:'+n:data_base+got_off+8*i for i,n in enumerate(names)}
    reloc=b''.join(struct.pack('<QQq',slots['imp:'+n],((i+1)<<32)|6,0) for i,n in enumerate(names))
    rel_off=add(reloc,8)
    tags=[(1,off) for off in needed]+[(4,data_base+hash_off),(5,data_base+str_off),(6,data_base+sym_off),(10,len(strs)),(11,24),
          (7,data_base+rel_off),(8,len(reloc)),(9,24),(24,0),(0,0)]
    dynamic=b''.join(struct.pack('<qQ',k,v) for k,v in tags)
    dyn_off=add(dynamic,8)
    memsize=len(data)
    if m.runtime_data:
        from buffer_runtime import MAX_HANDLES
        table=align(memsize,16)
        slots.update({'rt:next':data_base+rt_globals,'rt:argc':data_base+rt_globals+8,
                      'rt:argv':data_base+rt_globals+16,'rt:table':data_base+table})
        memsize=table+MAX_HANDLES*16
    # Unnamed semaphores and descriptors live in loader-zeroed writable memory.
    # Non-job programs keep the old segment layout byte-for-byte.
    if 'rt:pool_dispatch' in m.labels:
        from parallel_pool import pool_layout
        layout,pool_bytes=pool_layout();start=align(memsize,64)
        for name,offset in layout.items():slots['rt:pool_'+name]=data_base+start+offset
        memsize=start+pool_bytes
    code=m.finalize(base+code_off,slots)
    interp=b'/lib64/ld-linux-x86-64.so.2\0'
    nph=6; phoff=64; interpoff=phoff+nph*56
    eh=struct.pack('<16sHHIQQQIHHHHHH',b'\x7fELF\x02\x01\x01'+b'\0'*9,2,62,1,base+code_off+m.labels['entry'],phoff,0,0,64,56,nph,0,0,0)
    def ph(t,flags,off,addr,sz,mem,a):
        return struct.pack('<IIQQQQQQ',t,flags,off,addr,addr,sz,mem,a)
    phdrs=b''.join([
        ph(6,4,phoff,base+phoff,nph*56,nph*56,8),
        ph(3,4,interpoff,base+interpoff,len(interp),len(interp),1),
        ph(1,5,0,base,code_off+len(code),code_off+len(code),0x1000),
        ph(1,6,data_off,data_base,len(data),memsize,0x1000),
        ph(2,6,data_off+dyn_off,data_base+dyn_off,len(dynamic),len(dynamic),8),
        ph(0x6474e551,6,0,0,0,0,16),
    ])
    image=eh+phdrs+interp
    return image.ljust(code_off,b'\0')+code+b'\0'*(data_off-code_off-len(code))+data

def make_pe(m):
    # PE32+ x64, fixed preferred image base; all generated code is RIP relative.
    # OS loader fills IAT. No assembler/linker, no external C compiler.
    section_align=0x1000; file_align=0x200
    text_rva=0x1000
    data_rva=align(text_rva+m.pos(),section_align)
    data=bytearray()
    def add(b,a=1):
        data.extend(b'\0'*(align(len(data),a)-len(data)))
        off=len(data); data.extend(b); return data_rva+off
    groups={}
    for n,dll in m.imports.items(): groups.setdefault(dll,[]).append(n)
    idt=add(b'\0'*(20*(len(groups)+1)),4)
    descriptors=[]; external={}; iat_first=None; iat_end=None
    # Import name tables / import addresses, by DLL.
    hints={}
    for dll,names in groups.items():
        for name in names: hints[name]=add(b'\0\0'+name.encode()+b'\0',2)
    for dll,names in groups.items():
        dllname=add(dll.encode()+b'\0')
        thunks=b''.join(p64(hints[n]) for n in names)+p64(0)
        ilt=add(thunks,8)
        descriptors.append([ilt,dllname,names,thunks])
    # Keep IAT tables together for the directory entry.
    for i,(ilt,dllname,names,thunks) in enumerate(descriptors):
        iat=add(thunks,8)
        if iat_first is None: iat_first=iat
        iat_end=iat+len(thunks)
        for j,n in enumerate(names): external['imp:'+n]=iat+8*j
        off=idt-data_rva+i*20
        data[off:off+20]=struct.pack('<IIIII',ilt,0,0,dllname,iat)
    code=m.finalize(text_rva,external)
    headers_size=file_align
    code_size=align(len(code),file_align); data_size=align(len(data),file_align)
    code_ptr=headers_size; data_ptr=code_ptr+code_size
    img_size=align(data_rva+len(data),section_align)
    dos=bytearray(0x80); dos[:2]=b'MZ'; dos[0x3c:0x40]=p32(0x80)
    # COFF: executable, large address aware, relocations stripped.
    coff=struct.pack('<HHIIIHH',0x8664,2,0,0,0,240,0x23)
    opt=bytearray(240)
    struct.pack_into('<HBBIIIIIQIIHHHHHHIIIIHHQQQQII',opt,0,
        0x20b,0,1,code_size,data_size,0,text_rva+m.labels['main'],text_rva,
        0x140000000,section_align,file_align,6,0,0,0,6,0,0,img_size,headers_size,0,3,0x100,
        0x400000,0x1000,0x100000,0x1000,0,16)
    # Import directory and IAT directory.
    struct.pack_into('<II',opt,112+8, idt,20*(len(groups)+1))
    struct.pack_into('<II',opt,112+12*8, iat_first or 0,(iat_end-iat_first) if iat_first is not None else 0)
    def section(name,vs,rva,rs,rp,flags):
        return struct.pack('<8sIIIIIIHHI',name,vs,rva,rs,rp,0,0,0,0,flags)
    sh=section(b'.text',len(code),text_rva,code_size,code_ptr,0x60000020)+section(b'.data',len(data),data_rva,data_size,data_ptr,0xc0000040)
    headers=bytes(dos)+b'PE\0\0'+coff+bytes(opt)+sh
    if len(headers)>headers_size: raise NativeError('PE header layout exceeds reserved header space')
    return headers.ljust(headers_size,b'\0')+code.ljust(code_size,b'\0')+bytes(data).ljust(data_size,b'\0')

def host_target():
    import platform
    if platform.machine().lower() not in ('x86_64','amd64'):
        raise NativeError('direct backend supports x86-64; use --target to cross-compile or --backend c')
    if sys.platform.startswith('linux'): return 'linux-x64'
    if sys.platform=='win32': return 'windows-x64'
    raise NativeError('direct backend supports Linux and Windows x86-64; use --backend c or --target')

def generate(fs,target=None,tests=False,opt='3',freestanding=False,report=None,*,allow_ffi=(),inline_buffers=True,hoist_buffer_ranges=True,register_arithmetic=True,prove_division_ranges=False, prove_indexed_records=False, bind_reused_args=True, split_slots=True, exact_fp_scales=True, hoist_loop_values=True, eager_buffer_descriptors=True, packed_bytes=True, packed_doubles=True, ordered_dots=True, row_tiles=True, array_streams=True, batch_workers=1, batch_min_records=0, schedule_float_inlines=True, induction_tables=True, polynomial_loops=True, packed_reductions=True, bounded_reciprocals=True, extra_fp_registers=True, local_lane_simd=True, small_select_loops=True, integer_affine_sharing=True, cached_field_spans=True, scheduled_quotient_trees=True, branchless_integer_updates=True, direct_fp_memory=True, affine_streams=True, machine_spill_allocation=False, machine_value_dce=False, vector_chains=False):
    target=target or host_target()
    if target not in ('linux-x64','windows-x64'): raise NativeError('unsupported native target '+target)
    stats=report if report is not None else {}
    if allow_ffi or any(f.body.op == 'foreign' for f in fs):
        from foreign_abi import authorize
        authorize(fs, allow_ffi, target, freestanding, NativeError)
    from aggregate_types import present,lower
    if present(fs):
        from niral import Checker
        fs=lower(fs,Checker)
    if not (1<=batch_workers<=64 and 0<=batch_min_records<=67108864):
        raise NativeError('batch workers must be 1..64; minimum records 0..67108864')
    if batch_workers>1 and (target!='linux-x64' or opt!='3' or freestanding):
        raise NativeError('parallel records require native Linux x64 at -O3')
    if prove_indexed_records and (target!='linux-x64' or opt!='3' or freestanding or not inline_buffers or not hoist_buffer_ranges):
        raise NativeError('--prove-indexed-records requires normal Linux x64 at -O3 with buffer inlining and range hoisting enabled')
    if prove_division_ranges and (target!='linux-x64' or opt not in ('2','3') or freestanding):
        raise NativeError('--prove-division-ranges requires normal Linux x64 with -O2 or -O3')
    from parallel_jobs import validate_jobs, callee_id, is_map
    kernels=validate_jobs(fs,walk,NativeError)
    if kernels and (target!='linux-x64' or freestanding):
        op=next(n.a[0] for f in fs for n in walk(f.body) if is_map(n))
        raise NativeError(f'x{op} parallel map requires normal Linux x64/glibc 2.34+')
    fs=optimize(fs,opt,stats)
    if opt=='3':
        from specialize import specialize
        fs=specialize(fs,stats)
        from block_inline import expand
        # A complete record driver is the dispatch/proof boundary. Do not
        # inline it away before the backend can prove the loop independent.
        preserve=frozenset()
        if batch_workers>1 and inline_buffers and hoist_buffer_ranges and row_tiles and ordered_dots and not kernels:
            from parallel_records import analyze
            preserve={f.id for f in fs if analyze(f) is not None}
        fs=expand(fs,stats,opt,bind_reused_args=bind_reused_args,preserve_functions=preserve)
        from invariant import hoist
        fs=hoist(fs,stats)
    if opt in ('2','3','s'):
        byid={f.id:f for f in fs}
        roots=[f.id for f in fs if f.test] if tests else [0]
        todo=list(roots);reachable=set()
        while todo:
            fid=todo.pop()
            if fid in reachable or fid not in byid:continue
            reachable.add(fid)
            todo.extend(c for z in walk(byid[fid].body) if (c:=callee_id(z)) is not None)
        stats['removed_functions']=len(fs)-len(reachable)
        fs=[f for f in fs if f.id in reachable]
    if opt=='3' and target=='linux-x64' and not freestanding and small_select_loops and not kernels and batch_workers==1:
        from small_select_loops import apply as specialize_small_loops
        budget=[4096,32768]
        fs=[specialize_small_loops(f,stats,budget,residual=integer_affine_sharing) for f in fs]
    if opt=='3' and target=='linux-x64' and not freestanding and integer_affine_sharing and not kernels and batch_workers==1:
        from affine_bases import apply as share_affine
        budget=[10,32768]
        fs=[share_affine(f,stats,budget) for f in fs]
    if opt=='3' and target=='linux-x64' and not freestanding and hoist_loop_values:
        from loop_values import hoist_loop_values as move_loop_values
        fs=[move_loop_values(f,stats) for f in fs]
    if opt=='3' and target=='linux-x64' and not freestanding and (induction_tables or polynomial_loops or packed_reductions):
        # Share the bounded-loop filter. Ordinary code neither imports exact
        # arithmetic nor walks its trees twice to select these two passes.
        def small_loop(n):
            if n.op!='while':return False
            cond=n.a[0]
            return cond.op=='<' and cond.a[1].op=='int' and 8<=cond.a[1].a[0]<=64
        candidates={f.id for f in fs if any(small_loop(n) for n in walk(f.body))}
        if candidates and polynomial_loops:
            from polynomial_loops import apply as lower_recurrences
            budget=[100000,12]  # range-proof visits and lifted values per module
            fs=[lower_recurrences(f,stats,budget) if f.id in candidates else f for f in fs]
        if candidates and induction_tables:
            from induction_tables import apply as apply_induction_tables
            budget=[32768,262144]  # table bytes; explicitly evaluated scalar elements
            fs=[apply_induction_tables(f,stats,budget) if f.id in candidates else f for f in fs]
        if candidates and packed_reductions:
            from packed_reductions import annotate as annotate_packed_reductions
            budget=[90000]
            fs=[annotate_packed_reductions(f,budget) if f.id in candidates else f for f in fs]
    if opt in ('2','3'):
        from typed_x64 import TypedCompiler
        return TypedCompiler(fs,target,tests,opt,freestanding,stats,inline_buffers=inline_buffers,hoist_buffer_ranges=hoist_buffer_ranges,register_arithmetic=register_arithmetic,prove_division_ranges=prove_division_ranges,prove_indexed_records=prove_indexed_records,split_slots=split_slots,exact_fp_scales=exact_fp_scales,eager_buffer_descriptors=eager_buffer_descriptors,packed_bytes=packed_bytes,packed_doubles=packed_doubles,ordered_dots=ordered_dots,row_tiles=row_tiles,array_streams=array_streams,batch_workers=batch_workers,batch_min_records=batch_min_records,schedule_float_inlines=schedule_float_inlines,bounded_reciprocals=bounded_reciprocals,extra_fp_registers=extra_fp_registers,local_lane_simd=local_lane_simd,cached_field_spans=(cached_field_spans and target=='linux-x64' and opt=='3' and not freestanding and not kernels and batch_workers==1),scheduled_quotient_trees=(scheduled_quotient_trees and target=='linux-x64' and opt=='3' and not freestanding and not kernels and batch_workers==1),branchless_integer_updates=(branchless_integer_updates and target=='linux-x64' and opt=='3' and not freestanding and not kernels and batch_workers==1),affine_streams=affine_streams,machine_spill_allocation=(machine_spill_allocation and target=='linux-x64' and opt=='3' and not freestanding and not kernels),vector_chains=(vector_chains and not kernels),machine_value_dce=(machine_value_dce and target=='linux-x64' and opt=='3' and not freestanding and not kernels),direct_fp_memory=(direct_fp_memory and target=='linux-x64' and opt=='3' and not freestanding and not kernels)).generate()
    return Compiler(fs,target,tests,opt,freestanding,stats).generate()
