"""Conservative typed-tree optimization. Never changes the packed source."""
from __future__ import annotations
from dataclasses import replace
import math
import struct

INT_MIN=-(1<<63); INT_MAX=(1<<63)-1
MASK=(1<<64)-1
LITS=('int','float','bool')
ARITH=('+','-','*','/','%')
CMP=('==','!=','<','<=','>','>=')
BIN=ARITH+CMP+('&&','||')
def wrap(x): return ((x+ (1<<63))&MASK)-(1<<63)
def quot(a,b):
    if not b or (a==INT_MIN and b==-1): raise ArithmeticError()
    return (abs(a)//abs(b))*(-1 if (a<0)!=(b<0) else 1)
def node(x,op,*args,typ=None):
    return type(x)(op,tuple(args),x.typ if typ is None else typ)
def literal(x,value):
    return node(x,{'i':'int','b':'bool','d':'float'}[x.typ],value)
def children(x):
    for a in x.a:
        if hasattr(a,'op'): yield a
        elif isinstance(a,tuple):
            yield from (y for y in a if hasattr(y,'op'))
def walk(x):
    yield x
    for a in children(x): yield from walk(a)
def reads(x): return {a.a[0] for a in walk(x) if a.op=='var'}
def writes(x): return {a.a[0] for a in walk(x) if a.op in ('decl','set')}
def key(x):
    def k(v):
        if hasattr(v,'op'): return key(v)
        if isinstance(v,tuple): return tuple(k(z) for z in v)
        if isinstance(v,float): return struct.pack('<d',v)
        return v
    return (x.op,x.typ,tuple(k(v) for v in x.a))
def total(x):
    """No observable side effect, language trap, or possible nontermination."""
    op,a=x.op,x.a
    if op in LITS or op=='var': return True
    if op=='call': return False
    if op=='cast' and x.typ=='i' and a[1].typ=='d':
        return a[1].op=='float' and math.isfinite(a[1].a[0]) and INT_MIN<=a[1].a[0]<(1<<63)
    if op in ('/','%') and x.typ=='i':
        if a[1].op!='int' or not a[1].a[0]: return False
        if op=='/' and a[1].a[0]==-1 and (a[0].op!='int' or a[0].a[0]==INT_MIN): return False
    return op in (*BIN,'cast','neg','not','sqrt') and all(total(c) for c in children(x))

class Optimizer:
    def __init__(self,fs,level='3',report=None):
        self.level=level
        self.report=report if report is not None else {}
        self.leaves={}
        for f in fs:
            body=f.body
            if body.op=='block' and len(body.a[0])==1 and body.a[0][0].op=='return':
                body=body.a[0][0].a[0]
            if body.op!='block':
                ns=list(walk(body))
                if len(ns)<=14 and all(z.op not in ('call','sys','bytes','foreign') for z in ns):
                    self.leaves[f.id]=(body,len(f.args))
    def hit(self,name,n=1): self.report[name]=self.report.get(name,0)+n
    def fold(self,x,args):
        op=x.op
        try:
            if op=='neg':
                v=args[0].a[0]; return literal(x,wrap(-v) if x.typ=='i' else -v)
            if op=='not': return literal(x,not args[0].a[0])
            if op=='cast':
                v=args[0].a[0]
                if x.typ=='b': return literal(x,bool(v))
                if x.typ=='d': return literal(x,float(v))
                if INT_MIN<=v<(1<<63): return literal(x,int(v))
                return None
            a,b=(y.a[0] for y in args)
            if op in CMP:
                v={'==':lambda:a==b,'!=':lambda:a!=b,'<':lambda:a<b,'<=':lambda:a<=b,'>':lambda:a>b,'>=':lambda:a>=b}[op]()
                return literal(x,v)
            if op in ('&&','||'): return literal(x,a and b if op=='&&' else a or b)
            if x.typ=='i':
                if op=='%':
                    if not b: return None
                    v=0 if (a==INT_MIN and b==-1) else a-quot(a,b)*b
                elif op=='/': v=quot(a,b)
                elif op=='+': v=wrap(a+b)
                elif op=='-': v=wrap(a-b)
                else: v=wrap(a*b)
                return literal(x,v)
            if x.typ=='d':
                v={'+':lambda:a+b,'-':lambda:a-b,'*':lambda:a*b,'/':lambda:a/b}[op]()
                # Preserve runtime IEEE nonfinite values and signed zeros.
                if math.isfinite(v): return literal(x,v)
        except (ArithmeticError,ValueError,OverflowError): pass
        return None
    def expr(self,x,env,depth=0):
        op,a=x.op,x.a
        if op in (*LITS,'bytes','foreign'): return x
        if op=='var':
            if a[0] in env:
                self.hit('constant_propagations')
                return env[a[0]]
            return x
        if op=='sys':return node(x,'sys',a[0],tuple(self.expr(z,env,depth) for z in a[1]))
        if op=='call':
            fid,raw=a
            args=tuple(self.expr(z,env,depth) for z in raw)
            if self.level=='3' and depth<3 and fid in self.leaves and all(total(z) for z in args):
                b,nargs=self.leaves[fid]
                counts=[0]*nargs
                for v in walk(b):
                    if v.op=='var': counts[v.a[0]]+=1
                # Duplicating complex args is rarely profitable, even when safe.
                if all(count<=1 or arg.op in (*LITS,'var') for count,arg in zip(counts,args)):
                    self.hit('inlined_calls')
                    # Substitute as syntax, not as caller environment: nonliteral
                    # argument expressions are evaluated with caller slot IDs intact.
                    def sub(z):
                        if z.op=='var': return args[z.a[0]]
                        return node(z,z.op,*(sub(t) if hasattr(t,'op') else tuple(sub(q) if hasattr(q,'op') else q for q in t) if isinstance(t,tuple) else t for t in z.a))
                    return self.expr(sub(b),{},depth+1)
            return node(x,'call',fid,args)
        if op=='cast':
            y=self.expr(a[1],env,depth)
            if y.typ==x.typ or x.typ=='i' and y.typ=='b' and y.op=='bool':
                if y.typ==x.typ:
                    self.hit('eliminated_instructions');return y
            z=node(x,op,a[0],y)
            if y.op in LITS:
                v=self.fold(z,(y,))
                if v is not None: self.hit('constant_folds');return v
            return z
        if op=='sqrt':
            y=self.expr(a[0],env,depth)
            if y.op=='float' and y.a[0]>=0.0:
                self.hit('constant_folds');return literal(x,math.sqrt(y.a[0]))
            return node(x,op,y)
        if op in ('neg','not'):
            y=self.expr(a[0],env,depth); z=node(x,op,y)
            if y.op in LITS:
                self.hit('constant_folds');return self.fold(z,(y,))
            if y.op==op and (op=='not' or x.typ=='i'):
                self.hit('eliminated_instructions');return y.a[0]
            return z
        if op not in BIN: raise ValueError('unknown optimizer expr '+op)
        l=self.expr(a[0],env,depth)
        if op=='&&' and l.op=='bool' and not l.a[0] or op=='||' and l.op=='bool' and l.a[0]:
            self.hit('eliminated_instructions');return l
        r=self.expr(a[1],env,depth)
        if l.op in LITS and r.op in LITS:
            v=self.fold(x,(l,r))
            if v is not None: self.hit('constant_folds');return v
        result=None
        if x.typ=='i' and op in ARITH:
            if r.op=='int' and ((op in ('+','-') and r.a[0]==0) or (op in ('*','/') and r.a[0]==1)): result=l
            elif l.op=='int' and ((op=='+' and l.a[0]==0) or (op=='*' and l.a[0]==1)): result=r
            elif op=='*' and ((l.op=='int' and not l.a[0] and total(r)) or (r.op=='int' and not r.a[0] and total(l))): result=literal(x,0)
            elif op=='%' and r.op=='int' and r.a[0] in (1,-1) and total(l): result=literal(x,0)
            elif op=='-' and key(l)==key(r) and total(l): result=literal(x,0)
        elif op in ('&&','||'):
            if l.op=='bool': result=r
            elif r.op=='bool':
                if (op=='&&' and r.a[0]) or (op=='||' and not r.a[0]):result=l
                elif total(l): result=r
        elif op in CMP and l.typ in ('i','b') and key(l)==key(r) and total(l):
            result=literal(x,op in ('==','<=','>='))
        if result is not None:
            self.hit('eliminated_instructions');return result
        return node(x,op,l,r)
    def block(self,b,initial):
        env=dict(initial); cse={}; out=[]
        for s in b.a[0]:
            op,a=s.op,s.a
            if op in ('decl','set'):
                slot=a[0]; y=self.expr(a[-1],env)
                # Straight-line value numbering; writes invalidate values that
                # depend on the changed slot or were held by that slot.
                kval=key(y)
                if y.op not in (*LITS,'var') and total(y) and kval in cse:
                    self.hit('common_subexpressions')
                    y=node(y,'var',cse[kval][0])
                deps=reads(y)
                cse={k:v for k,v in cse.items() if slot!=v[0] and slot not in v[1]}
                if y.op not in (*LITS,'var') and total(y) and slot not in deps:
                    cse[key(y)]=(slot,deps)
                env.pop(slot,None)
                if y.op in LITS: env[slot]=y
                out.append(node(s,op,*a[:-1],y))
            elif op in ('return','print','callstmt'):
                # A call statement remains a call statement (the return value
                # may be ignored, but the call can print, trap or fail to return).
                if op=='callstmt':
                    call=a[0]
                    y=node(call,call.op,call.a[0],tuple(self.expr(t,env) for t in call.a[1]))
                else: y=self.expr(a[0],env)
                out.append(node(s,op,y))
            elif op=='block':
                inner,inner_env=self.block(s,env)
                for w in writes(s): env.pop(w,None)
                cse.clear();out.append(inner)
            elif op=='if':
                cond=self.expr(a[0],env)
                if cond.op=='bool':
                    chosen=a[1] if cond.a[0] else a[2]
                    body,_=self.block(chosen,env)
                    self.hit('removed_branches')
                    if body.a[0]: out.append(body)
                    for w in writes(chosen):env.pop(w,None)
                    cse.clear()
                else:
                    yes,ey=self.block(a[1],env);no,en=self.block(a[2],env)
                    out.append(node(s,op,cond,yes,no))
                    for w in writes(s): env.pop(w,None)
                    # Conservative join: preserve only previously-known facts
                    # or facts for slots known before entering both branches.
                    for v in initial:
                        if v in ey and v in en and key(ey[v])==key(en[v]): env[v]=ey[v]
                    cse.clear()
            elif op=='while':
                modified=writes(a[1]); inner={k:v for k,v in env.items() if k not in modified}
                cond=self.expr(a[0],inner)
                if cond.op=='bool' and not cond.a[0]:
                    self.hit('removed_branches');continue
                body,_=self.block(a[1],inner)
                out.append(node(s,op,cond,body))
                for w in modified: env.pop(w,None)
                cse.clear()
            else: raise ValueError('unknown optimizer statement '+op)
        return node(b,'block',tuple(out)),env

    def live(self,b,outlive):
        """Backward local dead-store elimination, conservative at back edges."""
        live=set(outlive); out=[]
        for s in reversed(b.a[0]):
            op,a=s.op,s.a
            if op in ('decl','set'):
                slot=a[0]; y=a[-1]
                if slot not in live and total(y):
                    self.hit('dead_stores');continue
                live.discard(slot);live.update(reads(y));out.append(s)
            elif op=='return':
                live=reads(a[0]);out.append(s)
            elif op in ('print','callstmt'):
                live.update(reads(a[0]));out.append(s)
            elif op=='block':
                child,live=self.live(s,live);out.append(child)
            elif op=='if':
                yes,ly=self.live(a[1],live);no,ln=self.live(a[2],live)
                live=ly|ln|reads(a[0]);out.append(node(s,'if',a[0],yes,no))
            elif op=='while':
                # All loop reads remain live across the back edge. This may
                # retain redundant stores, but cannot delete a loop-carried value.
                cross=live|reads(s)
                body,lb=self.live(a[1],cross)
                live=cross|lb;out.append(node(s,'while',a[0],body))
            else: raise ValueError('unknown optimizer statement '+op)
        return node(b,'block',tuple(reversed(out))),live
    def run(self,fs):
        out=[]
        for f in fs:
            if f.body.op=='block':
                b,_=self.block(f.body,{})
                b,_=self.live(b,set())
            else:b=self.expr(f.body,{})
            out.append(replace(f,body=b))
        return out

def optimize(fs,level,report=None):
    if level not in ('2','3','s'):return fs
    out=Optimizer(fs,level,report).run(fs)
    return RangeAnalysis(report if report is not None else {}).run(out) if level in ('2','3') else out

UNKNOWN=(INT_MIN,INT_MAX)
def join(a,b): return min(a[0],b[0]),max(a[1],b[1])
def contained(a,b):return b[0]<=a[0]<=a[1]<=b[1]
def checked(lo,hi):
    return (lo,hi) if INT_MIN<=lo<=hi<=INT_MAX else UNKNOWN

class RangeAnalysis:
    """Integer interval analysis with verified inductive modulo invariants.

    Never assume a loop invariant merely because it looks like one. Infer a
    candidate from the initial value and modulus, then prove every update
    keeps it within the interval; otherwise use the full i64 interval.
    """
    def __init__(self,report):self.report=report
    def expr(self,x,env,annotate=True):
        op,a=x.op,x.a
        subs=[self.expr(z,env,annotate) for z in children(x)]
        b=UNKNOWN
        if x.typ=='i':
            if op=='int':b=(a[0],a[0])
            elif op=='var':b=env.get(a[0],UNKNOWN)
            elif op=='cast' and a[1].typ=='b':b=(0,1)
            elif op=='neg':b=checked(-subs[0][1],-subs[0][0])
            elif op in ('+','-','*'):
                l,r=subs
                if op=='+':b=checked(l[0]+r[0],l[1]+r[1])
                elif op=='-':b=checked(l[0]-r[1],l[1]-r[0])
                else:
                    values=[l[i]*r[j] for i in (0,1) for j in (0,1)]
                    b=checked(min(values),max(values))
            elif op in ('/','%') and a[1].op=='int' and a[1].a[0]>0:
                d=a[1].a[0]; l=subs[0]
                if op=='/':b=(quot(l[0],d),quot(l[1],d))
                else:b=(0 if l[0]>=0 else max(l[0],-d+1),0 if l[1]<=0 else min(l[1],d-1))
            if annotate:self.record(x,b,subs)
        return b
    def record(self,x,b,subs):x._range=b
    def positive_guard(self,cond,env):
        env=dict(env)
        if cond.op in ('>','>=') and cond.a[0].op=='var' and cond.a[0].typ=='i' and cond.a[1].op=='int':
            slot=cond.a[0].a[0];lo,hi=env.get(slot,UNKNOWN)
            low=max(lo,cond.a[1].a[0]+(cond.op=='>'))
            if low<=hi:env[slot]=(low,hi)
        return env
    def loop_env(self,cond,body,env):
        changes=writes(body);base={k:v for k,v in env.items() if k not in changes}
        statements=body.a[0]
        if not all(s.op in ('set','decl','print','callstmt') for s in statements):return base
        cand={}
        for s in statements:
            if s.op!='set':continue
            slot,y=s.a
            if y.typ!='i' or y.op!='%' or y.a[1].op!='int' or y.a[1].a[0]<=0:continue
            if sum(1 for t in statements if t.op in ('decl','set') and t.a[0]==slot)!=1:continue
            d=y.a[1].a[0];b=(0,d-1)
            if slot in env and contained(env[slot],b):cand[slot]=b
        # Prove all candidates together; if any fail, drop them and restart.
        while cand:
            state=self.positive_guard(cond,{**base,**cand});bad=set()
            for s in statements:
                if s.op in ('decl','set'):
                    slot=s.a[0];y=s.a[-1]
                    val=self.expr(y,state,False)
                    if slot in cand and not contained(val,cand[slot]):bad.add(slot)
                    if y.typ=='i':state[slot]=val
                    else:state.pop(slot,None)
            if not bad:
                self.report['proven_loop_ranges']=self.report.get('proven_loop_ranges',0)+len(cand)
                break
            for k in bad:cand.pop(k,None)
        return {**base,**cand}
    def block(self,b,env):
        env=dict(env)
        for s in b.a[0]:
            op,a=s.op,s.a
            if op in ('decl','set'):
                r=self.expr(a[-1],env)
                if a[-1].typ=='i':env[a[0]]=r
                else:env.pop(a[0],None)
            elif op in ('return','print','callstmt'):self.expr(a[0],env)
            elif op=='block':
                inner=self.block(s,env)
                for k in list(env):env[k]=inner.get(k,UNKNOWN)
                # New locals are not visible outside this scope.
            elif op=='if':
                self.expr(a[0],env)
                y=self.block(a[1],self.positive_guard(a[0],env));n=self.block(a[2],env)
                for k in list(env):env[k]=join(y.get(k,UNKNOWN),n.get(k,UNKNOWN))
            elif op=='while':
                stable=self.loop_env(a[0],a[1],env)
                self.expr(a[0],stable)
                self.block(a[1],self.positive_guard(a[0],stable))
                for k in writes(a[1]):
                    if k in env:env[k]=stable.get(k,UNKNOWN)
        return env
    def run(self,fs):
        # Cloning every use avoids annotating a shared node with bounds that
        # were valid only at a different use site after substitution/inlining.
        def clone(x):
            def cv(v):
                if hasattr(v,'op'):return clone(v)
                if isinstance(v,tuple):return tuple(cv(q) for q in v)
                return v
            return node(x,x.op,*(cv(v) for v in x.a))
        result=[]
        for f in fs:
            b=clone(f.body);env={i:UNKNOWN for i,t in enumerate(f.args) if t=='i'}
            if b.op=='block':self.block(b,env)
            else:self.expr(b,env)
            result.append(replace(f,body=b))
        return result
