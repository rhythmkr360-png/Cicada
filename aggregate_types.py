"""First-class, explicitly released scalar array and flat-record references.

The frontend retains distinct types all the way through checking and packing.
After checking, erase references to ordinary checked buffer handles and use
small deterministic scalar helpers. No change to the existing runtime ABI.
"""
from dataclasses import replace
from buffer_runtime import MAX_BUFFER

SCALAR='ibd'
ARRAY='IBD'
MAX_FIELDS=64
OPS=frozenset(('array_new','record_new','element','element_set','length','release'))
def scalar(t):
    return isinstance(t,str) and len(t)==1 and t in SCALAR
def array(t):
    return isinstance(t,str) and len(t)==1 and t in ARRAY
def record(t):
    return (isinstance(t,str) and t.startswith('r(') and t.endswith(')')
            and 1<=len(t)-3<=MAX_FIELDS and all(scalar(v) for v in t[2:-1]))
def aggregate(t):
    return array(t) or record(t)
def valid(t):
    return scalar(t) or aggregate(t)
def args_type(args):
    return tuple(args) if any(aggregate(t) for t in args) else ''.join(args)
def erase(t):
    return 'i' if aggregate(t) else t
def walk(x):
    yield x
    for a in x.a:
        if hasattr(a,'op'):yield from walk(a)
        elif isinstance(a,tuple):
            for b in a:
                if hasattr(b,'op'):yield from walk(b)
def present(fs):
    return any(getattr(f,'managed',()) or aggregate(f.ret) or any(aggregate(v) for v in f.args) or
               any(z.op in OPS or aggregate(z.typ) for z in walk(f.body)) for f in fs)

def runtime_ops(x):
    """Conservative physical runtime dependency list for index/inspect."""
    if x.op=='array_new':return {0}
    if x.op=='record_new':
        fields=x.a[0][2:-1]
        return {0}|({8} if any(t!='d' for t in fields) else set())|({17} if 'd' in fields else set())
    if x.op=='element':return {16 if x.typ=='d' else 7}
    if x.op=='element_set':return {17 if x.a[-1].typ=='d' else 8}
    if x.op=='length':return {1}
    if x.op=='release':return {4}
    return set()

def lower(fs,check):
    """Lower a checked typed program; leave legacy modules exactly untouched."""
    if not present(fs):return fs
    check(fs).check('checked' if any(f.requires_checked for f in fs) else 'manual')  # recheck source before erasure
    Node=type(fs[0].body);Fn=type(fs[0]);used={f.id for f in fs}
    helpers={};out=[];nextid=(1<<31)-1
    def n(op,*a):return Node(op,tuple(a))
    def var(i):return n('var',i)
    def lit(i):return n('int',i)
    def sys(k,*a):return n('sys',k,tuple(a))
    def cast(t,v):return n('cast',t,v)
    def block(*a):return n('block',tuple(a))
    def ret(x):return n('return',x)
    def stmt(x):return n('callstmt',x)
    def helper(key,args,result,body):
        nonlocal nextid
        if key in helpers:return helpers[key]
        while nextid in used:nextid-=1
        fid=nextid;nextid-=1;helpers[key]=fid;used.add(fid)
        out.append(Fn(fid,args,result,body));return fid
    def invoke(fid,*vs):return n('call',fid,tuple(vs))
    def get(t,h,offset):
        v=sys(16 if t=='d' else 7,h,offset)
        return cast('b',v) if t=='b' else v
    def put(t,h,offset,v):
        return sys(17 if t=='d' else 8,h,offset,cast('i',v) if t=='b' else v)
    def index_guard(bad):
        # Check before multiplying by 8 so huge i64 inputs cannot wrap into
        # an apparently valid byte offset. Existing checked runtime traps.
        return n('if',n('||',n('<',var(1),lit(0)),n('>=',var(1),lit(MAX_BUFFER//8))),block(ret(bad)),block())
    def array_alloc():
        body=block(n('if',n('||',n('<',var(0),lit(0)),n('>',var(0),lit(MAX_BUFFER//8))),block(ret(sys(0,lit(-1)))),block()),ret(sys(0,n('*',var(0),lit(8)))))
        return helper(('alloc',),'i','i',body)
    def record_alloc(t):
        fields=t[2:-1];h=var(len(fields))
        body=block(n('decl',len(fields),'i',sys(0,lit(8*len(fields)))),
                   *(stmt(put(ty,h,lit(i*8),var(i))) for i,ty in enumerate(fields)),ret(h))
        return helper(('record',t),fields,'i',body)
    def array_get(t):
        body=block(index_guard(get(t,var(0),lit(-1))),ret(get(t,var(0),n('*',var(1),lit(8)))))
        return helper(('get',t),'ii',t,body)
    def array_put(t):
        body=block(index_guard(put(t,var(0),lit(-1),var(2))),ret(put(t,var(0),n('*',var(1),lit(8)),var(2))))
        return helper(('put',t),'ii'+t,'i',body)
    def transform(x):
        op,a=x.op,x.a
        if op=='array_new':return invoke(array_alloc(),transform(a[1]))
        if op=='record_new':return invoke(record_alloc(a[0]),*(transform(v) for v in a[1]))
        if op=='element':
            h,j=a;v=transform(h)
            if record(h.typ):return get(x.typ,v,lit(j.a[0]*8))
            return invoke(array_get(x.typ),v,transform(j))
        if op=='element_set':
            h,j,value=a;t=value.typ
            if record(h.typ):return stmt(put(t,transform(h),lit(j.a[0]*8),transform(value)))
            return stmt(invoke(array_put(t),transform(h),transform(j),transform(value)))
        if op=='length':return n('/',sys(1,transform(a[0])),lit(8))
        if op=='release':return sys(4,transform(a[0]))
        def cv(v):
            if hasattr(v,'op'):return transform(v)
            if isinstance(v,tuple):return tuple(cv(k) for k in v)
            return v
        if op=='decl':return n(op,a[0],erase(a[1]),transform(a[2]))
        return n(op,*(cv(k) for k in a))
    transformed=[replace(f,args=''.join(map(erase,f.args)),ret=erase(f.ret),body=transform(f.body),
                         managed=(),rolling_loans=()) for f in fs]
    result=transformed+out;check(result).check()
    return result
