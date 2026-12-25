"""Typed x64 backend: scalar doubles stay in XMM registers, direct register ABI."""
from __future__ import annotations
import struct
from collections import Counter
from native_x64 import Compiler, CC_FLOAT, CC_SIGN, FLOAT_OP, E,NE,B,AE,BE,A,P,NP,s32,p64
from optimizer import walk,reads,writes
from slot_reuse import compact
import integer_registers

FP_ARG_REGS=8
SLICE_ACCESS_OPS=frozenset((1,2,3,7,8,16,17))
# This minimal allowlist contains accesses, an argc load, and a terminating
# exit. Unknown operations (including free/resize and file I/O) disable reuse.
SLICE_SAFE_OPS=SLICE_ACCESS_OPS|{10,14}

def exact_scale_reciprocal_bits(value):
    """Binary64 normal signed power of two with a normal exact reciprocal."""
    bits = struct.unpack('<Q', struct.pack('<d', value))[0]
    exponent = (bits >> 52) & 0x7ff
    if not 1 <= exponent <= 2045 or bits & ((1 << 52) - 1):
        return None
    # For c = +/- 2**(exponent-1023), 1/c has biased exponent 2046-exponent.
    # Construct the constant directly; no host division or approximate inverse.
    return (bits & (1 << 63)) | ((2046 - exponent) << 52)

class TypedCompiler(Compiler):
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw)
        self.fp_regs={};self.fp_saved=[];self.fp_constants={}
        self.fp_scratch=FP_ARG_REGS
        self.private_fp_prepared=None;self.private_fp_plan=None
        self.fnmap={f.id:f for f in self.fs}
        self.current_ret='i';self.current_types={};self.inline_returns=[]
        self.slice_cache={}
        self.eager_descriptors={}
        self.slice_safe_functions=None
        # A worker count alone does not imply a parallel dispatch. Preserve
        # the identical serial code when the existing driver proof admits no
        # function; actual threaded callbacks retain the previous emitter.
        self.vector_chains=(self.vector_chains and self.opt=='3' and self.target=='linux-x64'
                            and not self.freestanding and not self.runtime_ops&{21,22,23}
                            # The late machine passes do not have precise
                            # 16-byte frame access semantics for this emitter.
                            and not (self.machine_spill_allocation or self.machine_value_dce)
                            and not any(f.body.op=='foreign' for f in self.fs))
        self._chain_work={}
        if (self.direct_fp_memory or self.machine_spill_allocation or self.machine_value_dce or self.vector_chains) and self.batch_workers>1:
            from parallel_records import eligible,analyze
            if eligible(self) and any(analyze(f) is not None for f in self.fs):
                self.direct_fp_memory=False
                self.machine_spill_allocation=False
                self.machine_value_dce=False
                self.vector_chains=False
    def enable_buffer_slices(self):
        return (self.opt=='3' and self.inline_buffers and
                getattr(self,'hoist_buffer_ranges',True))
    def has_buffer_descriptor(self,slot):
        return slot in self.slice_cache or slot in self.eager_descriptors
    def find_slice_safe_functions(self):
        # Compute a conservative transitive effect summary for the optimized
        # call graph, including mutually recursive SCCs, in linear time.
        callers={fid:set() for fid in self.fnmap}
        unsafe=set()
        for fid,f in self.fnmap.items():
            for n in walk(f.body):
                if ((n.op=='sys' and n.a[0] not in SLICE_SAFE_OPS) or n.op in ('bytes','foreign')):
                    unsafe.add(fid)
                elif n.op=='call':
                    callee=n.a[0]
                    if callee in callers:callers[callee].add(fid)
                    else:unsafe.add(fid)
        todo=list(unsafe)
        while todo:
            for caller in callers[todo.pop()]-unsafe:
                unsafe.add(caller)
                todo.append(caller)
        return self.fnmap.keys()-unsafe
    def loop(self,cond,body):
        if self._chain_work and not getattr(self,'_chain_slow',False):
            from vector_chains import loop as emit_chain_loop
            if emit_chain_loop(self,cond,body):return
        if self.opt=='3' and self.local_lane_simd and self.fp_scratch==FP_ARG_REGS and not getattr(self,'_skip_local_lane_simd',False):
            from local_lane_simd import emit as emit_local_lanes
            if emit_local_lanes(self,cond,body):return
        if self.fp_scratch==FP_ARG_REGS and getattr(cond,'_packed_reduction_trip',None) and not getattr(self,'_skip_packed_reductions',False):
            from packed_reductions import emit
            if emit(self,cond,body):return
        if not (self.enable_buffer_slices() and self.runtime_ops&SLICE_ACCESS_OPS):
            return super().loop(cond,body)
        from buffer_ranges import emit_proved_buffer_loop
        if self.fp_scratch==FP_ARG_REGS and not getattr(self,'_skip_span_proof',False):
            from row_tiles import emit as emit_rows
            if emit_rows(self,cond,body):return
            from ordered_dots import emit as emit_dots
            if emit_dots(self,cond,body):return
            from array_streams import emit as emit_streams
            if emit_streams(self,cond,body):return
            if self.prove_indexed_records:
                from indexed_records import emit as emit_indexed
                if emit_indexed(self,cond,body):return
            if emit_proved_buffer_loop(self,cond,body):return
        from affine_streams import emit as emit_affine
        if emit_affine(self,cond,body):return
        if self.slice_safe_functions is None:
            self.slice_safe_functions=self.find_slice_safe_functions()
        changed=writes(cond)|writes(body)
        counts=Counter();types={};byte_sites=Counter()
        for tree in (cond,body):
            for n in walk(tree):
                if n.op=='bytes' or n.op=='call' and n.a[0] not in self.slice_safe_functions:
                    return super().loop(cond,body)
                if n.op!='sys':continue
                op,args=n.a
                if op not in SLICE_SAFE_OPS:return super().loop(cond,body)
                if op not in SLICE_ACCESS_OPS or args[0].op!='var':continue
                slot=args[0].a[0]
                if slot not in changed and not self.has_buffer_descriptor(slot):
                    counts[slot]+=1
                    types.setdefault(slot,set()).add(op)
                    if op in (2,3):byte_sites[slot]+=1
        # A small cache avoids inflating frames in loops with many handles.
        # The outer loop can supply a shared cache to nested loops.
        handles=[slot for slot,count in counts.most_common(2)]
        if not handles:return super().loop(cond,body)
        # Once the global effect proof allows reuse, a null-sentinel descriptor
        # can move lookup failure handling off the per-access success path.
        # Keep the existing parallel/map host code generation stable; this
        # activation and its benefit have been validated for serial programs.
        eager=(self.target=='linux-x64' and self.eager_descriptors_enabled
               and not self.freestanding and not self.runtime_ops & {21,22,23}
               and sum(byte_sites[h] for h in handles)>=2
               and not getattr(self,'_skip_span_proof',False))
        if eager:
            from buffer_descriptors import open_descriptor,cold
            infos={slot:open_descriptor(self,slot,types[slot]) for slot in handles}
            old=self.eager_descriptors
            self.eager_descriptors={**old,**infos}
            self.hit('buffer_slice_cache_loops')
            try:super().loop(cond,body)
            finally:self.eager_descriptors=old
            end=self.m.new();self.m.jump(end)
            for v in infos.values():cold(self,v)
            self.m.label(end);self.free(sum(v.slots for v in infos.values()))
            return
        nslots=2*len(handles)
        start=self.allocate(nslots)
        old=self.slice_cache
        self.slice_cache={**old,**{slot:(start+2*i,start+2*i+1) for i,slot in enumerate(handles)}}
        # No lookup is moved ahead of the first actual access, even for an
        # invalid handle, short-circuit condition, or zero-trip loop.
        self.m.code('31 c0')
        for slot in handles:self.m.save(self.slice_cache[slot][0])
        self.hit('buffer_slice_cache_loops')
        super().loop(cond,body)
        self.slice_cache=old
        self.free(nslots)
    def runtime_expr(self,x):
        if getattr(self,'_affine_stream_sites',None):
            from affine_streams import access
            if access(self,x):return
        if self.direct_fp_memory:
            from direct_fp_memory import emit
            if emit(self,x):return
        if getattr(self,'_fixed_buffer_region',None):
            from fixed_buffer_regions import emit_access
            if emit_access(self,x):return
        from buffer_ranges import emit_proved_buffer_access
        if x.op=='sys' and emit_proved_buffer_access(self,x):return
        if x.op!='sys' or not (self.slice_cache or self.eager_descriptors):
            return super().runtime_expr(x)
        op,args=x.a
        if op not in SLICE_ACCESS_OPS or args[0].op!='var':
            return super().runtime_expr(x)
        slot=args[0].a[0]
        if slot in self.eager_descriptors:
            from buffer_descriptors import emit
            emit(self,x,self.eager_descriptors[slot])
            self.hit('inlined_checked_buffer_accesses')
            self.hit('buffer_slice_cached_accesses');return
        if slot not in self.slice_cache:
            return super().runtime_expr(x)
        # The handle is an invariant, effect-free variable. Evaluate the
        # remaining arguments once and in order. This preserves traps and
        # effects even on the first failed access.
        if len(args)==2:
            self.expr(args[1]);self.move_reg(0,6)
        elif len(args)==3:
            save=self.allocate()
            self.expr(args[1]);self.m.save(save)
            self.expr(args[2]);self.move_reg(0,2)
            self.reg_frame(6,save,False);self.free()
        from runtime_x64 import Runtime
        Runtime(self).inline_access(op,self.slice_cache[slot],lambda:self.gload(slot,7))
        self.hit('inlined_checked_buffer_accesses')
        self.hit('buffer_slice_cached_accesses')
    def enable_integer_scheduling(self):
        return self.opt=='3' and getattr(self,'register_arithmetic',True)
    def rex(self,reg=0,rm=0,w=False):
        x=0x40|(8 if w else 0)|(4 if reg>=8 else 0)|(1 if rm>=8 else 0)
        if x!=0x40:self.m.raw(bytes([x]))
    def sse(self,prefix,opcode,dst,src):
        start=self.m.pos()
        if prefix:self.m.code(prefix)
        self.rex(dst,src);self.m.raw(bytes([0x0f,opcode,0xc0|((dst&7)<<3)|(src&7)]))
        if self.m.spill_ops is not None:
            from machine_spills import record,sse_roles
            record(self.m,start,*sse_roles(prefix,opcode,dst,src),kind='sse_reg',prefix=prefix,opcode=opcode,reg=dst,src=src)
    def fmove(self,src,dst):
        if src==dst:return
        # Only the low 64 bits are a Niral scalar. A reg-to-reg MOVSD
        # merges the destination's old upper lane, making independent
        # copies depend on that old register. MOVAPD copies both lanes
        # and does not add that false dependency. Keep the Win64 ABI's
        # nonvolatile upper halves untouched by these scalar copies.
        if self.win and dst>=6:self.sse('f2',0x10,dst,src)
        else:self.sse('66',0x28,dst,src)
    def fmem(self,prefix,opcode,reg,slot):
        start=self.m.pos()
        d=-8*(slot+1)
        if prefix:self.m.code(prefix)
        self.rex(reg,5)
        self.m.raw(bytes([0x0f,opcode,(0x45 if d>=-128 else 0x85)|((reg&7)<<3)]))
        self.m.raw(struct.pack('<b',d) if d>=-128 else s32(d))
        if self.m.spill_ops is not None:
            from machine_spills import fp_memory
            fp_memory(self.m,start,prefix,opcode,reg,slot)
    def fload(self,slot,reg):self.fmem('f2',0x10,reg,slot)
    def fsave(self,slot,reg):self.fmem('f2',0x11,reg,slot)
    def fconstant(self,bits):
        if bits not in self.fp_constants:self.fp_constants[bits]='k:'+str(len(self.fp_constants))
        return self.fp_constants[bits]
    def frip(self,prefix,opcode,reg,bits):
        start=self.m.pos()
        pre=bytes.fromhex(prefix) if prefix else b''
        rex=bytes([0x44]) if reg>=8 else b''
        self.m.rel((pre+rex+bytes([0x0f,opcode,0x05|((reg&7)<<3)])).hex(),self.fconstant(bits))
        if self.m.spill_ops is not None:
            from machine_spills import record,sse_roles
            record(self.m,start,*sse_roles(prefix,opcode,reg),kind='sse_rip',prefix=prefix,opcode=opcode,reg=reg,
                   literal=int.from_bytes(bits,'little') if prefix=='f2' and opcode==0x10 and len(bits)==8 else -1)
    def fimm(self,v,reg):
        if self.opt=='3' and struct.pack('<d',v)==p64(0):
            self.sse('66',0x57,reg,reg);self.hit('zero_register_loads');return
        self.frip('f2',0x10,reg,struct.pack('<d',v))
    def fbits(self,reg,gpr=0):
        start=self.m.pos()
        self.m.code('66');self.rex(reg,gpr,True)
        self.m.raw(bytes([0x0f,0x7e,0xc0|((reg&7)<<3)|(gpr&7)]))
        if self.m.spill_ops is not None:
            from machine_spills import record
            record(self.m,start,use=1<<reg,kind='fbits',reg=reg,gdst=gpr,gdefs=1<<gpr)
    def gtofp(self,gpr,reg):
        start=self.m.pos()
        self.m.code('66');self.rex(reg,gpr,True)
        self.m.raw(bytes([0x0f,0x6e,0xc0|((reg&7)<<3)|(gpr&7)]))
        if self.m.spill_ops is not None:
            from machine_spills import record
            record(self.m,start,defs=(1<<reg)|(1<<(reg+16)),kind='gtofp',reg=reg,gsrc=gpr)
    def gmem(self,reg,slot,store=False):
        self.reg_frame(reg,slot,store)
    def gload(self,slot,reg):
        if slot in self.registers:self.move_reg(self.registers[slot],reg)
        elif slot in self.fp_regs:self.fbits(self.fp_regs[slot],reg)
        else:self.gmem(reg,self.slots[slot])
    def gsave(self,slot,reg):
        if slot in self.registers:self.move_reg(reg,self.registers[slot])
        elif slot in self.fp_regs:self.gtofp(reg,self.fp_regs[slot])
        else:self.gmem(reg,self.slots[slot],True)
    def load_slot(self,slot,reg=0):self.gload(slot,reg)
    def save_slot(self,slot):self.gsave(slot,0)
    def fget(self,slot,reg):
        if slot in self.fp_regs:self.fmove(self.fp_regs[slot],reg)
        elif slot in self.registers:self.gtofp(self.registers[slot],reg)
        else:self.fload(self.slots[slot],reg)
    def fput(self,slot,reg):
        if slot in self.fp_regs:self.fmove(reg,self.fp_regs[slot])
        elif slot in self.registers:self.fbits(reg,self.registers[slot])
        else:self.fsave(self.slots[slot],reg)
    def enter(self,slots,hot=(),constants=(),fhot=(),extra_fp=0,preserve_high=None):
        self.fp_scratch=FP_ARG_REGS-extra_fp
        pool=[*range(FP_ARG_REGS,16),*range(FP_ARG_REGS-1,self.fp_scratch-1,-1)]
        self.fp_regs={slot:reg for slot,reg in zip(fhot,pool)}
        super().enter([x for x in slots if x not in self.fp_regs],hot,constants)
        own_high=tuple(reg for reg in self.fp_regs.values() if reg>=FP_ARG_REGS)
        if preserve_high is None:save_high=own_high
        else:
            save_high=preserve_high
            self.hit('private_fp_ancestor_preservations_added',len(set(save_high)-set(own_high)))
        self.fp_saved=[(reg,self.allocate()) for reg in save_high]
        for r,k in self.fp_saved:self.fsave(k,r)
        self.hit('floating_register_slots',len(self.fp_regs))
        if extra_fp:self.hit('borrowed_volatile_float_slots',extra_fp)
    def runtime_invoke(self,name):
        # These pure memory operations do not call libc on the success path.
        if name in (1,2,3,7,8,10,16,17):
            if self.opt=='3' and self.inline_buffers:
                from runtime_x64 import Runtime
                Runtime(self).inline_access(name)
                self.hit('inlined_checked_buffer_accesses')
            else:super().runtime_invoke(name)
            return
        victims=list(self.fp_regs.values());k=self.allocate(len(victims))
        for i,r in enumerate(victims):self.fsave(k+i,r)
        super().runtime_invoke(name)
        for i,r in enumerate(victims):self.fload(k+i,r)
        self.free(len(victims))
    def extern(self,name,dll=None):
        # Runtime calls use the OS ABI, not Niral's private preservation
        # convention. SysV may clobber all XMMs; Windows may clobber 0..5.
        victims=[r for r in self.fp_regs.values() if not self.win or r<6]
        k=self.allocate(len(victims))
        for i,r in enumerate(victims):self.fsave(k+i,r)
        super().extern(name,dll)
        for i,r in enumerate(victims):self.fload(k+i,r)
        self.free(len(victims))
        self.hit('external_float_preservations',len(victims))
    def leave(self):
        for r,k in self.fp_saved:self.fload(k,r)
        super().leave()
    def leaf(self,x,reg=0):
        # Legacy callers (e.g. packed SIMD recurrence) still request raw bits.
        if x.typ=='d' and x.op=='float':
            self.m.imm(struct.unpack('<Q',struct.pack('<d',x.a[0]))[0],reg)
            return True
        return super().leaf(x,reg)
    def fsafe(self,x):
        # Only pure SSE trees may keep other volatile registers live.
        return x.op in ('float','var','induction_lut') or x.op in (*FLOAT_OP,'neg','sqrt') and all(self.fsafe(c) for c in x.a)
    def ftable(self, opcode, dst, x, prefix):
        # Ordinarily these registers are free scratch. Checked cursor/record
        # fast paths may instead keep buffer addresses in R10/R11 across
        # scalar statements. Preserve borrowed registers in those regions;
        # no calls, traps, branches or RSP-relative slots are used here.
        idx=x.a[0].a[0];reg=self.registers.get(idx)
        dedicated=getattr(self,'_proved_span',None) or getattr(self,'_indexed_records',None)
        if dedicated:
            self.hit('protected_induction_table_sites')
            self.m.code('41 53')  # push r11
            if reg is None:self.m.code('41 52')  # push r10
        if reg is None:
            self.hit('frame_induction_table_indexes')
            reg=10;self.gload(idx,reg)
        self.m.rel('4c 8d 1d',self.fconstant(x.a[1]))  # lea r11,[rip+table]
        if prefix:self.m.code(prefix)
        self.m.raw(bytes([0x41|(4 if dst>=8 else 0)|(2 if reg>=8 else 0),
                          0x0f,opcode,0x04|((dst&7)<<3),0xc3|((reg&7)<<3)]))
        if dedicated:
            if self.registers.get(idx) is None:self.m.code('41 5a')  # pop r10
            self.m.code('41 5b')  # pop r11; flags from a comparison remain live
    def fop_leaf(self,opcode,dst,r,prefix='f2'):
        if r.op=='induction_lut':self.ftable(opcode,dst,r,prefix);return True
        if r.op=='float':
            self.frip(prefix,opcode,dst,struct.pack('<d',r.a[0]));return True
        if r.op=='var':
            slot=r.a[0]
            if slot in self.fp_regs:self.sse(prefix,opcode,dst,self.fp_regs[slot]);return True
            if slot not in self.registers:self.fmem(prefix,opcode,dst,self.slots[slot]);return True
        return False
    def emit_literal_inline_pair(self, left, right, dst, opcode, prefix, reserved):
        # A literal has no effects, does not read a local, cannot trap, and is
        # exactly reproducible from its bits. Delay *loading* it across a
        # value-binding block; never swap the operands of the floating op.
        # No numeric reassociation or change to the order of actual arguments.
        if (not self.schedule_float_inlines or self.opt != '3'
                or self.target != 'linux-x64' or self.freestanding or reserved
                or left.op != 'float' or right.op != 'inline'):
            return False
        stmts = right.a[0].a[0]
        if (not stmts or stmts[-1].op != 'return'
                or stmts[-1].a[0].typ != 'd'
                or any(st.op not in ('decl', 'set') for st in stmts[:-1])):
            return False
        # Do not rewrite an early return or another path through this block.
        # Nested inlines in expressions keep their own return continuations.
        # All allocated local FP registers are >= FP_ARG_REGS; rhs is always
        # volatile, so it cannot overwrite a local needed by a binding.
        rhs = 1 if dst == 0 else 0
        self.statements(stmts[:-1])
        self.fexpr(stmts[-1].a[0], rhs)
        self.fimm(left.a[0], dst)
        self.sse(prefix, opcode, dst, rhs)
        self.hit('scheduled_literal_inline_pairs')
        return True

    def farith(self,l,r,dst,opcode,prefix='f2',reserved=()):
        if self.emit_literal_inline_pair(l,r,dst,opcode,prefix,reserved):return
        self.fexpr(l,dst,reserved)
        if self.fop_leaf(opcode,dst,r,prefix):return
        available=[k for k in range(self.fp_scratch) if k!=dst and k not in reserved]
        if available and self.fsafe(r):
            tmp=available[0]
            self.fexpr(r,tmp,(*reserved,dst))
            self.sse(prefix,opcode,dst,tmp)
            return
        # Calls/casts may clobber every volatile XMM register.
        # Save only the left operand, use memory RHS to preserve evaluation order.
        k=self.allocate(2);self.fsave(k,dst)
        self.fexpr(r,dst,reserved)
        self.fsave(k+1,dst);self.fload(k,dst)
        self.fmem(prefix,opcode,dst,k+1);self.free(2)
        self.hit('floating_spills')
    def inline_clamp(self,x):
        # Match strict ordered float bounds with literal returns. MINSD/MAXSD
        # select their second operand on unordered/equal, preserving NaN and
        # signed zero exactly like the original strict conditions.
        stmts=x.a[0].a[0];i=0
        while i<len(stmts) and stmts[i].op in ('decl','set'):i+=1
        tail=stmts[i:]
        if len(tail) not in (2,3) or tail[-1].op!='return':return False
        v=tail[-1].a[0]
        if v.op!='var' or v.typ!='d':return False
        bounds=[]
        for st in tail[:-1]:
            if st.op!='if':return False
            cond,yes,no=st.a
            if cond.op not in ('<','>') or no.a[0] or len(yes.a[0])!=1:return False
            l,r=cond.a
            if l.op!='var' or l.a!=v.a or r.op!='float':return False
            ret=yes.a[0][0]
            if ret.op!='return' or ret.a[0].op!='float' or struct.pack('<d',ret.a[0].a[0])!=struct.pack('<d',r.a[0]):return False
            bounds.append((cond.op,r.a[0]))
        if len(bounds)==2:
            d=dict(bounds)
            if len(d)!=2 or d['<']>d['>']:return False
        self.statements(stmts[:i]);self.fget(v.a[0],0)
        src=0
        for op,value in bounds:
            dst=1-src
            self.fimm(value,dst);self.sse('f2',0x5f if op=='<' else 0x5d,dst,src)
            src=dst
        self.fmove(src,0);self.hit('branchless_float_bounds',len(bounds))
        return True
    def inline_expr(self,x):
        if self.opt=='3' and x.typ=='d' and self.inline_clamp(x):return
        end=self.m.new();self.inline_returns.append(end)
        self.block(x.a[0]);self.m.code('0f 0b')
        self.inline_returns.pop();self.m.label(end)
    def fexpr(self,x,dst=0,reserved=()):
        op,a=x.op,x.a
        if op=='inline':self.inline_expr(x);self.fmove(0,dst);return
        if op=='induction_lut':self.ftable(0x10,dst,x,'f2');return
        if op=='float':self.fimm(a[0],dst);return
        if op=='var':self.fget(a[0],dst);return
        if op=='call':
            self.typed_call(a[0],a[1]);self.fmove(0,dst);return
        if op=='sys':
            if getattr(self,'_affine_stream_sites',None):
                from affine_streams import access
                if access(self,x,dst):return
            if self.direct_fp_memory:
                from direct_fp_memory import emit
                if emit(self,x,dst):return
            if getattr(self,'_fixed_buffer_region',None):
                from fixed_buffer_regions import emit_float
                if emit_float(self,x,dst):return
            self.runtime_expr(x);self.gtofp(0,dst);return
        if op=='cast':
            if a[1].typ=='d':self.fexpr(a[1],dst,reserved);return
            self.expr(a[1]);self.m.code('f2');self.rex(dst,0,True)
            self.m.raw(bytes([0x0f,0x2a,0xc0|((dst&7)<<3)]));return
        if op=='sqrt':
            self.fexpr(a[0],dst,reserved);self.sse('f2',0x51,dst,dst)
            self.hit('hardware_square_roots');return
        if op=='neg':
            self.fexpr(a[0],dst,reserved)
            self.frip('66',0x57,dst,p64(1<<63)+p64(0));return
        if op=='/' and self.opt=='3' and self.exact_fp_scales and a[1].op=='float':
            inverse=exact_scale_reciprocal_bits(a[1].a[0])
            if inverse is not None:
                # The exact product and quotient coincide before final rounding.
                # Keep the arithmetic op even for +/-1 (signalling NaNs).
                self.fexpr(a[0],dst,reserved)
                self.frip('f2',0x59,dst,p64(inverse))
                self.hit('exact_binary64_scales')
                self.hit('direct_float_operations');return
        if op in FLOAT_OP:
            self.farith(a[0],a[1],dst,int(FLOAT_OP[op],16),reserved=reserved)
            self.hit('direct_float_operations');return
        raise ValueError('unknown floating expression '+op)
    def float_compare(self,x):
        # UCOMISD flags. Reverse pure ordered comparisons to use the
        # naturally NaN-false above/above-equal predicates.
        l,r=x.a;op=x.op
        if self.opt=='3' and op in ('<','<=') and self.fsafe(l) and self.fsafe(r):
            l,r=r,l;op='>' if op=='<' else '>='
            self.hit('ordered_compare_reversals')
        if self.opt=='3' and l.op=='var' and l.a[0] in self.fp_regs:
            if self.fop_leaf(0x2e,self.fp_regs[l.a[0]],r,'66'):
                self.hit('direct_register_comparisons');return op
        self.farith(l,r,0,0x2e,'66')
        return op
    def float_bool(self,op):
        m=self.m
        m.code('0f '+format(0x90+CC_FLOAT[op],'02x')+' c0')
        if op in ('==','<','<='):m.code('0f 9b c2 20 d0')
        elif op=='!=':m.code('0f 9a c2 08 d0')
        m.code('0f b6 c0')
    def compare_branch(self,x,target,when=True):
        if x.op in CC_FLOAT and x.a[0].typ=='d':
            op=self.float_compare(x)
            # UCOMISD sets ZF/PF/CF on unordered; handle that explicitly.
            unordered_true=op=='!='
            if op in ('==','!=','<','<='):
                if when==unordered_true:
                    self.m.branch(P,target)
                    self.m.branch(CC_FLOAT[op] if when else CC_FLOAT[op]^1,target)
                else:
                    skip=self.m.new();self.m.branch(P,skip)
                    self.m.branch(CC_FLOAT[op] if when else CC_FLOAT[op]^1,target);self.m.label(skip)
            else:self.m.branch(CC_FLOAT[op] if when else CC_FLOAT[op]^1,target)
            self.hit('fused_float_branches');return
        if self.enable_integer_scheduling() and integer_registers.emit_branch(self,x,target,when):
            return
        super().compare_branch(x,target,when)
    def abi(self,types):
        ints=[7,6,2,1,8,9];ni=nf=ns=0;out=[]
        for ty in types:
            if ty=='d' and nf<FP_ARG_REGS:out.append(('f',nf));nf+=1
            elif ty!='d' and ni<len(ints):out.append(('g',ints[ni]));ni+=1
            else:out.append(('s',ns));ns+=1
        return out,ns
    def gimm(self,value,reg):
        if reg<8:self.m.imm(value,reg)
        else:self.m.imm(value);self.move_reg(0,reg)
    def arg_leaf(self,x,reg):
        if x.op=='var':self.gload(x.a[0],reg)
        else:self.gimm(int(x.a[0]),reg)
    def typed_call(self,fid,args):
        f=self.fnmap[fid];plan,nstack=self.abi(f.args)
        base=self.allocate(nstack);staged={}
        # Evaluate nontrivial operands left-to-right. Leaves are side-effect
        # free and immutable across calls (Niral has no global mutable state).
        for i,(a,(kind,idx)) in enumerate(zip(args,plan)):
            simple=a.op in ('var','int','bool','float')
            if simple and kind!='s':continue
            slot=base+idx if kind=='s' else self.allocate()
            if kind!='s':staged[i]=slot
            if a.typ=='d':self.fexpr(a);self.fsave(slot,0)
            else:self.expr(a);self.m.save(slot)
        for i,(a,(kind,reg)) in enumerate(zip(args,plan)):
            if kind=='s':continue
            if i in staged:
                if kind=='f':self.fload(staged[i],reg)
                else:self.gmem(reg,staged[i])
            elif kind=='f':self.fexpr(a,reg)
            else:self.arg_leaf(a,reg)
        if nstack:self.m.lea_slot(base)
        self.m.call('fn:'+str(fid))
        self.free(nstack+len(staged))
        self.hit('register_abi_calls')
    def expr(self,x):
        op,a=x.op,x.a
        if x.typ=='d':self.fexpr(x);self.fbits(0);return
        if op=='inline':self.inline_expr(x);return
        if op=='call':self.typed_call(a[0],a[1]);return
        if op in CC_FLOAT and a[0].typ=='d':
            self.float_bool(self.float_compare(x));return
        if op=='cast' and a[1].typ=='d':
            self.fexpr(a[1])
            if x.typ=='b':
                self.frip('66',0x2e,0,p64(0));self.float_bool('!=');return
            self.m.code('f2 48 0f 2c c0')
            self.m.imm(1<<63,1);self.m.code('48 39 c8')
            done=self.m.new();self.m.branch(NE,done)
            self.fbits(0,2);self.m.imm(0xc3e0000000000000,1);self.m.code('48 39 ca')
            self.m.branch(NE,self.trap('float to integer out of range'));self.m.label(done);return
        if self.enable_integer_scheduling() and integer_registers.emit_expr(self,x):return
        super().expr(x)
    def can_write_float(self,x,slot):
        # In-place evaluation is allowed only while the old target value
        # cannot be needed by a later subtree. A leftmost variable already
        # in the destination register is a no-op move.
        # A proved stream load has only a cursor plus displacement. Its
        # arguments no longer use the old value of the FP destination.
        if x.op=='sys' and x.a[0]==16 and id(x) in (getattr(self,'_affine_stream_sites',None) or {}):return True
        if not self.fsafe(x):return False
        if slot not in reads(x):return True
        if x.op=='var':return True
        if x.op in ('neg','sqrt'):return self.can_write_float(x.a[0],slot)
        if x.op in FLOAT_OP:
            l,r=x.a
            return self.can_write_float(l,slot) and (slot not in reads(r) or l.op=='var' and l.a[0]==slot)
        return False
    def statements(self,stmts):
        from buffer_reads import emit_read_group
        from cached_field_spans import emit as emit_cached_fields
        from fresh_buffer_stores import emit as emit_fresh_stores
        from fixed_buffer_regions import emit as emit_fixed_region
        i=0
        while i<len(stmts):
            chain=self._chain_work.get(id(stmts[i])) if self._chain_work else None
            if chain and not getattr(self,'_chain_slow',False) and len(stmts)-i>=len(chain.source) and all(a is b for a,b in zip(chain.source,stmts[i:i+len(chain.source)])):
                from vector_chains import emit
                emit(self,chain);i+=len(chain.source);continue
            grouped=not getattr(self,'_affine_stream_sites',None) and (emit_fresh_stores(self,stmts,i) or emit_cached_fields(self,stmts,i) or emit_read_group(self,stmts,i) or emit_fixed_region(self,stmts,i))
            if grouped:
                i+=grouped
                continue
            s=stmts[i];i+=1
            op,a=s.op,s.a
            if op=='return' and self.inline_returns:
                if a[0].typ=='d':self.fexpr(a[0])
                else:self.expr(a[0])
                self.m.jump(self.inline_returns[-1])
            elif self.enable_integer_scheduling() and (integer_registers.emit_conditional_delta(self,stmts,i-1) or integer_registers.emit_conditional_select(self,s)):
                pass
            elif (op in ('decl','set') and self.enable_integer_scheduling()
                  and integer_registers.emit_assignment(self,a[0],a[-1])):
                pass
            elif op in ('decl','set') and a[-1].typ=='d':
                if self.opt=='3' and a[0] in self.fp_regs and self.can_write_float(a[-1],a[0]):
                    self.fexpr(a[-1],self.fp_regs[a[0]])
                    self.hit('direct_float_assignments')
                else:self.fexpr(a[-1]);self.fput(a[0],0)
            elif op=='return' and a[0].typ=='d':
                self.fexpr(a[0]);self.leave()
            elif op=='print' and a[0].typ=='d':
                self.fexpr(a[0])
                if self.win:
                    self.fmove(0,1);self.fbits(0,2);self.m.lea_string('%.17g\n',1)
                else:self.m.lea_string('%.17g\n',7);self.m.code('b0 01')
                self.extern('printf')
            else:super().statements((s,))
    def extra_float_slots(self,f,fhot,counts):
        """Borrow unused volatile XMMs only for hot, call-free scalar IR.

        The existing scalar emitter is exact; no arithmetic is reordered.
        Keep old dedicated SSE loop emitters on their full scratch pool, and
        account for volatile saves at runtime/libc calls.
        """
        if (not self.extra_fp_registers or self.opt!='3' or self.target!='linux-x64'
                or self.freestanding or self.batch_workers>1 or self.runtime_ops&{21,22,23}
                or len(fhot)<=8):return 0
        nodes=list(walk(f.body))
        if len(nodes)>20000:return 0
        if any(x.op in ('call','foreign','bytes') for x in nodes):return 0
        loops=[x for x in nodes if x.op=='while']
        if not loops:return 0
        from ordered_dots import plan as dot_plan
        from row_tiles import shape as row_shape
        from buffer_ranges import plan as span_plan
        from indexed_records import plan as index_plan
        for loop in loops:
            cond,body=loop.a
            if self.local_lane_simd:
                from local_lane_simd import plan as lane_plan
                if lane_plan(cond,body,exact_scales=self.exact_fp_scales):return 0
            if (getattr(cond,'_packed_reduction_trip',None) or dot_plan(cond,body) or row_shape(cond,body)
                    or span_plan(cond,body) or index_plan(cond,body)):
                return 0
            # Array stream emitter starts with an explicit double store.
            st=body.a[0]
            if st and st[0].op=='callstmt' and st[0].a[0].op=='sys' and st[0].a[0].a[0]==17:return 0
        # Bound the original left-to-right expression scratch demand; leaves
        # can be used directly as arithmetic memory/register operands.
        demands={}
        def demand(x):
            if id(x) not in demands:demands[id(x)]=calculate_demand(x)
            return demands[id(x)]
        def calculate_demand(x):
            if x.op in ('neg','sqrt'):return demand(x.a[0])
            if x.op in (*FLOAT_OP,*CC_FLOAT) and x.a[0].typ=='d':
                l,r=x.a
                return max(demand(l),demand(r)+(r.op not in ('float','var','induction_lut') and self.fsafe(r)))
            return 1
        need=max(4,max((demand(x) for x in nodes if x.typ=='d' or x.op in CC_FLOAT),default=1))
        if need>=8:return 0
        def call_cost(x,w=1):
            cost=w if x.op=='print' or x.op=='sys' and x.a[0] not in (1,2,3,7,8,10,16,17) else 0
            if x.op=='while':w=min(4096,w*16)
            from optimizer import children
            return cost+sum(call_cost(z,w) for z in children(x))
        threshold=max(64,16+2*call_cost(f.body))
        return min(8-need,sum(counts.get(s,0)>=threshold for s in fhot[8:]))
    def prepare_function(self,f):
        # Compute the exact same compacted IR and allocation as function()
        # did previously. Cached only for the closed-world ABI proof.
        if self.prove_division_ranges:
            if self.opt == '3':
                from integer_cse import reuse_integer_quotients
                f = reuse_integer_quotients(f, self.report)
            from division_ranges import prove_divisions
            prove_divisions(f)
        if self.bounded_reciprocals:
            from bounded_reciprocals import annotate
            f=annotate(f,self.report)
        if self.opt=='3':f=compact(f,self.report,split_slots=self.split_slots,vector_live=self.vector_chains)
        allslots=set(range(len(f.args)));self.collect(f.body,allslots)
        tys={i:{t} for i,t in enumerate(f.args)}
        for x in walk(f.body):
            if x.op=='var':tys.setdefault(x.a[0],set()).add(x.typ)
            elif x.op in ('decl','set'):tys.setdefault(x.a[0],set()).add(x.a[-1].typ)
        counts={};constants={};self.frequency(f.body,counts,constants)
        ranked=sorted(counts,key=lambda v:(-counts[v],v))
        hot=[v for v in ranked if tys.get(v,set()) in ({'i'},{'b'})][:5]
        candidates=[v for v in ranked if tys.get(v,set())=={'d'}]
        extra=self.extra_float_slots(f,candidates,counts)
        fhot=candidates[:16-FP_ARG_REGS+extra]
        cached=sorted(constants,key=lambda v:-constants[v])
        return f,sorted(allslots),hot,cached,fhot,extra
    def prepare_private_fp(self):
        # All high-register use is in this private, closed, direct-call ABI.
        # Foreign adapters and threaded callbacks retain the old convention.
        if (self.opt not in ('2','3') or self.target!='linux-x64'
                or self.freestanding
                or self.runtime_ops&{21,22,23} or len(self.fs)>4096
                or any(f.body.op=='foreign' for f in self.fs)):
            return
        # A parallel worker request alone does not introduce a callback.
        # When every function fails the actual dispatch proof, retain the
        # same closed direct-call ABI and executable as the serial build.
        if self.batch_workers>1:
            from parallel_records import eligible,analyze as parallel_plan
            if eligible(self) and any(parallel_plan(f) is not None for f in self.fs):return
        count=0
        for f in self.fs:
            for _ in walk(f.body):
                count+=1
                if count>250000:return
        prepared={f.id:self.prepare_function(f) for f in self.fs}
        from private_fp_preservation import analyze
        self.private_fp_prepared=prepared
        self.private_fp_plan=analyze({fid:(p[0],min(8,len(p[4]))) for fid,p in prepared.items()})
        if self.private_fp_plan is None:self.hit('private_fp_proof_fallbacks')
    def function(self,f):
        if self.batch_workers>1:
            from parallel_records import eligible,analyze,emit_function
            if eligible(self) and (p:=analyze(f)) is not None:
                emit_function(self,f,p);return
        prepared=self.prepare_function(f) if self.private_fp_prepared is None else self.private_fp_prepared[f.id]
        f,allslots,hot,cached,fhot,extra=prepared
        self.m.label('fn:'+str(f.id))
        save_high=None if self.private_fp_plan is None else self.private_fp_plan[f.id]
        if self.private_fp_plan is None and self.target=='linux-x64' and not self.freestanding:
            from private_fp_preservation import direct_external
            # Closed-world proof unavailable: retain old owned high saves
            # and protect every possible unallocated incoming high register
            # if the function can make a normal caller-clobbering OS call.
            if direct_external(f):save_high=tuple(range(FP_ARG_REGS,16))
        if save_high is not None:self.enter(allslots,hot,cached,fhot,extra_fp=extra,preserve_high=save_high)
        elif extra:self.enter(allslots,hot,cached,fhot,extra_fp=extra)
        else:self.enter(allslots,hot,cached,fhot)
        plan,_=self.abi(f.args)
        # A borrowed XMM may initially contain a later incoming argument.
        # Snapshot only overlapping incoming lanes before any parameter copy.
        incoming={}
        if extra:
            for kind,reg in plan:
                if kind=='f' and self.fp_scratch<=reg<FP_ARG_REGS:
                    incoming[reg]=self.allocate();self.fsave(incoming[reg],reg)
        for i,(ty,(kind,reg)) in enumerate(zip(f.args,plan)):
            if kind=='f':
                if reg in incoming:self.fload(incoming[reg],0);self.fput(i,0)
                else:self.fput(i,reg)
            elif kind=='g':self.gsave(i,reg)
            else:
                d=-8*reg
                if ty=='d':
                    self.m.code('f2 41 0f 10 '+('42' if d>=-128 else '82'))
                    self.m.raw(struct.pack('<b',d) if d>=-128 else s32(d));self.fput(i,0)
                else:
                    self.m.code('49 8b '+('42' if d>=-128 else '82'))
                    self.m.raw(struct.pack('<b',d) if d>=-128 else s32(d));self.gsave(i,0)
        if incoming:self.free(len(incoming))
        if self.vector_chains:
            from vector_chains import prepare,guard
            self._chain_work=prepare(f,self.fp_scratch,self.exact_fp_scales)
            if self._chain_work:guard(self)
        # Only ordinary scalar Linux functions; foreign adapters, GPU host
        # programs and parallel callbacks have deliberately unchanged ABI.
        if ((self.machine_spill_allocation or self.machine_value_dce) and self.opt=='3' and not self.win
                and not self.freestanding and not self.runtime_ops&{21,22,23}
                and not any(z.body.op=='foreign' for z in self.fs)):
            self.m.spill_ops=[];spill_start=self.m.pos()
        if f.body.op=='block':
            self.block(f.body);self.m.code('0f 0b')
        else:
            if f.ret=='d':self.fexpr(f.body)
            else:self.expr(f.body)
            self.leave()
        self.finish_frame()
        if self.m.spill_ops is not None:
            from machine_spills import allocate
            allocate(self.m,spill_start,self.m.pos(),self.maximum,self.report,self.traps.values(),spill=self.machine_spill_allocation,values=self.machine_value_dce)
            self.m.spill_ops=None
    def generate(self):
        self.prepare_private_fp()
        # The base image writer calls append_strings before resolving relocations.
        orig=self.m.append_strings
        def append():
            orig()
            for bits,label in self.fp_constants.items():
                self.m.raw(b'\0'*((-self.m.pos())%16))
                self.m.label(label);self.m.raw(bits)
        self.m.append_strings=append
        return super().generate()
