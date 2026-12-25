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

def gpr_frame(m,start,slot,store):
    record(m,start,read=0 if store else bit(slot),write=bit(slot) if store else 0)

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
        return Op(lo,i+imm) if i+imm<=hi else None
    elif 0xb0<=opcode<=0xbf:
        imm=1 if opcode<0xb8 else 8 if rex&8 else 2 if word else 4
        return Op(lo,i+imm) if i+imm<=hi else None
    elif opcode in (0x90,0x98,0x99):
        return Op(lo,i)
    elif opcode==0xc9 and i<hi and code[i]==0xc3:
        return Op(lo,i+1,use=0xff01,kind='ret')
    elif opcode in REG_RM or opcode in RM_OTHER or opcode in RM_IMM:
        imm=RM_IMM.get(opcode,0)
        if word and imm==4:imm=2
    else:return None
    if i>=hi:return None
    modrm=code[i];i+=1
    mod=modrm>>6;rm=modrm&7;group=(modrm>>3)&7
    if opcode==0xff and group not in (0,1):return None
    if opcode==0xfe and group not in (0,1):return None
    if opcode in (0xf6,0xf7) and group in (0,1):
        if group==1:return None
        imm=1 if opcode==0xf6 else 2 if word else 4
    if opcode in (0xc6,0xc7) and group!=0:return None
    if mod==3:
        if i+imm>hi:return None
        if scalar:
            reg=group+(8 if rex&4 else 0);src=rm+(8 if rex&1 else 0)
            if ext==0x2a:return Op(lo,i,defs=bit(reg))
            if ext==0x2c:return Op(lo,i,use=bit(src))
            # Register MOVSD preserves the destination's upper lane.
            if ext==0x10:return Op(lo,i,use=bit(src),defs=bit(reg))
            if ext==0x11:return Op(lo,i,use=bit(reg),defs=bit(src))
            return None
        return Op(lo,i+imm)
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
        if ext==0x2c:return Op(lo,end,read=all_slots,kind='memory_barrier')
        return None
    if opcode==0x8d:
        # Address creation does not touch frame data, but later dereference
        # or call is opaque/read-all and will require canonical stores.
        return Op(lo,end)
    if mod==0 and rm==5:
        # RIP-relative image data (not a frame alias).
        return Op(lo,end)
    if direct and d<0 and d%8==0:
        s=-d//8-1
        if bit(s)&all_slots:
            # Frame operations in the GP allowlist read at most this one word.
            # Only complete-width stores/updates kill the previous value.
            store = opcode in (0x01,0x09,0x21,0x29,0x31,0x87,0x88,0x89,
                               0xc6,0xc7,0xc0,0xc1,0xd0,0xd1,0xd2,0xd3,0xfe,0xff)
            store |= opcode in (0x80,0x81,0x83) and group!=7
            store |= opcode in (0xf6,0xf7) and group in (2,3)
            if ext is not None:store=0x90<=ext<=0x9f
            full=bool(rex&8) and opcode not in (0x88,0x80,0xc6,0xc0,0xd0,0xd2,0xfe,0xf6) and ext is None
            kill=store and full
            pure_store=kill and opcode in (0x89,0xc7)
            return Op(lo,end,read=0 if pure_store else bit(s),write=bit(s) if kill else 0,
                      kind='partial_frame_store' if store and not kill else '')
    return Op(lo,end,read=all_slots,kind='memory_barrier')

def _reg(prefix,opcode,dst,src):
    p=bytes.fromhex(prefix)
    rex=0x40|(4 if dst>=8 else 0)|(1 if src>=8 else 0)
    return p+(bytes((rex,)) if rex!=0x40 else b'')+bytes((0x0f,opcode,0xc0|((dst&7)<<3)|(src&7)))


def _copy(dst,src,zero_upper=False):
    # Memory MOVSD clears the high 64-bit lane; MOVQ preserves the low bits
    # equally (including signaling NaN) and reproduces upper-lane zeroing.
    return _reg('f3',0x7e,dst,src) if zero_upper else b'' if dst==src else _reg('f2',0x10,dst,src)

def _read_as_reg(op,r):
    return _copy(op.reg,r,True) if op.prefix=='f2' and op.opcode==0x10 else _reg(op.prefix,op.opcode,op.reg,r)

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
                op=Op(current,end,ALL_XMM,ALL_XMM,all_slots,kind='opaque')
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

def allocate(m,lo,hi,frame,report,traps=()):
    events=m.spill_ops
    if not events or frame>MAX_FRAME or len(events)>MAX_EVENTS:return
    data=_blocks(m,lo,hi,frame,events,traps)
    if data is None:return
    blocks,succ=data;all_slots=(1<<frame)-1
    n=len(blocks);ins=[(0,0)]*n;outs=[(0,0)]*n
    preds=[set() for _ in blocks]
    for i,(ss,_) in enumerate(succ):
        for j in ss:preds[j].add(i)
    use_def=[]
    for block in blocks:
        ur=dr=um=dm=0
        for x in block:
            ur|=x.use&~dr;dr|=x.defs;um|=x.read&~dm;dm|=x.write
        use_def.append((ur,dr,um,dm))
    # Monotone backward liveness of physical XMM lanes and canonical words.
    todo=list(range(n));queued=set(todo);steps=0
    while todo:
        i=todo.pop();queued.remove(i);steps+=1
        if steps>max(10000,n*100):return
        ss,external=succ[i];r=ALL_XMM if external else 0;f=all_slots if external else 0
        for j in ss:r|=ins[j][0];f|=ins[j][1]
        outs[i]=(r,f)
        ur,dr,um,dm=use_def[i];new=(ur|r&~dr,um|f&~dm)
        if new!=ins[i]:
            ins[i]=new
            for j in preds[i]-queued:todo.append(j);queued.add(j)
    changes={};stats=defaultdict(int)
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
            r=x.use|r&~x.defs;f=x.read|f&~x.write
            bb[i]=r|old|x.use|x.defs
        busy.append(bb);reg_after.append(ra);allocated.append([0]*len(block))
    candidates_by_slot=defaultdict(list)
    for bi,block in enumerate(blocks):
        for i,x in enumerate(block):
            if x.kind=='fp_store':candidates_by_slot[x.slot].append((bi,i))
    webs=[]
    if len(events)*len(candidates_by_slot)>MAX_SLOT_WORK:return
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
            if steps>max(10000,n*100):return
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
    # Larger use-def webs first; each physical register can be reused by
    # any noninterfering web, including within a single lexical variable.
    webs.sort(key=lambda w:(-len(w[1])-len(w[2]),w[0],w[1][0]))
    for slot,ds,rs,escape in webs:
        # Walk backwards from uses, stopping at each reaching definition.
        # Opaque paths force canonical storage, and no physical register can
        # remain allocated across an unmodeled machine instruction.
        uses=defaultdict(set);defines=defaultdict(set)
        for bi,j in ds:defines[bi].add(j)
        for bi,j in rs:uses[bi].add(j)
        live_in=[False]*n;live_out=[False]*n;todo=list(uses);queued=set(todo)
        places=set();blocked=0
        while todo:
            bi=todo.pop();queued.remove(bi);live=live_out[bi]
            for j in range(len(blocks[bi])-1,-1,-1):
                x=blocks[bi][j]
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
        avail=LOW_XMM&~blocked
        if not avail:continue
        # Prefer an endpoint register to coalesce its defining copy.
        preference=defaultdict(int)
        for bi,j in ds:preference[blocks[bi][j].reg]+=1
        for bi,j in rs:
            x=blocks[bi][j]
            if x.prefix=='f2' and x.opcode==0x10:preference[x.reg]+=1
        reg=max((r for r in range(16) if avail&bit(r)),key=lambda r:(preference[r],-r))
        for bi,j in places:allocated[bi][j]|=bit(reg)
        for bi,j in ds:
            x=blocks[bi][j];changes[x.lo,x.hi]=(bytes(m.buf[x.lo:x.hi]) if escape else b'')+_copy(reg,x.reg)
        for bi,j in rs:
            x=blocks[bi][j];changes[x.lo,x.hi]=_read_as_reg(x,reg)
        stats['machine_spill_allocated_webs']+=1
        stats['machine_spill_memory_ops_removed']+=len(rs)+(0 if escape else len(ds))
        stats['machine_spill_write_through_webs']+=int(escape)
        stats['machine_spill_cross_block_webs']+=len({bi for bi,_ in places})>1
    if changes:
        # Every edit is a recorded frame SSE instruction. No labels or fixups
        # can reside inside, including on a not-taken trap edge.
        points=set(m.labels.values())|{off for off,_ in m.fix}
        fixes={off for off,_ in m.fix}
        if any(a in fixes or any(a<p<b for p in points) for a,b in changes):return
        _patch(m,changes)
        stats['machine_spill_changed_functions']=1
    for k,v in stats.items():report[k]=report.get(k,0)+v
