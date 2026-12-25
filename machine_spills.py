"""Bounded machine-code spill interval allocation for Linux scalar x64.

The typed emitter records complete instructions with exact XMM/frame roles.
Other byte spans are interpreted only by a conservative GPR instruction
allowlist; unrecognized spans are opaque, never rewritten. Control-flow
liveness is calculated over actual emitted branches/labels, not source names.
At joins all reaching definitions must use the same physical register;
otherwise keep the stack. Escaping webs retain original write-through stores. No floating arithmetic is re-evaluated or reordered.
"""
from dataclasses import dataclass
from collections import defaultdict
from bisect import bisect_right
import struct

LOW_XMM = (1 << 16) - 1
ALL_XMM = (1 << 32) - 1
ALL_GPR = (1 << 16) - 1
MAX_EVENTS = 40000
MAX_FRAME = 512
MAX_SLOT_WORK = 2_000_000

@dataclass(frozen=True)
class Op:
    lo: int
    hi: int
    use: int = 0
    defs: int = 0
    read: int = 0
    write: int = 0
    kind: str = ''
    prefix: str = ''
    opcode: int = 0
    reg: int = 0
    slot: int = -1
    target: int = -1
    src: int = -1
    literal: int = -1
    gdefs: int = 0
    gdst: int = -1
    gsrc: int = -1
    gp_raw: bytes = b''
    gp_modrm: int = -1
    gp_disp: int = 0

def bit(n): return 1 << n
def record(m, start, use=0, defs=0, read=0, write=0, **kw):
    if m.spill_ops is not None:
        m.spill_ops.append(Op(start, m.pos(), use, defs, read, write, **kw))

def sse_roles(prefix, opcode, dst, src=None):
    # Track low and upper lane liveness separately. Scalar instructions do
    # not read the preserved upper lane; a spill promotion writes only low
    # with MOVSD and so may coexist with an unrelated live upper lane.
    def full(r):return 0 if r is None else bit(r)|bit(r+16)
    use=0 if src is None else bit(src)
    if prefix=='f2':
        if opcode==0x10:return use,full(dst) if src is None else bit(dst)
        if opcode==0x51:return use,bit(dst)
        return use|bit(dst),bit(dst)
    if (prefix,opcode)==('66',0x2e):return use|bit(dst),0
    if (prefix,opcode)==('66',0x28):return full(src),full(dst)
    if (prefix,opcode)==('66',0x57) and src==dst:return 0,full(dst)
    return full(src)|full(dst),full(dst)

def xmm_before(x,out):
    """Backward physical lane transfer. A pure copy has no observable
    evaluation when its destination lane is dead. Transfer only the demanded
    lanes instead of artificially making an entire chain of upper lanes live.
    Arithmetic/comparisons still read operands even when their result is dead
    (they may raise an FP exception or update the MXCSR status flags)."""
    if x.kind=='sse_reg' and (x.prefix,x.opcode) in (('66',0x28),('f2',0x10)):
        need=out&~x.defs
        if out&bit(x.reg):need|=bit(x.src)
        if x.prefix=='66' and out&bit(x.reg+16):need|=bit(x.src+16)
        return need
    return x.use|out&~x.defs

def fp_memory(m,start,prefix,opcode,reg,slot):
    if (prefix,opcode) not in {('f2',0x10),('f2',0x11),('f2',0x58),('f2',0x5c),
                               ('f2',0x59),('f2',0x5e),('66',0x2e)}:
        return
    if prefix=='f2' and opcode==0x11:
        record(m,start,use=bit(reg),write=bit(slot),kind='fp_store',
               prefix=prefix,opcode=opcode,reg=reg,slot=slot)
    else:
        use,defs=sse_roles(prefix,opcode,reg)
        record(m,start,use,defs,read=bit(slot),kind='fp_read',
               prefix=prefix,opcode=opcode,reg=reg,slot=slot)

def gpr_frame(m,start,slot,store,reg=0):
    record(m,start,read=0 if store else bit(slot),write=bit(slot) if store else 0,
           kind='gp_store' if store else 'gp_load',slot=slot,
           gsrc=reg if store else -1,gdst=-1 if store else reg,gdefs=0 if store else bit(reg))

# Explicitly recognize normal register-only GP instructions and direct frame
# accesses. No external disassembler, assembler, or dependency. An unsupported
# opcode/prefix/address is a barrier for the remaining span; never resynchronize
# at a guessed instruction boundary.
REG_RM = {0x01,0x03,0x08,0x09,0x0b,0x20,0x21,0x23,0x29,0x2b,0x31,0x33,0x39,0x3b,
          0x84,0x85,0x87,0x88,0x89,0x8a,0x8b,0x8d}
RM_IMM = {0x80:1,0x81:4,0x83:1,0xc0:1,0xc1:1,0xc6:1,0xc7:4,0x69:4,0x6b:1}
RM_OTHER = {0xd0,0xd1,0xd2,0xd3,0xf6,0xf7,0xfe,0xff}
ACC_IMM = {0x04:1,0x05:4,0x0c:1,0x0d:4,0x24:1,0x25:4,0x2c:1,0x2d:4,
           0x34:1,0x35:4,0x3c:1,0x3d:4,0xa8:1,0xa9:4}

def gp_defs(op,ext,group,reg,rm,mod):
    # Raw GPR bit identity is killed by every possible partial or full
    # write. Unknown byte-register encodings are not guessed (AH vs SPL).
    memory=mod!=3
    if ext is not None:
        if ext in (0xaf,0xb6,0xb7,0xbe,0xbf) or 0x40<=ext<=0x4f:return bit(reg)
        if 0x90<=ext<=0x9f:return 0 if memory else ALL_GPR
        return ALL_GPR
    if op in (0x39,0x3b,0x84,0x85):return 0
    if op in (0x03,0x0b,0x23,0x2b,0x33,0x8b,0x8d,0x69,0x6b):return bit(reg)
    if op in (0x01,0x09,0x21,0x29,0x31,0x89,0xc7,0xc1,0xd1,0xd3,0xff):
        return 0 if memory else bit(rm)
    if op==0x87:return bit(reg)|(0 if memory else bit(rm))
    if op in (0x80,0x81,0x83):
        return 0 if memory or group==7 else ALL_GPR if op==0x80 else bit(rm)
    if op in (0xf6,0xf7):
        if group==0:return 0
        if group in (2,3):return 0 if memory else ALL_GPR if op==0xf6 else bit(rm)
        return bit(0)|bit(2)
    if op in (0x08,0x20,0x88,0xc6,0xc0,0xd0,0xd2,0xfe):return 0 if memory else ALL_GPR
    return ALL_GPR

def gp_instruction(code,lo,hi,all_slots):
    i=lo
    rex=0;word=False;scalar=False
    if i<hi and code[i]==0x66:word=True;i+=1
    elif i<hi and code[i]==0xf2:scalar=True;i+=1
    if i<hi and 0x40<=code[i]<=0x4f:rex=code[i];i+=1
    if i>=hi or word and rex&8:return None
    opcode=code[i];i+=1
    ext=None;imm=0
    if opcode==0x0f:
        if i>=hi:return None
        ext=code[i];i+=1
        if ext==0x0b and not (scalar or word or rex):return Op(lo,i,kind='terminate')
        if scalar:
            if ext not in (0x10,0x11,0x2a,0x2c):return None
        elif not (ext in (0xaf,0xb6,0xb7,0xbe,0xbf) or 0x40<=ext<=0x4f or 0x90<=ext<=0x9f):
            return None
    elif scalar:return None
    elif opcode in ACC_IMM:
        imm=ACC_IMM[opcode]
        if word and imm==4:imm=2
        return Op(lo,i+imm,gdefs=0 if opcode in (0x3c,0x3d,0xa8,0xa9) else bit(0)) if i+imm<=hi else None
    elif 0xb0<=opcode<=0xbf:
        imm=1 if opcode<0xb8 else 8 if rex&8 else 2 if word else 4
        if i+imm>hi:return None
        d=(opcode&7)+(8 if rex&1 else 0)
        if opcode>=0xb8 and imm in (4,8):
            return Op(lo,i+imm,kind='gp_literal',literal=int.from_bytes(code[i:i+imm],'little'),gdefs=bit(d),gdst=d)
        return Op(lo,i+imm,gdefs=ALL_GPR if opcode<0xb8 else bit(d))
    elif opcode in (0x90,0x98,0x99):
        return Op(lo,i,gdefs=(bit(0)|bit(8)) if opcode==0x90 and rex&1 else 0 if opcode==0x90 else bit(0) if opcode==0x98 else bit(2))
    elif opcode==0xc9 and i<hi and code[i]==0xc3:
        return Op(lo,i+1,use=0xff01,kind='ret')
    elif opcode in REG_RM or opcode in RM_OTHER or opcode in RM_IMM:
        imm=RM_IMM.get(opcode,0)
        if word and imm==4:imm=2
    else:return None
    if i>=hi:return None
    modrm_at=i;modrm=code[i];i+=1
    mod=modrm>>6;rm=modrm&7;group=(modrm>>3)&7
    if opcode==0xff and group not in (0,1):return None
    if opcode==0xfe and group not in (0,1):return None
    if opcode in (0xf6,0xf7) and group in (0,1):
        if group==1:return None
        imm=1 if opcode==0xf6 else 2 if word else 4
    if opcode in (0xc6,0xc7) and group!=0:return None
    gr=group+(8 if rex&4 else 0);gm=rm+(8 if rex&1 else 0)
    if mod==3:
        if i+imm>hi:return None
        if scalar:
            reg=group+(8 if rex&4 else 0);src=rm+(8 if rex&1 else 0)
            if ext==0x2a:return Op(lo,i,defs=bit(reg))
            if ext==0x2c:return Op(lo,i,use=bit(src),gdefs=bit(reg))
            # Register MOVSD preserves the destination's upper lane.
            if ext==0x10:return Op(lo,i,use=bit(src),defs=bit(reg),kind='raw_sse_copy',prefix='f2',opcode=0x10,reg=reg,src=src)
            if ext==0x11:return Op(lo,i,use=bit(reg),defs=bit(src),kind='raw_sse_copy',prefix='f2',opcode=0x10,reg=src,src=reg)
            return None
        g=gp_defs(opcode,ext,group,gr,gm,mod)
        if rex&8 and opcode in (0x89,0x8b):
            d,r=(gm,gr) if opcode==0x89 else (gr,gm)
            return Op(lo,i,kind='gp_copy',gdefs=bit(d),gdst=d,gsrc=r)
        if opcode in (0x31,0x33) and not word and gr==gm:
            # XOR r,r defines a full zero (including a 32-bit zero
            # extension), but its flags still matter; never delete it.
            return Op(lo,i,kind='gp_zero',literal=0,gdefs=bit(gr),gdst=gr)
        if opcode==0xc7 and imm==4:
            v=int.from_bytes(code[i:i+imm],'little',signed=bool(rex&8))&((1<<64)-1)
            return Op(lo,i+imm,kind='gp_literal',literal=v,gdefs=bit(gm),gdst=gm)
        return Op(lo,i+imm,gdefs=g)
    # Read through an arbitrary pointer is an alias barrier for stack data.
    # RBP simple direct accesses can instead name a canonical word.
    direct=rm==5 and mod!=0 and not (rex&1)
    sib=None
    if rm==4:
        if i>=hi:return None
        sib=code[i];i+=1
    disp=1 if mod==1 else 4 if mod==2 or mod==0 and (rm==5 or sib is not None and sib&7==5) else 0
    if i+disp+imm>hi:return None
    d=int.from_bytes(code[i:i+disp],'little',signed=True) if disp else 0
    end=i+disp+imm
    if scalar:
        reg=group+(8 if rex&4 else 0)
        # Arbitrary pointer access is a frame alias barrier; define exact XMM
        # effects so unrelated physical values need not be kept alive here.
        if ext==0x10:return Op(lo,end,defs=bit(reg)|bit(reg+16),read=all_slots,kind='memory_barrier')
        if ext==0x11:return Op(lo,end,use=bit(reg),read=all_slots,kind='memory_barrier')
        if ext==0x2a:return Op(lo,end,defs=bit(reg),read=all_slots,kind='memory_barrier')
        if ext==0x2c:return Op(lo,end,read=all_slots,kind='memory_barrier',gdefs=bit(reg))
        return None
    g=gp_defs(opcode,ext,group,gr,gm,mod)
    if opcode==0x8d:
        # Address creation does not touch frame data, but later dereference
        # or call is opaque/read-all and will require canonical stores.
        return Op(lo,end,gdefs=g)
    if mod==0 and rm==5:
        # RIP-relative image data (not a frame alias).
        return Op(lo,end,gdefs=g)
    if direct and d<0 and d%8==0:
        s=-d//8-1
        if bit(s)&all_slots:
            # Frame operations in the GP allowlist read at most this one word.
            # Only complete-width stores/updates kill the previous value.
            store = opcode in (0x01,0x08,0x09,0x20,0x21,0x29,0x31,0x87,0x88,0x89,
                               0xc6,0xc7,0xc0,0xc1,0xd0,0xd1,0xd2,0xd3,0xfe,0xff)
            store |= opcode in (0x80,0x81,0x83) and group!=7
            store |= opcode in (0xf6,0xf7) and group in (2,3)
            if ext is not None:store=0x90<=ext<=0x9f
            full=bool(rex&8) and opcode not in (0x08,0x20,0x88,0x80,0xc6,0xc0,0xd0,0xd2,0xfe,0xf6) and ext is None
            kill=store and full
            pure_store=kill and opcode in (0x89,0xc7)
            if full and opcode in (0x89,0x8b):
                return Op(lo,end,read=0 if store else bit(s),write=bit(s) if store else 0,
                          kind='gp_store' if store else 'gp_load',slot=s,
                          gdefs=0 if store else bit(gr),gsrc=gr if store else -1,gdst=-1 if store else gr)
            # Only exact 64-bit register/memory read forms, never an
            # RMW, partial access, address creation, or RIP relocation.
            foldable=rex&8 and not store and (opcode in (0x03,0x0b,0x23,0x2b,0x33,0x39,0x3b,0x85)
                       or opcode in (0x81,0x83) and group==7 or opcode==0xf7 and group==0
                       or ext==0xaf or ext is not None and 0x40<=ext<=0x4f)
            if foldable:
                return Op(lo,end,read=bit(s),gdefs=g,kind='gp_frame_operand',slot=s,
                          gp_raw=bytes(code[lo:end]),gp_modrm=modrm_at-lo,gp_disp=disp)
            return Op(lo,end,read=0 if pure_store else bit(s),write=bit(s) if kill else 0,gdefs=g,
                      kind='partial_frame_store' if store and not kill else 'frame_store' if pure_store else '',slot=s)
    return Op(lo,end,read=all_slots,kind='memory_barrier',gdefs=g)

def _reg(prefix,opcode,dst,src):
    p=bytes.fromhex(prefix)
    rex=0x40|(4 if dst>=8 else 0)|(1 if src>=8 else 0)
    return p+(bytes((rex,)) if rex!=0x40 else b'')+bytes((0x0f,opcode,0xc0|((dst&7)<<3)|(src&7)))


def _copy(dst,src,zero_upper=False):
    # Memory MOVSD clears the high 64-bit lane; MOVQ preserves the low bits
    # equally (including signaling NaN) and reproduces upper-lane zeroing.
    return _reg('f3',0x7e,dst,src) if zero_upper else b'' if dst==src else _reg('f2',0x10,dst,src)

def _read_as_reg(op,r,upper_live=True):
    if op.prefix=='f2' and op.opcode==0x10:
        if upper_live:return _copy(op.reg,r,True)
        return b'' if op.reg==r else _reg('66',0x28,op.reg,r)
    return _reg(op.prefix,op.opcode,op.reg,r)

def _frame_operand(prefix,opcode,reg,slot):
    d=-8*(slot+1)
    p=bytes.fromhex(prefix)+(b'\x44' if reg>=8 else b'')
    return p+bytes((0x0f,opcode,(0x45 if d>=-128 else 0x85)|((reg&7)<<3)))+struct.pack('<b' if d>=-128 else '<i',d)

def natural_weights(blocks,succ,preds):
    """Static natural-loop weights from the actual CFG (not profiled counts)."""
    n=len(blocks)
    if n>4096:return [1]*n,0
    reach=1;todo=[0];rpo=[]
    while todo:
        i=todo.pop();rpo.append(i)
        for j in succ[i][0]:
            if not reach&bit(j):reach|=bit(j);todo.append(j)
    dom=[reach if reach&bit(i) else 0 for i in range(n)];dom[0]=1
    for _ in range(64):
        changed=False
        for i in rpo[1:]:
            d=reach
            for j in preds[i]:
                if reach&bit(j):d&=dom[j]
            d|=bit(i)
            if d!=dom[i]:dom[i]=d;changed=True
        if not changed:break
    else:return [1]*n,0
    loops={}
    for i in rpo:
        for h in succ[i][0]:
            if not dom[i]&bit(h):continue
            members=loops.setdefault(h,{h})
            if i in members:continue
            members.add(i);todo=[i]
            while todo:
                for j in preds[todo.pop()]:
                    if reach&bit(j) and j not in members:
                        members.add(j);todo.append(j)
    depth=[0]*n
    for loop in loops.values():
        for i in loop:depth[i]+=1
    return [1<<min(12,3*d) for d in depth],len(loops)

def _retarget(m,op,old,reg):
    """Retarget a fully recorded, nontrapping move or unchanged SSE op.
    The operation order and mathematical operands are not changed."""
    if op.reg!=old:return None
    pair=(op.prefix,op.opcode)
    scalar=op.prefix=='f2' and op.opcode in (0x10,0x51,0x58,0x59,0x5c,0x5e,0x5d,0x5f)
    if op.kind=='sse_reg' and (scalar or pair in (('66',0x28),('66',0x57))):
        return _reg(op.prefix,op.opcode,reg,reg if op.src==old else op.src),False
    if op.kind=='fp_read' and scalar:
        return _frame_operand(op.prefix,op.opcode,reg,op.slot),False
    if op.kind=='sse_rip' and (scalar or pair==('66',0x57)):
        # Same-length ModRM register substitution leaves the existing RIP
        # displacement/fixup position intact. Never infer a relocation from
        # arbitrary bytes or change its encoded width.
        if (old>=8)!=(reg>=8):return None
        orig=bytes(m.buf[op.lo:op.hi]);p=bytes.fromhex(op.prefix)+(b'\x44' if old>=8 else b'')+bytes((0x0f,op.opcode))
        if len(orig)!=len(p)+5 or orig[:len(p)]!=p or orig[len(p)]!=5|((old&7)<<3):return None
        return p+bytes((5|((reg&7)<<3),))+orig[-4:],True
    return None

def producer_chain(m,blocks,succ,preds,end,reg,busy,after,allocated,changes,old_override=None):
    """Retarget every reaching original two-address producer.

    Walk backwards from the copy/stack-store, across machine CFG edges only
    when each predecessor has this sole normal successor. At a join all
    predecessor chains must be proven, even if they define different data.
    Cycles, live-ins, side exits, unsupported effects, and overlap with an
    existing allocation stop the attempt. No instruction is reordered.
    """
    bi,store=end;old=blocks[bi][store].reg if old_override is None else old_override
    if old==reg:return None
    om=bit(old)|bit(old+16);rm=bit(reg);rh=bit(reg+16)
    if after[bi][store]&om or allocated[bi][store]&bit(old):return None
    edits={};relocs=set();places=set();roots=set();clobber_high=False
    todo=[(bi,store)];seen=set()
    while todo:
        b,last=todo.pop()
        if b in seen or len(seen)>=32:return None
        seen.add(b);block=blocks[b];root=False
        for j in range(last-1,-1,-1):
            if len(places)>=256:return None
            places.add((b,j));x=block[j]
            if allocated[b][j]&bit(old):return None
            if not (x.use|x.defs)&om:continue
            if not x.defs&bit(old) or (x.lo,x.hi) in changes:return None
            encoded=_retarget(m,x,old,reg)
            if encoded is None:return None
            data,rip=encoded
            # A producer rooted in a copy of the intended destination can
            # consume that register's original value in place. The root
            # copy becomes an identity; subsequent original uses of the
            # destination must be absent until the endpoint.
            if (x.kind=='sse_reg' and (x.prefix,x.opcode) in (('66',0x28),('f2',0x10))
                    and x.src==reg and not x.use&bit(old)):
                data=b'';roots.add((b,j))
            else:clobber_high|=bool(x.defs&bit(old+16))
            edits[x.lo,x.hi]=data
            if rip:relocs.add((x.lo,x.hi))
            if not x.use&bit(old):
                root=True;break
        if not root:
            if b==0 or not preds[b]:return None
            for p in preds[b]:
                ss,external=succ[p]
                if external or set(ss)!={b}:return None
                todo.append((p,len(blocks[p])))
    for b,j in places:
        if allocated[b][j]&rm:return None
        if busy[b][j]&rm and not ((b,j) in roots and not after[b][j]&rm):return None
        if clobber_high and busy[b][j]&rh:return None
    if clobber_high and after[bi][store]&rh:return None
    return places,edits,relocs,len(seen)>1

def _score_web(m,blocks,succ,preds,ds,rs,escape,reg,weights,places,live_after,busy,after,allocated,changes):
    edits={};relocs=set();extra=set();saved=mem=merges=moves=retargeted=retargeted_edges=0
    for bi,j in ds:
        x=blocks[bi][j];w=weights[bi]
        chain=None if escape else producer_chain(m,blocks,succ,preds,(bi,j),reg,busy,after,allocated,changes)
        if chain is not None and (chain[0]&places or chain[0]&extra):
            # The new producer must not overwrite an older reaching value
            # of the same allocated web before its last use or another
            # extended producer. Fall back to the ordinary endpoint copy.
            chain=None
        if chain is not None:
            pp,p,r,cross=chain
            if any(k in edits for k in p):return None
            edits.update(p);relocs.update(r)
            extra.update(pp)
            retargeted+=1;retargeted_edges+=int(cross);data=b''
        elif reg==x.reg:data=b''
        elif after[bi][j]&bit(reg+16):
            data=_copy(reg,x.reg);merges+=w;moves+=w
        else:
            data=_reg('66',0x28,reg,x.reg);moves+=w
        if escape:
            if data:saved-=w
            data=bytes(m.buf[x.lo:x.hi])+data
        else:
            mem+=w
            if not data:saved+=w
        edits[x.lo,x.hi]=data
    for bi,j in rs:
        x=blocks[bi][j];w=weights[bi]
        if (x.lo,x.hi) in edits:return None
        load=x.prefix=='f2' and x.opcode==0x10
        data=_read_as_reg(x,reg,bool(after[bi][j]&bit(x.reg+16)));mem+=w
        if load:
            if data:moves+=w
            else:saved+=w
        edits[x.lo,x.hi]=data
    # This intentionally discounts memory-to-register copies: the previous
    # ray ablation showed that exchanging two stack operations for two
    # dependent copies can be worse. Reward elimination and folded memory
    # operands, penalize each introduced copy and scalar merge dependency.
    score=2*saved+mem-moves-merges
    if score<=0:return None
    return (score,saved,-moves,-merges,-sum(map(len,edits.values())),-reg),edits,relocs,extra,retargeted,mem,moves,merges,retargeted_edges

def _patch(m,changes):
    if not changes:return
    edits=sorted((a,b,data) for (a,b),data in changes.items())
    ends=[];deltas=[0];previous=0
    for start,end,data in edits:
        if previous>start:raise ValueError('overlapping spill allocation edit')
        ends.append(end);deltas.append(deltas[-1]+len(data)-(end-start));previous=end
    def shift(pos):return pos+deltas[bisect_right(ends,pos)]
    buf=bytearray();pos=0
    for start,end,data in edits:
        buf.extend(m.buf[pos:start]);buf.extend(data);pos=end
    buf.extend(m.buf[pos:]);m.buf=buf
    m.fix=[(shift(off),name) for off,name in m.fix]
    m.labels={k:shift(v) for k,v in m.labels.items()}
    m.branches=[(shift(a),shift(b),t,o) for a,b,t,o in m.branches]

def _blocks(m,lo,hi,frame,events,traps=()):
    all_slots=(1<<frame)-1
    boundaries={lo,hi}
    bounds={p for p in m.labels.values() if lo<=p<=hi}
    boundaries|=bounds
    ops={e.lo:e for e in events}
    for a,b,label,opcode in m.branches:
        if not lo<=a<hi:continue
        dest=m.labels.get(label,-2 if label in traps else -1)
        ops[a]=Op(a,b,kind='jump' if opcode==0xeb else 'branch',target=dest)
        boundaries.add(b)
        if lo<=dest<=hi:boundaries.add(dest)
    # RIP-rel instructions (including calls/imports) are not decoded from
    # zero displacement placeholders. Explicitly annotated ones are valid;
    # others remain opaque in their containing gap.
    cuts=sorted(set(ops)|boundaries)
    ordered=[];current=lo
    while current<hi:
        op=ops.get(current)
        if op is None:
            end=cuts[bisect_right(cuts,current)]
            op=gp_instruction(m.buf,current,end,all_slots)
            if op is None:
                op=Op(current,end,ALL_XMM,ALL_XMM,all_slots,kind='opaque',gdefs=ALL_GPR)
        if op.hi<=current or op.hi>cuts[bisect_right(cuts,current)]:return None
        ordered.append(op)
        if op.kind in ('ret','terminate'):boundaries.add(op.hi)
        current=op.hi
        if len(ordered)>MAX_EVENTS:return None
    blocks=[];block=[];starts={}
    for op in ordered:
        if op.lo in boundaries and block:
            starts[block[0].lo]=len(blocks);blocks.append(block);block=[]
        block.append(op)
    if block:
        starts[block[0].lo]=len(blocks);blocks.append(block)
    succ=[]
    for i,b in enumerate(blocks):
        last=b[-1];s=[]
        external=False
        if last.kind in ('jump','branch'):
            if last.target in starts:s.append(starts[last.target])
            elif last.target!=-2:external=True
        if last.kind not in ('jump','ret','terminate'):
            if i+1<len(blocks):s.append(i+1)
            else:external=True
        succ.append((s,external))
    return blocks,succ

def allocate(m,lo,hi,frame,report,traps=(),*,spill=True,values=False):
    events=m.spill_ops
    if not events or frame>MAX_FRAME or len(events)>MAX_EVENTS:return
    data=_blocks(m,lo,hi,frame,events,traps)
    if data is None:return
    blocks,succ=data;all_slots=(1<<frame)-1
    n=len(blocks);ins=[(0,0)]*n;outs=[(0,0)]*n
    preds=[set() for _ in blocks]
    for i,(ss,_) in enumerate(succ):
        for j in ss:preds[j].add(i)
    changes={};safe_rip=set();drop_fixes=set();stats=defaultdict(int);value_stats={}
    if values:
        from machine_values import simplify
        blocks,changes,drop_fixes=simplify(blocks,succ,preds,frame,value_stats)
    value_edits=dict(changes)
    def add_value_stats():
        for k,v in value_stats.items():report[k]=report.get(k,0)+v
    def finish_values():
        if not value_edits or _finish(m,value_edits,set(),drop_fixes):add_value_stats()
        else:report['machine_value_validation_fallbacks']=report.get('machine_value_validation_fallbacks',0)+1
    if not spill:
        finish_values()
        return
    use_def=[]
    for block in blocks:
        um=dm=0
        for x in block:um|=x.read&~dm;dm|=x.write
        use_def.append((um,dm))
    # Monotone backward liveness of physical XMM lanes and canonical words.
    todo=list(range(n));queued=set(todo);steps=0;work=0
    while todo:
        i=todo.pop();queued.remove(i);steps+=1
        if steps>max(10000,n*100):return finish_values()
        ss,external=succ[i];r=ALL_XMM if external else 0;f=all_slots if external else 0
        for j in ss:r|=ins[j][0];f|=ins[j][1]
        outs[i]=(r,f)
        um,dm=use_def[i];work+=len(blocks[i])
        if work>MAX_SLOT_WORK:return finish_values()
        for x in reversed(blocks[i]):r=xmm_before(x,r)
        new=(r,um|f&~dm)
        if new!=ins[i]:
            ins[i]=new
            for j in preds[i]-queued:todo.append(j);queued.add(j)
    stats['machine_spill_blocks']=n
    stats['machine_spill_opaque_spans']=sum(x.kind=='opaque' for b in blocks for x in b)
    # Form actual reaching-definition webs for frame words, allowing the same
    # physical register to carry a value through branches and loop backs.
    # A join of different definitions unifies them; a join with an unknown
    # definition escapes to the canonical stack. Existing register liveness
    # and previously allocated webs constrain each physical choice.
    busy=[];reg_after=[];allocated=[]
    for bi,block in enumerate(blocks):
        r,f=outs[bi];bb=[0]*len(block);ra=[0]*len(block)
        for i in range(len(block)-1,-1,-1):
            x=block[i];ra[i]=r;old=r
            r=xmm_before(x,r);f=x.read|f&~x.write
            bb[i]=r|old|x.defs
        busy.append(bb);reg_after.append(ra);allocated.append([0]*len(block))
    candidates_by_slot=defaultdict(list)
    for bi,block in enumerate(blocks):
        for i,x in enumerate(block):
            if x.kind=='fp_store':candidates_by_slot[x.slot].append((bi,i))
    webs=[]
    if len(events)*len(candidates_by_slot)>MAX_SLOT_WORK:return finish_values()
    for slot,defs in candidates_by_slot.items():
        if len(defs)>256:continue
        flag=bit(slot);D={p:bit(i+1) for i,p in enumerate(defs)}
        # Build sparse per-block events that may read/write this frame word.
        # Unknown pointer accesses are conservatively read + unknown def.
        events=[];trans=[]
        for bi,block in enumerate(blocks):
            es=[];last=0
            for j,x in enumerate(block):
                d=D.get((bi,j))
                if d:es.append((j,'def',d));last=d
                elif x.kind=='fp_read' and x.slot==slot:es.append((j,'read',0))
                elif x.kind in ('opaque','memory_barrier'):
                    es.append((j,'escape',1));last=1
                elif (x.read|x.write)&flag:
                    kill=bool(x.write&flag) or x.kind=='partial_frame_store'
                    es.append((j,'escape' if x.read&flag else 'kill',1 if kill else 0))
                    if kill:last=1
            events.append(es);trans.append(last)
        # Forward reaching definition analysis. Bit zero is a live-in or
        # opaque definition, distinct from zero (unreachable).
        sin=[0]*n;sout=[0]*n;todo=[0];queued={0};steps=0
        while todo:
            bi=todo.pop();queued.remove(bi);steps+=1
            if steps>max(10000,n*100):return finish_values()
            r=1 if bi==0 else 0
            for j in preds[bi]:r|=sout[j]
            new=(trans[bi] or r) if r else 0
            if r!=sin[bi] or new!=sout[bi]:
                sin[bi]=r;sout[bi]=new
                for j in succ[bi][0]:
                    if j not in queued:todo.append(j);queued.add(j)
        parent=list(range(len(defs)+1))
        def find(i):
            while parent[i]!=i:
                parent[i]=parent[parent[i]];i=parent[i]
            return i
        def indices(r):
            while r:
                k=(r&-r).bit_length()-1;r&=r-1;yield k
        def unify(r):
            ids=list(indices(r))
            if not ids:return
            root=find(ids[0])
            for k in ids[1:]:parent[find(k)]=root
        escaping=0;readsets=[];reached_defs=0
        for bi,es in enumerate(events):
            r=sin[bi]
            if not r:continue
            for j,kind,v in es:
                if kind=='def':r=v;reached_defs|=v
                elif kind=='read':
                    unify(r);readsets.append(((bi,j),r))
                    if r&1:escaping|=r
                else:
                    if kind=='escape':escaping|=r
                    if v:r=v
            if succ[bi][1]:escaping|=r
        escape_roots={find(k) for k in indices(escaping)}
        roots=defaultdict(lambda:[[],[]])
        for k,p in enumerate(defs,1):
            if reached_defs&bit(k):roots[find(k)][0].append(p)
        for p,r in readsets:
            if r and not r&1:roots[find((r&-r).bit_length()-1)][1].append(p)
        for root,(ds,rs) in roots.items():
            if root==find(0):continue
            escape=root in escape_roots
            if escape and len(rs)<max(2,2*len(ds)):continue
            if not rs:
                for bi,j in ds:
                    x=blocks[bi][j];changes[x.lo,x.hi]=b''
                    stats['machine_spill_dead_stores']+=1
                continue
            webs.append((slot,ds,rs,escape))
    stats['machine_spill_candidate_webs']=len(webs)
    weights,loops=natural_weights(blocks,succ,preds)
    stats['machine_spill_natural_loops']=loops
    # Prioritize machine natural-loop-weighted uses, not flat source slots.
    webs.sort(key=lambda w:(-sum(weights[bi] for bi,_ in (*w[1],*w[2])),w[0],w[1][0]))
    for slot,ds,rs,escape in webs:
        # Walk backwards from uses, stopping at each reaching definition.
        # Opaque paths force canonical storage, and no physical register can
        # remain allocated across an unmodeled machine instruction.
        uses=defaultdict(set);defines=defaultdict(set)
        for bi,j in ds:defines[bi].add(j)
        for bi,j in rs:uses[bi].add(j)
        live_in=[False]*n;live_out=[False]*n;todo=list(uses);queued=set(todo)
        places=set();live_after=set();blocked=0
        while todo:
            bi=todo.pop();queued.remove(bi);live=live_out[bi]
            for j in range(len(blocks[bi])-1,-1,-1):
                x=blocks[bi][j]
                if live:live_after.add((bi,j))
                if j in defines[bi]:
                    if live:
                        mask=busy[bi][j]
                        if not reg_after[bi][j]&bit(x.reg):mask&=~bit(x.reg)
                        blocked|=mask|allocated[bi][j];places.add((bi,j))
                    live=False
                elif j in uses[bi]:
                    # A full memory load may be coalesced with its
                    # destination at the web's last use.
                    mask=busy[bi][j]
                    if not live and x.prefix=='f2' and x.opcode==0x10:
                        mask&=~bit(x.reg)
                    blocked|=mask|allocated[bi][j];places.add((bi,j));live=True
                elif live:blocked|=busy[bi][j]|allocated[bi][j];places.add((bi,j))
            if live and not live_in[bi]:
                live_in[bi]=True
                for j in preds[bi]:
                    if not live_out[j]:
                        live_out[j]=True
                        if j not in queued:todo.append(j);queued.add(j)
        # A dead reaching definition may be encountered on another path.
        # It still needs its own storage decision, not a guessed register.
        if any(p not in places for p in ds):continue
        if any((blocks[bi][j].lo,blocks[bi][j].hi) in changes for bi,j in (*ds,*rs)):continue
        avail=LOW_XMM&~blocked
        # Physical coalescing has a stronger legality proof than simple
        # interference: if every reaching store originally read the same
        # physical register, that register already contains the web value.
        # Its original reads can coexist; only an intervening low definition
        # (except a same-web reload) can invalidate that identity.
        source_regs={blocks[bi][j].reg for bi,j in ds}
        if len(source_regs)==1:
            r=next(iter(source_regs));flag=bit(r)
            if all(not allocated[bi][j]&flag and
                   (not (bi,j) in live_after or not blocks[bi][j].defs&flag or
                    (j in uses[bi] and blocks[bi][j].prefix=='f2' and blocks[bi][j].opcode==0x10 and blocks[bi][j].reg==r))
                   for bi,j in places):
                avail|=flag
        if not avail:continue
        best=None
        for r in range(16):
            if not avail&bit(r):continue
            proposal=_score_web(m,blocks,succ,preds,ds,rs,escape,r,weights,places,live_after,busy,reg_after,allocated,changes)
            if proposal is not None and (best is None or proposal[0]>best[0]):
                best=proposal;reg=r
        if best is None:
            stats['machine_spill_cost_rejections']+=1
            continue
        key,edits,rip,extra,retargeted,mem,moves,merges,retargeted_edges=best
        for bi,j in places|extra:allocated[bi][j]|=bit(reg)
        changes.update(edits);safe_rip.update(rip)
        stats['machine_spill_allocated_webs']+=1
        stats['machine_spill_memory_ops_removed']+=len(rs)+(0 if escape else len(ds))
        stats['machine_spill_write_through_webs']+=int(escape)
        stats['machine_spill_cross_block_webs']+=len({bi for bi,_ in places})>1
        stats['machine_spill_retargeted_producers']+=retargeted
        stats['machine_spill_retargeted_producer_edges']+=retargeted_edges
        stats['machine_spill_weighted_memory_removed']+=mem
        stats['machine_spill_weighted_copies_inserted']+=moves
        stats['machine_spill_weighted_merge_copies']+=merges
        stats['machine_spill_weighted_instruction_savings']+=key[1]
    # Coalesce an actual physical-register copy by retargeting its original
    # reaching producer chain. No frame spill is required for this case.
    # This covers two-address update chains such as move a->tmp, add tmp,
    # move tmp->a. All original uses of the source and destination must
    # remain valid; unknown effects, live upper values, or intersecting
    # allocations conservatively leave the original copy intact.
    copies=[]
    for bi,block in enumerate(blocks):
        for j,x in enumerate(block):
            if (x.kind=='sse_reg' and (x.prefix,x.opcode) in (('66',0x28),('f2',0x10))
                    and x.src!=x.reg and x.src>=0):
                copies.append((bi,j))
    copies.sort(key=lambda p:(-weights[p[0]],p[0],p[1]))
    for bi,j in copies:
        x=blocks[bi][j];old=x.src;reg=x.reg
        if (x.lo,x.hi) in changes or allocated[bi][j]&(bit(old)|bit(reg)):continue
        if x.prefix=='66' and reg_after[bi][j]&bit(reg+16):continue
        chain=producer_chain(m,blocks,succ,preds,(bi,j),reg,busy,reg_after,allocated,changes,old_override=old)
        if chain is None:continue
        pp,edits,rips,cross=chain
        before=x.hi-x.lo+sum(b-a for a,b in edits)
        if sum(map(len,edits.values()))>before:continue
        changes.update(edits);safe_rip.update(rips);changes[x.lo,x.hi]=b''
        for b,k in pp|{(bi,j)}:allocated[b][k]|=bit(reg)
        stats['machine_spill_coalesced_physical_copies']+=1
        stats['machine_spill_coalesced_copy_edges']+=int(cross)
        stats['machine_spill_weighted_instruction_savings']+=weights[bi]+sum(weights[b] for b,k in pp if (blocks[b][k].lo,blocks[b][k].hi) in edits and not edits[blocks[b][k].lo,blocks[b][k].hi])
    if changes:
        if _finish(m,changes,safe_rip,drop_fixes):
            if any(k.startswith('machine_spill_') for k in stats):stats['machine_spill_changed_functions']=1
            add_value_stats()
        else:return finish_values()
    else:add_value_stats()
    for k,v in stats.items():report[k]=report.get(k,0)+v

def _finish(m,changes,safe_rip,drop_fixes):
    if not changes:return False
    fixes={off for off,_ in m.fix};labels=set(m.labels.values())
    if not drop_fixes<=fixes:return False
    actual_drops=set()
    for (a,b),data in changes.items():
        if any(a<p<b for p in labels):return False
        interior=[p for p in fixes if a<=p<b]
        if interior:
            if interior==[b-4] and b-4 in drop_fixes:
                actual_drops.add(b-4)
            elif ((a,b) not in safe_rip or len(data)!=b-a or interior!=[b-4] or data[-4:]!=m.buf[b-4:b]):
                return False
    if actual_drops!=drop_fixes:return False
    if drop_fixes:m.fix=[(p,name) for p,name in m.fix if p not in drop_fixes]
    _patch(m,changes)
    return True
