"""Allocation-free named-source vector values, lowered to ordinary d slots.

No new wire opcodes or runtime ABI. Scalar source/packed files remain
unchanged. Vector arguments flatten in declared order to scalar d lanes;
vector returns are not yet a supported ABI.
"""
from dataclasses import dataclass,replace
from copy import deepcopy

WIDTHS={'v2':2,'v3':3,'v4':4}
BUILTINS=frozenset((*WIDTHS,'dot','cross','length','normalize'))
CARD='v2/v3/v4(d lanes or one d splat), .x/.y/.z/.w; local value copies, vector + - * / (same width; scale * and vector/scalar /), dot/cross/length/normalize, scalar-return vector params flatten; no vector return.'
LEAF=('var','float','int','bool')


@dataclass
class Vector:
    lanes: tuple
    fresh: bool=False
    stable: bool=True


def args_type(args,ordinary):
    return tuple(args) if any(t in WIDTHS for t in args) else ordinary(args)


def signatures(fs):
    return {f.id:tuple(f.args) for f in fs}


def children(x):
    for a in x.a:
        if hasattr(a,'op'):yield a
        elif isinstance(a,tuple):
            yield from (v for v in a if hasattr(v,'op'))


def walk(x):
    yield x
    for c in children(x):yield from walk(c)


def needs(f,sigs):
    if any(t in WIDTHS for t in f.args) or f.ret in WIDTHS:return True
    return any(x.op in ('vector_builtin','vector_component','vector_set_component') or
               x.op=='decl' and x.a[1] in WIDTHS or
               x.op=='call' and any(t in WIDTHS for t in sigs.get(x.a[0],()))
               for x in walk(f.body))


def lower(fs,error,n,max_id):
    sigs=signatures(fs)
    return [Lower(f,sigs,error,n,max_id).run() if needs(f,sigs) else f for f in fs]


class Lower:
    def __init__(self,f,sigs,error,n,max_id):
        self.f,self.sigs,self.error,self.n,self.max_id=f,sigs,error,n,max_id
        self.oldargs=sigs[f.id]
        self.arg_slots={};self.env={};self.flatargs=[]
        for slot,t in enumerate(self.oldargs):
            start=len(self.flatargs)
            if t in WIDTHS:
                self.env[slot]=tuple(range(start,start+WIDTHS[t]))
                self.flatargs.extend('d'*WIDTHS[t])
            else:
                self.arg_slots[slot]=start;self.flatargs.append(t)
        self.delta=len(self.flatargs)-len(self.oldargs)
        used=[len(self.oldargs)-1,*f.managed,*[k for pair in f.rolling_loans for k in pair]]
        used.extend(x.a[0] for x in walk(f.body) if x.op in ('var','decl','set','vector_set_component'))
        self.next=max(used,default=-1)+self.delta+1
        self.generated=0
        self.dslots={i for i,t in enumerate(self.flatargs) if t=='d'}

    def fail(self,msg):raise self.error(f'@{self.f.id}: vector source: '+msg)

    def slot(self,s):
        if s in self.arg_slots:return self.arg_slots[s]
        if s<len(self.oldargs):self.fail('vector parameter used without its lanes')
        return s+self.delta

    def temp(self,ty,value,prefix):
        if self.next>self.max_id or self.generated>=65536:
            self.fail('scalarized vector slot budget exceeded')
        slot=self.next;self.next+=1;self.generated+=1
        prefix.append(self.n('decl',slot,ty,value))
        if ty=='d':self.dslots.add(slot)
        return self.n('var',slot)

    def scalar(self,value,where):
        if isinstance(value,Vector):self.fail(where+' needs a scalar, not a vector')
        return value

    def vector(self,value,where):
        if not isinstance(value,Vector):self.fail(where+' needs a vector value')
        return value

    def width(self,value,dims,where):
        value=self.vector(value,where)
        if len(value.lanes)!=dims:self.fail(where+f' requires v{dims}')
        return value

    def materialize(self,lanes,prefix):
        # Every nontrivial lane is evaluated once, typed d, in component
        # order. All returned lanes are distinct owned scalar locals.
        return Vector(tuple(self.temp('d',x,prefix) for x in lanes),True)

    def ordered(self,parts,env):
        # Expressions are evaluated left-to-right. A later vector prelude
        # must not overtake an earlier effectful/trapping scalar expression.
        prefix=[];values=[]
        for x in parts:
            p,v=self.expr(x,env)
            if isinstance(v,Vector) and not v.stable:
                v=self.materialize(v.lanes,p)
            if p:
                for j,old in enumerate(values):
                    if not isinstance(old,Vector) and old.op not in LEAF:
                        values[j]=self.temp('',old,prefix)
                prefix.extend(p)
            values.append(v)
        return prefix,values

    def factor(self,x,prefix):
        # A scalar local or literal is immutable throughout a pure lane
        # operation; all other expressions (including calls) are read once.
        return x if x.op in LEAF else self.temp('d',x,prefix)

    def dot(self,a,b):
        products=[self.n('*',deepcopy(x),deepcopy(y)) for x,y in zip(a.lanes,b.lanes)]
        v=products[0]
        for w in products[1:]:v=self.n('+',v,w)
        return v

    def builtin(self,name,args,env):
        if name in WIDTHS:
            if len(args) not in (1,WIDTHS[name]):self.fail(name+' requires one d splat or exactly '+str(WIDTHS[name])+' d lanes')
            prefix=[];lanes=[]
            for x in args:
                p,v=self.expr(x,env);prefix.extend(p);v=self.scalar(v,name+' lane')
                # Known d locals and floating literals need no temporary
                # until copied into a new vector local. Other lanes are
                # snapshotted immediately, both for typing and effects.
                lanes.append(v if v.op=='float' or v.op=='var' and v.a[0] in self.dslots
                             else self.temp('d',v,prefix))
            if len(lanes)==1:lanes*=WIDTHS[name]
            return prefix,Vector(tuple(lanes))
        want=2 if name in ('dot','cross') else 1
        if len(args)!=want:self.fail(name+f' requires {want} vector argument(s)')
        prefix,vs=self.ordered(args,env)
        a=self.vector(vs[0],name)
        if want==2:
            b=self.width(vs[1],len(a.lanes),name)
            if name=='dot':return prefix,self.dot(a,b)
            if len(a.lanes)!=3:self.fail('cross requires two v3 values')
            x,y,z=a.lanes;u,v,w=b.lanes
            mul=lambda l,r:self.n('*',deepcopy(l),deepcopy(r))
            sub=lambda l,r:self.n('-',l,r)
            return prefix,Vector((sub(mul(y,w),mul(z,v)),sub(mul(z,u),mul(x,w)),sub(mul(x,v),mul(y,u))),stable=False)
        size=self.n('sqrt',self.dot(a,a))
        if name=='length':return prefix,size
        size=self.temp('d',size,prefix)
        return prefix,Vector(tuple(self.n('/',deepcopy(lane),deepcopy(size)) for lane in a.lanes),stable=False)

    def expr(self,x,env):
        op,a=x.op,x.a
        if op=='var':
            return ([],Vector(tuple(self.n('var',s) for s in env[a[0]]))) if a[0] in env else ([],self.n('var',self.slot(a[0])))
        if op=='vector_builtin':return self.builtin(a[0],a[1],env)
        if op=='vector_component':
            p,v=self.expr(a[0],env);v=self.vector(v,'component access')
            lane='xyzw'.index(a[1])
            if lane>=len(v.lanes):self.fail(f'.{a[1]} is out of range for v{len(v.lanes)}')
            if not v.stable:v=self.materialize(v.lanes,p)
            return p,v.lanes[lane]
        if op=='neg':
            p,v=self.expr(a[0],env)
            if isinstance(v,Vector):
                if not v.stable:v=self.materialize(v.lanes,p)
                return p,Vector(tuple(self.n('neg',deepcopy(t)) for t in v.lanes),stable=False)
            return p,self.n(op,v)
        if op in ('+','-','*','/','%','<','<=','>','>=','==','!=','&&','||'):
            if op in ('&&','||'):
                p,l=self.expr(a[0],env);q,r=self.expr(a[1],env)
                l=self.scalar(l,'boolean condition');r=self.scalar(r,'boolean condition')
                if q:
                    flag=self.temp('b',l,p)
                    test=flag if op=='&&' else self.n('not',deepcopy(flag))
                    p.append(self.n('if',test,self.n('block',tuple(q+[self.n('set',flag.a[0],r)])),self.n('block',())))
                    return p,flag
                return p,self.n(op,l,r)
            p,vals=self.ordered(a,env);l,r=vals
            lv,rv=isinstance(l,Vector),isinstance(r,Vector)
            if not lv and not rv:return p,self.n(op,l,r)
            if lv and rv:
                if op not in ('+','-','*','/'):self.fail('unsupported vector operator '+op)
                self.width(r,len(l.lanes),'vector '+op)
                lanes=(self.n(op,deepcopy(v),deepcopy(w)) for v,w in zip(l.lanes,r.lanes))
            elif lv and op in ('*','/'):
                factor=self.factor(r,p)
                lanes=(self.n(op,deepcopy(v),deepcopy(factor)) for v in l.lanes)
            elif rv and op=='*':
                factor=self.factor(l,p)
                lanes=(self.n(op,deepcopy(factor),deepcopy(w)) for w in r.lanes)
            else:self.fail('unsupported vector/scalar operator '+op)
            return p,Vector(tuple(lanes),stable=False)
        if op in ('call','sys','import_call','record_new'):
            args=a[-1];p,vs=self.ordered(args,env)
            sig=self.sigs.get(a[0],()) if op=='call' else ()
            vector_sig=any(t in WIDTHS for t in sig)
            if vector_sig:
                if len(vs)!=len(sig):self.fail(f'call @{a[0]} has wrong vector signature arity')
                flat=[]
                for t,v in zip(sig,vs):
                    if t in WIDTHS:flat.extend(self.width(v,WIDTHS[t],f'call @{a[0]} argument').lanes)
                    else:flat.append(self.scalar(v,f'call @{a[0]} scalar argument'))
                vs=flat
            else:vs=[self.scalar(v,'ordinary call or record field') for v in vs]
            return p,self.n(op,*a[:-1],tuple(vs))
        # All other ordinary expression shapes have scalar/aggregate
        # operands. Transform them without changing their evaluation order.
        operands=[v for v in a if hasattr(v,'op')]
        if not operands:return [],x
        p,vs=self.ordered(operands,env);it=iter(vs)
        return p,self.n(op,*(self.scalar(next(it),op) if hasattr(v,'op') else v for v in a))

    def block(self,x,env):
        env=dict(env);out=[]
        for s in x.a[0]:out.extend(self.stmt(s,env))
        return self.n('block',tuple(out))

    def stmt(self,x,env):
        op,a=x.op,x.a
        if op=='decl':
            slot,ty,expr=a;p,v=self.expr(expr,env)
            if isinstance(v,Vector):
                if slot in self.f.managed:self.fail('vector values do not use using/ownership')
                if ty and ty not in WIDTHS:self.fail('vector initializer needs a vector declaration')
                if ty:self.width(v,WIDTHS[ty],ty+' declaration')
                if not v.fresh:v=self.materialize(v.lanes,p)
                env[slot]=tuple(lane.a[0] for lane in v.lanes)
                return p
            if ty in WIDTHS:self.fail(ty+' declaration needs a vector value')
            actual=self.slot(slot)
            if ty=='d' or not ty and (v.op=='float' or v.op=='cast' and v.a[0]=='d' or v.op=='var' and v.a[0] in self.dslots):
                self.dslots.add(actual)
            return p+[self.n('decl',actual,ty,v)]
        if op=='set':
            slot,expr=a;p,v=self.expr(expr,env)
            if slot not in env:return p+[self.n('set',self.slot(slot),self.scalar(v,'scalar assignment'))]
            v=self.width(v,len(env[slot]),'vector assignment')
            # All effectful operands have already been evaluated. Pure
            # lane arithmetic and local copies may sink directly into the
            # destination, but a lane reading an EARLIER destination must
            # use the old value. Snapshot the complete RHS in that case
            # (cross products and component permutations).
            earlier=set()
            for dest,lane in zip(env[slot],v.lanes):
                if any(x.op=='var' and x.a[0] in earlier for x in walk(lane)):
                    v=self.materialize(v.lanes,p);break
                earlier.add(dest)
            return p+[self.n('set',s,w) for s,w in zip(env[slot],v.lanes)]
        if op=='vector_set_component':
            slot,component,expr=a
            if slot not in env:self.fail('component assignment requires a vector local')
            lane='xyzw'.index(component)
            if lane>=len(env[slot]):self.fail('component assignment out of range')
            p,v=self.expr(expr,env)
            return p+[self.n('set',env[slot][lane],self.scalar(v,'component assignment'))]
        if op=='block':return [self.block(x,env)]
        if op=='if':
            p,v=self.expr(a[0],env)
            return p+[self.n('if',self.scalar(v,'condition'),self.block(a[1],env),self.block(a[2],env))]
        if op=='while':
            p,v=self.expr(a[0],env);v=self.scalar(v,'condition');body=self.block(a[1],env)
            if not p:return [self.n('while',v,body)]
            # Reevaluate a vector-bearing condition every iteration and
            # only on continuing paths. Separate lexical scopes own the
            # two identical sets of temporary declarations.
            out=[];flag=self.temp('b',self.n('bool',False),out)
            step=self.n('block',tuple(p+[self.n('set',flag.a[0],v)]))
            out.append(step)
            again=[] if returns(body) else [deepcopy(step)]
            out.append(self.n('while',flag,self.n('block',tuple([body,*again]))))
            return out
        if op=='element_set':
            p,vs=self.ordered(a,env)
            return p+[self.n(op,*(self.scalar(v,'array/record assignment') for v in vs))]
        if op in ('return','print','callstmt'):
            p,v=self.expr(a[0],env)
            return p+[self.n(op,self.scalar(v,op))]
        self.fail('unsupported statement '+op)

    def run(self):
        f=self.f
        if f.ret in WIDTHS:self.fail('vector returns are not supported; return a scalar or explicit record of lanes')
        if f.body.op=='foreign':self.fail('vector parameters are not supported in foreign ABI declarations')
        if f.body.op=='block':body=self.block(f.body,self.env)
        else:
            p,v=self.expr(f.body,self.env);v=self.scalar(v,'return')
            body=self.n('block',tuple(p+[self.n('return',v)])) if p else v
        args=tuple(self.flatargs) if any(len(t)!=1 or t in 'IBD' for t in self.flatargs) else ''.join(self.flatargs)
        return replace(f,args=args,body=body,vector_args=self.oldargs if self.delta else (),
                       managed=tuple(self.slot(s) for s in f.managed),
                       rolling_loans=tuple(tuple(self.slot(s) for s in p) for p in f.rolling_loans),
                       shortcuts=tuple(sorted(set(f.shortcuts)|{'vectors'})))


def returns(x):
    if x.op=='return':return True
    if x.op=='block':return any(returns(s) for s in x.a[0])
    return x.op=='if' and returns(x.a[1]) and returns(x.a[2])
