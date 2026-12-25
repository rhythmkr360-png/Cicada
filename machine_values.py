"""Machine CFG raw-value equality propagation and dead move/store removal.

A partition describes equality *of current physical locations*, not static
definition IDs (a loop can execute one definition with many different values).
At a join only equalities true on every incoming path survive. Unknown memory
effects invalidate frame identities; unknown instructions also invalidate XMM
identities. We never value-number floating arithmetic or drop its exceptions.
"""
from collections import defaultdict
from dataclasses import replace
from machine_spills import Op,bit,_reg,xmm_before,sse_roles,ALL_XMM,MAX_SLOT_WORK,natural_weights

MAX_VALUE_WORK=12_000_000
MAX_CONSTANTS=256
GPRS=32
LANES=48
PLAIN_COPIES={('66',0x28),('f2',0x10)}

def indices(mask):
    while mask:
        i=(mask&-mask).bit_length()-1;yield i;mask&=mask-1

class Partition:
    """Small mutable partition; stable canonical tuples at block boundaries."""
    def __init__(self,labels):
        self.labels=list(labels);self.groups=defaultdict(set)
        for i,k in enumerate(labels):self.groups[k].add(i)
        self.serial=len(labels)
    def same(self,i,j):return self.labels[i]==self.labels[j]
    def kill(self,i):
        k=self.labels[i];g=self.groups[k]
        if len(g)==1:return
        g.remove(i);k=self.serial;self.serial+=1
        self.labels[i]=k;self.groups[k]={i}
    def assign(self,d,s):
        if self.same(d,s):return
        g=self.groups[self.labels[d]];g.remove(d)
        if not g:del self.groups[self.labels[d]]
        k=self.labels[s];self.labels[d]=k;self.groups[k].add(d)
    def state(self):
        canon={}
        return tuple(canon.setdefault(k,i) for i,k in enumerate(self.labels))

def meet(a,b):
    if a==b:return a
    labels={}
    return tuple(labels.setdefault((x,y),i) for i,(x,y) in enumerate(zip(a,b)))

def literal_indices(blocks,frame):
    values={0}
    for b in blocks:
        for x in b:
            if x.literal>=0:values.add(x.literal)
    if len(values)>MAX_CONSTANTS:return None
    return {v:LANES+frame+i for i,v in enumerate(sorted(values))}

def transfer(p,x,frame,constants):
    z=constants[0]
    if x.kind=='gp_store':
        p.assign(LANES+x.slot,GPRS+x.gsrc);return
    if x.kind=='gp_load':
        p.assign(GPRS+x.gdst,LANES+x.slot);return
    if x.kind=='gp_copy':
        p.assign(GPRS+x.gdst,GPRS+x.gsrc);return
    if x.kind in ('gp_literal','gp_zero'):
        p.assign(GPRS+x.gdst,constants[x.literal]);return
    if x.kind=='fbits':
        p.assign(GPRS+x.gdst,x.reg);return
    if x.kind=='gtofp':
        p.assign(x.reg,GPRS+x.gsrc);p.assign(x.reg+16,z);return
    if x.kind=='fp_store':
        p.assign(LANES+x.slot,x.reg);return
    if x.kind=='fp_read' and (x.prefix,x.opcode)==('f2',0x10):
        p.assign(x.reg,LANES+x.slot);p.assign(x.reg+16,z);return
    if x.kind in ('sse_reg','raw_sse_copy') and (x.prefix,x.opcode) in PLAIN_COPIES:
        # The low/high assignments are independent lanes.
        p.assign(x.reg,x.src)
        if x.prefix=='66':p.assign(x.reg+16,x.src+16)
        return
    if x.kind=='sse_movq':
        p.assign(x.reg,x.src);p.assign(x.reg+16,z);return
    if x.kind=='sse_rip' and x.literal>=0:
        p.assign(x.reg,constants[x.literal]);p.assign(x.reg+16,z);return
    if x.kind=='sse_reg' and (x.prefix,x.opcode)==('66',0x57) and x.reg==x.src:
        p.assign(x.reg,z);p.assign(x.reg+16,z);return
    for i in indices(x.defs):p.kill(i)
    for i in indices(x.gdefs):p.kill(GPRS+i)
    mask=x.write
    if x.kind in ('opaque','memory_barrier'):mask=(1<<frame)-1
    elif x.kind=='partial_frame_store':mask|=x.read
    for i in indices(mask):p.kill(LANES+i)

def reaching_partitions(blocks,succ,preds,frame,constants):
    # Entry values (including incoming stack/register words) are unknown.
    # Distinct literal nodes represent distinct immutable bit patterns.
    initial=tuple(range(LANES+frame+len(constants)))
    n=len(blocks);ins=[None]*n;outs=[None]*n;todo=[0];queued={0};work=0
    while todo:
        i=todo.pop();queued.remove(i)
        incoming=initial if i==0 else None
        for j in sorted(preds[i]):
            if outs[j] is not None:
                incoming=outs[j] if incoming is None else meet(incoming,outs[j])
        if incoming is None or incoming==ins[i]:continue
        work+=len(incoming)*(1+len(preds[i]))+len(blocks[i])
        if work>MAX_VALUE_WORK:return None
        ins[i]=incoming;p=Partition(incoming)
        for x in blocks[i]:transfer(p,x,frame,constants)
        outgoing=p.state()
        if outgoing!=outs[i]:
            outs[i]=outgoing
            for j in succ[i][0]:
                if j not in queued:todo.append(j);queued.add(j)
    return ins

def _empty(x):
    return Op(x.lo,x.hi,kind='elided')

def _regop(x,prefix,opcode,dst,src):
    if (prefix,opcode)==('f3',0x7e):
        return Op(x.lo,x.hi,use=bit(src),defs=bit(dst)|bit(dst+16),
                  kind='sse_movq',prefix=prefix,opcode=opcode,reg=dst,src=src)
    use,defs=sse_roles(prefix,opcode,dst,src)
    return Op(x.lo,x.hi,use,defs,kind='sse_reg',prefix=prefix,opcode=opcode,reg=dst,src=src)

def _known_reg(p,location,dst=None):
    if dst is not None and p.same(location,dst):return dst
    return next((r for r in range(16) if p.same(location,r)),None)

def _reload(p,x,loc,z):
    """Preserve both lanes exactly (no liveness assumption at this stage)."""
    dst=x.reg;r=_known_reg(p,loc,dst)
    if r is None:return None
    if r==dst and p.same(dst+16,z):return _empty(x),b'','machine_value_identity_loads'
    if p.same(r+16,z):
        return _regop(x,'66',0x28,dst,r),_reg('66',0x28,dst,r),'machine_value_forwarded_loads'
    return _regop(x,'f3',0x7e,dst,r),_reg('f3',0x7e,dst,r),'machine_value_forwarded_loads'

def _gcopy(x,d,s):
    code=bytes((0x48|(4 if s>=8 else 0)|(1 if d>=8 else 0),0x89,0xc0|((s&7)<<3)|(d&7)))
    return Op(x.lo,x.hi,kind='gp_copy',gdefs=bit(d),gdst=d,gsrc=s),code,'machine_value_gp_forwarded_loads'

def _gp_reg(p,loc,dst=None):
    if dst is not None and p.same(loc,GPRS+dst):return dst
    return next((r for r in range(16) if r not in (4,5) and p.same(loc,GPRS+r)),None)

def _gp_fold(x,reg):
    # The original proof names a direct full-width RBP word; preserve its
    # exact integer opcode, operand direction, immediate and register field.
    # Change only the ModRM addressing mode/rm and REX.B. No flags change.
    data=bytearray(x.gp_raw);at=x.gp_modrm
    if not (data and 0x48<=data[0]<=0x4f and at>0 and data[at]>>6 in (1,2)):
        return None
    data[0]=(data[0]&~1)|(reg>=8)
    data[at]=(data[at]&0x38)|0xc0|(reg&7)
    del data[at+1:at+1+x.gp_disp]
    return replace(x,read=0,kind='gp_folded_operand'),bytes(data),'machine_value_gp_folded_memory_operands'

def simplify_exact(blocks,ins,frame,constants,changes,drop_fixes,stats,weights):
    """Choose only rewrites preserving *every* represented physical value.

    This runs before dead-lane elimination, so later forwarding never relies
    on a dropped dead definition or on a high lane whose original value was
    intentionally discarded.
    """
    z=constants[0];out=[]
    for bi,block in enumerate(blocks):
        if ins[bi] is None:out.append(block);continue
        p=Partition(ins[bi]);new=[]
        for x in block:
            result=None;pair=(x.prefix,x.opcode)
            if x.kind=='gp_store' and p.same(LANES+x.slot,GPRS+x.gsrc):
                result=_empty(x),b'','machine_value_gp_identity_stores'
            elif x.kind in ('gp_load','gp_literal') and x.gdst not in (4,5):
                loc=LANES+x.slot if x.kind=='gp_load' else constants[x.literal]
                r=_gp_reg(p,loc,x.gdst)
                if r==x.gdst:result=_empty(x),b'','machine_value_gp_identity_loads'
                elif r is not None and x.kind=='gp_load':result=_gcopy(x,x.gdst,r)
            elif x.kind=='gp_frame_operand':
                r=_gp_reg(p,LANES+x.slot)
                if r is not None:result=_gp_fold(x,r)
            elif x.kind=='gp_copy' and x.gdst not in (4,5) and p.same(GPRS+x.gdst,GPRS+x.gsrc):
                result=_empty(x),b'','machine_value_gp_identity_copies'
            elif x.kind=='fbits' and x.gdst not in (4,5) and p.same(GPRS+x.gdst,x.reg):
                result=_empty(x),b'','machine_value_identity_bit_transfers'
            elif x.kind=='gtofp':
                result=_reload(p,x,GPRS+x.gsrc,z)
                if result is not None:
                    result=result[0],result[1],'machine_value_forwarded_bit_transfers'
            elif x.kind=='fp_store' and p.same(LANES+x.slot,x.reg):
                result=_empty(x),b'','machine_value_identity_stores'
            elif x.kind=='fp_read':
                loc=LANES+x.slot
                if pair==('f2',0x10):result=_reload(p,x,loc,z)
                else:
                    r=_known_reg(p,loc)
                    if r is not None:
                        # All scalar FP arithmetic/ordered compare execute
                        # exactly the same operation with the same raw RHS.
                        result=(_regop(x,x.prefix,x.opcode,x.reg,r),_reg(x.prefix,x.opcode,x.reg,r),
                                'machine_value_folded_memory_operands')
            elif x.kind in ('sse_reg','raw_sse_copy') and pair in PLAIN_COPIES:
                if p.same(x.reg,x.src) and (x.prefix=='f2' or p.same(x.reg+16,x.src+16)):
                    result=_empty(x),b'','machine_value_identity_copies'
            elif x.kind=='sse_reg' and pair==('66',0x57) and x.reg==x.src and p.same(x.reg,z) and p.same(x.reg+16,z):
                result=_empty(x),b'','machine_value_identity_zero'
            elif x.kind=='sse_rip' and x.literal>=0:
                result=_reload(p,x,constants[x.literal],z)
            if result is not None:
                y,data,key=result;changes[x.lo,x.hi]=data;stats[key]+=1
                stats['machine_value_weighted_changed']+=weights[bi]
                if not data:stats['machine_value_weighted_eliminated']+=weights[bi]
                if x.kind=='sse_rip':drop_fixes.add(x.hi-4)
                new.append(y)
            else:new.append(x)
            # Exact-stage rewritten semantics preserve the complete original
            # partition; transfer the original for maximum effect precision.
            transfer(p,x,frame,constants)
        out.append(new)
    return out

def pure(x):
    return (x.kind in ('fp_store','frame_store','gp_store','sse_movq','gtofp')
            or x.kind=='fp_read' and (x.prefix,x.opcode)==('f2',0x10)
            or x.kind=='sse_rip' and x.literal>=0
            or x.kind in ('sse_reg','raw_sse_copy') and (x.prefix,x.opcode) in PLAIN_COPIES
            or x.kind=='sse_reg' and (x.prefix,x.opcode)==('66',0x57) and x.reg==x.src)

def dead(x,r,f):
    return pure(x) and not (x.defs&r or x.write&f)

def demand(x,r,f):
    if dead(x,r,f):return r,f
    if x.kind in ('sse_reg','raw_sse_copy') and (x.prefix,x.opcode) in PLAIN_COPIES:
        before=r&~x.defs
        if r&bit(x.reg):before|=bit(x.src)
        if x.prefix=='66' and r&bit(x.reg+16):before|=bit(x.src+16)
        return before,x.read|f&~x.write
    if x.kind=='sse_movq':
        return (r&~x.defs)|(bit(x.src) if r&bit(x.reg) else 0),x.read|f&~x.write
    return xmm_before(x,r),x.read|f&~x.write

def eliminate_dead(blocks,succ,preds,frame,changes,drop_fixes,stats,weights):
    n=len(blocks);ins=[(0,0)]*n;outs=[(0,0)]*n;todo=list(range(n));queued=set(todo);work=0
    all_slots=(1<<frame)-1
    # Demand-driven backward fixed point: a dead pure write needs neither its
    # source nor the old target. Unlike deleting once, this removes whole
    # chains whose outputs never become live across joins/backedges.
    while todo:
        i=todo.pop();queued.remove(i);ss,external=succ[i]
        r=ALL_XMM if external else 0;f=all_slots if external else 0
        for j in ss:r|=ins[j][0];f|=ins[j][1]
        outs[i]=(r,f);work+=len(blocks[i])
        if work>MAX_SLOT_WORK:return blocks
        for x in reversed(blocks[i]):r,f=demand(x,r,f)
        if (r,f)!=ins[i]:
            ins[i]=(r,f)
            for j in preds[i]-queued:todo.append(j);queued.add(j)
    out=[]
    for bi,block in enumerate(blocks):
        r,f=outs[bi];new=[]
        for x in reversed(block):
            key=None;y=x;data=None
            if dead(x,r,f):
                key='machine_value_dead_frame_stores' if x.write else 'machine_value_dead_bit_moves'
                y=_empty(x);data=b''
                if x.kind=='sse_rip':drop_fixes.add(x.hi-4)
            elif x.kind=='sse_movq' and not r&bit(x.reg+16):
                # The exact stage required zeroing the upper lane. It is now
                # proved dead in the rewritten CFG; use a full-register
                # copy, or eliminate the identity on the demanded low lane.
                if x.reg==x.src:y=_empty(x);data=b'';key='machine_value_dead_upper_clears'
                else:y=_regop(x,'66',0x28,x.reg,x.src);data=_reg('66',0x28,x.reg,x.src);key='machine_value_full_register_copies'
            if key:
                changes[x.lo,x.hi]=data;stats[key]+=1
                if not data:stats['machine_value_weighted_eliminated']+=weights[bi]
            new.append(y);r,f=demand(x,r,f)
        out.append(list(reversed(new)))
    return out

def simplify(blocks,succ,preds,frame,report):
    constants=literal_indices(blocks,frame)
    if constants is None:return blocks,{},set()
    ins=reaching_partitions(blocks,succ,preds,frame,constants)
    if ins is None:return blocks,{},set()
    changes={};drop_fixes=set();stats=defaultdict(int)
    weights,loops=natural_weights(blocks,succ,preds)
    stats['machine_value_natural_loops']=loops
    current=simplify_exact(blocks,ins,frame,constants,changes,drop_fixes,stats,weights)
    current=eliminate_dead(current,succ,preds,frame,changes,drop_fixes,stats,weights)
    stats['machine_value_blocks']=len(blocks)
    stats['machine_value_changed_instructions']=len(changes)
    for k,v in stats.items():report[k]=report.get(k,0)+v
    return current,changes,drop_fixes
