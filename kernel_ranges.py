"""Conservative proofs for x23 FP workers and bounded Vulkan loops.

Int intervals widen to the full signed i64 range on possible wrapping. Float
intervals have integer endpoints on a power-of-two lattice. Require each float
operation to be exact and normal (or zero) even at Vulkan's single-precision
minimum accuracy; the actual scalar type and emitted instructions remain f64.
"""
from dataclasses import dataclass
import math

MIN,MAX=-(1<<63),(1<<63)-1
FULL=(MIN,MAX)
BOOL=(0,1)
MAX_TRIPS=256
FUEL=100_000

def ir(lo,hi):
    return (lo,hi) if MIN<=lo<=hi<=MAX else FULL

def quot(x,d):
    return x//d if x>=0 else -((-x)//d)

def mulbounds(l,h,m,n):
    a=l*m,l*n,h*m,h*n
    return min(a),max(a)

@dataclass(frozen=True)
class Dy:
    lo:int
    hi:int
    q:int # endpoints in units of 2**q; intervening values lie on this lattice

def normalize(lo,hi,q):
    if lo==hi:
        if lo==0:return Dy(0,0,0)
        z=(abs(lo)&-abs(lo)).bit_length()-1
        return Dy(lo>>z,hi>>z,q+z)
    return Dy(lo,hi,q)

def align(a,b):
    if a.lo==a.hi==0:q=b.q
    elif b.lo==b.hi==0:q=a.q
    else:q=min(a.q,b.q)
    def scale(v):
        return (0,0) if v.lo==v.hi==0 else (v.lo<<(v.q-q),v.hi<<(v.q-q))
    return (*scale(a),*scale(b),q)

def mjoin(a,b):
    if isinstance(a,Dy):
        l,h,m,n,q=align(a,b)
        return normalize(min(l,m),max(h,n),q)
    return min(a[0],b[0]),max(a[1],b[1])

def pow2(v):
    m,e=math.frexp(v)
    return e-1 if v>0 and m==0.5 else None

class Proof:
    def __init__(self,byid,walk,error):
        self.byid=byid;self.walk=walk;self.error=error;self.fuel=FUEL;self.depth=0
    def fail(self,s):
        raise self.error('x23 bounded kernel: '+s)
    def tick(self):
        self.fuel-=1
        if self.fuel<0:self.fail('expanded verification/work budget exceeded')
    def checked(self,v):
        # 24 significand bits is deliberate, not an f32 lowering. This avoids
        # relying on a driver's rounding, denormal mode, or extra precision.
        bits=max(abs(v.lo),abs(v.hi)).bit_length()
        if bits and (bits>24 or v.q < -126 or v.q+bits-1>127):
            self.fail('floating-point expression is not proved exact, finite and non-subnormal in the portable range')
        return v
    def expr(self,x,env):
        self.tick();op,a=x.op,x.a
        if op in ('int','bool'):return (int(a[0]),int(a[0]))
        if op=='float':
            p,d=a[0].as_integer_ratio()
            return self.checked(normalize(p,p,1-d.bit_length()))
        if op=='var':
            v=env[a[0]]
            return self.checked(v) if isinstance(v,Dy) else v
        if op=='call':return self.function(a[0],[self.expr(v,env) for v in a[1]])
        if op=='cast':
            t,y=a;v=self.expr(y,env)
            if t==y.typ:return v
            if t=='b':return BOOL
            if t=='d':return self.checked(normalize(*v,0))
            if t=='i' and isinstance(v,Dy):
                def trunc(n):return n<<v.q if v.q>=0 else quot(n,1<<(-v.q))
                lo,hi=trunc(v.lo),trunc(v.hi)
                # Native dtoi checks BEFORE truncation. A value below MIN must
                # not pass just because it would truncate to MIN.
                if v.q<0:
                    valid=(MIN<<(-v.q))<=v.lo and v.hi<((MAX+1)<<(-v.q))
                else:valid=MIN<=lo and hi<=MAX
                if not valid:self.fail('float-to-integer cast is not proved inside signed i64 range')
                return lo,hi
            return v
        if op=='sqrt':self.fail('floating-point sqrt is outside the exact subset')
        if op=='not':self.expr(a[0],env);return BOOL
        if op=='neg':
            v=self.expr(a[0],env)
            if isinstance(v,Dy):return self.checked(normalize(-v.hi,-v.lo,v.q))
            return ir(-v[1],-v[0])
        v=self.expr(a[0],env);w=self.expr(a[1],env)
        if op in ('<','<=','>','>=','==','!=','&&','||'):return BOOL
        if isinstance(v,Dy):
            if op in ('+','-'):
                l,h,m,n,q=align(v,w)
                return self.checked(normalize(l+m,h+n,q) if op=='+' else normalize(l-n,h-m,q))
            if op=='*':
                lo,hi=mulbounds(v.lo,v.hi,w.lo,w.hi)
                if a[0].op==a[1].op=='var' and a[0].a==a[1].a:lo=max(0,lo)
                return self.checked(normalize(lo,hi,v.q+w.q))
            if op=='/':
                exponent=pow2(a[1].a[0]) if a[1].op=='float' else None
                if exponent is None or abs(exponent)>126:
                    self.fail('floating-point division needs a positive literal power of two with a normal reciprocal')
                return self.checked(normalize(v.lo,v.hi,v.q-exponent))
        else:
            l,h=v;m,n=w
            if op=='+':return ir(l+m,h+n)
            if op=='-':return ir(l-n,h-m)
            if op=='*':return ir(*mulbounds(l,h,m,n))
            if op in ('/','%'):
                if a[1].op!='int' or m!=n or m<=0:self.fail('integer division needs a positive literal divisor')
                if op=='/':return quot(l,m),quot(h,m)
                if l==h:return (l-quot(l,m)*m,)*2
                return max(l,1-m) if l<0 else 0,min(h,m-1) if h>0 else 0
        self.fail('unsupported expression '+op)
    def trip(self,node,prev):
        guard,body=node.a
        if guard.op=='<' and guard.a[0].op=='var' and guard.a[1].op=='int' and prev is not None and prev.op=='decl':
            slot=guard.a[0].a[0];init=prev.a[-1];code=body.a[0]
            if prev.a[0]==slot and init.op=='int' and code:
                start=init.a[0];end=guard.a[1].a[0];step=code[-1]
                if (0<=start<=end<=MAX and end-start<=MAX_TRIPS and step.op=='set' and step.a[0]==slot
                    and step.a[1].op=='+' and step.a[1].a[0].op=='var' and step.a[1].a[0].a[0]==slot
                    and step.a[1].a[1].op=='int' and step.a[1].a[1].a[0]==1
                    and not any(x.op=='set' and x.a[0]==slot for s in code[:-1] for x in self.walk(s))):
                    return slot,start,end
        self.fail(f'loops require a fresh nonnegative literal counter, < literal, at most {MAX_TRIPS} trips and a single final +1 update')
    def branch(self,env,cond,taken):
        # Tighten a signed comparison with zero without assuming either branch
        # is reachable. Still check both for effects and unsupported operations.
        if cond.op not in ('>','>=','<','<='):return env
        lhs,rhs=cond.a
        if lhs.op!='var' or rhs.op not in ('float','int') or rhs.a[0]!=0:return env
        slot=lhs.a[0];v=env[slot];floating=isinstance(v,Dy)
        lo,hi=(v.lo,v.hi) if floating else v
        cmp=cond.op if taken else {'>':'<=','>=':'<','<':'>=','<=':'>'}[cond.op]
        if cmp in ('>','>='):lo=max(lo,1 if cmp=='>' else 0)
        else:hi=min(hi,-1 if cmp=='<' else 0)
        if lo>hi:return env
        return {**env,slot:normalize(lo,hi,v.q) if floating else (lo,hi)}
    def block(self,x,outer,returns):
        env=outer.copy();prev=None
        for s in x.a[0]:
            self.tick();op,a=s.op,s.a
            if op in ('decl','set'):env[a[0]]=self.expr(a[-1],env)
            elif op=='return':returns.append(self.expr(a[0],env))
            elif op=='callstmt':self.expr(a[0],env)
            elif op=='block':env.update(self.block(s,env,returns))
            elif op=='if':
                self.expr(a[0],env)
                yes=self.block(a[1],self.branch(env,a[0],True),returns)
                no=self.block(a[2],self.branch(env,a[0],False),returns)
                env.update({k:mjoin(yes[k],no[k]) for k in env})
            elif op=='while':
                slot,start,end=self.trip(s,prev)
                if start==end:
                    # Check syntax and effects even in dead bodies. Its state
                    # cannot flow into the code after the zero-trip loop.
                    self.block(a[1],env,[])
                for j in range(start,end):
                    env[slot]=(j,j);env.update(self.block(a[1],env,returns))
                env[slot]=(end,end)
            else:self.fail('unsupported statement '+op)
            prev=s
        return {k:env[k] for k in outer}
    def function(self,fid,args):
        self.tick();self.depth+=1
        if self.depth>32:self.fail('call depth exceeds 32')
        f=self.byid[fid];env=dict(enumerate(args))
        if f.body.op=='block':
            values=[];self.block(f.body,env,values)
            if not values:self.fail('function has no possible return value')
            result=values[0]
            for v in values[1:]:result=mjoin(result,v)
        else:result=self.expr(f.body,env)
        self.depth-=1
        return result

def prove_x23(byid,kernel,walk,error):
    # The native runtime and Vulkan host both enforce these bounds; never
    # infer them from the benchmark's input file or particular seed.
    try:Proof(byid,walk,error).function(kernel,[(0,(1<<24)-1),(0,(1<<32)-1),FULL])
    except RecursionError:raise error('x23 bounded kernel: expression/call nesting budget exceeded') from None
