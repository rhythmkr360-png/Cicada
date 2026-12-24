"""Safety checks for Niral's synchronous scalar-to-buffer parallel map."""
MAX_WORKERS = 64
PAR_MAP = 21
PAR_INPUT = 22
PAR_U32 = 23
INPUT_MAPS = frozenset((PAR_INPUT,PAR_U32))
# Fail closed if the language acquires a new operation with unknown effects.
SCALAR_OPS = frozenset(("int","bool","var","call","cast","neg","not","+","-","*",
                        "/","%","==","!=","<","<=",">",">=","&&","||","decl",
                        "set","return","if","while","block","callstmt"))

def is_map(x):
    return x.op == 'sys' and x.a[0] in (PAR_MAP,PAR_INPUT,PAR_U32)

def callee_id(x):
    """Ordinary and parallel-call dependency edges in a checked tree."""
    if x.op == 'call':
        return x.a[0]
    if is_map(x) and x.a[1] and x.a[1][0].op == 'int':
        return x.a[1][0].a[0]
    return None

def validate_jobs(fs, walk, error):
    byid = {f.id:f for f in fs}
    kernels = {}
    for f in fs:
        for x in walk(f.body):
            if not is_map(x):
                continue
            op,args = x.a
            arity=2 if op==PAR_MAP else 3
            if len(args)!=arity+3 or args[0].op!='int':
                raise error(f'x{op} kernel must be a literal function ID')
            fid = args[0].a[0]; k = byid.get(fid)
            if k is None or k.test or fid == 0 or tuple(k.args) != ('i',)*arity or k.ret != 'i':
                raise error(f'x{op} kernel @{fid} must be a callable ({"i"*arity})i function')
            # If shared with x21/x22, their stricter integer contract wins.
            kernels[fid]=min(kernels.get(fid,op),op)
    if not kernels:
        return set()
    # Verify the ORIGINAL typed AST, before any constant-folding removes
    # unreachable effects. Helpers are checked transitively; no call stack
    # may reach an allocator, buffer, I/O, nested map, recursion, or trap.
    # Integer division by a positive literal cannot trap on zero or MIN/-1.
    done={}; active=set(); active_data={}
    for k,op in sorted(kernels.items()):
        fp_allowed=op==PAR_U32
        stack=[(k,False)]
        while stack:
            fid,leaving=stack.pop();key=(fid,fp_allowed)
            if leaving:
                local,calls=active_data.pop(key)
                active.remove(key);done[key]=local or any(done[(c,fp_allowed)] for c in calls)
                continue
            if key in done:continue
            if key in active:
                raise error(f'x{op} kernel @{k}: recursive worker call through @{fid}')
            f=byid[fid];local=f.ret=='d' or 'd' in f.args;callees=set()
            if f.ret not in ('i','b','d') or any(t not in ('i','b','d') for t in f.args):
                raise error(f'x{op} kernel @{k}: aggregate reference in @{fid}')
            if local and not fp_allowed:
                raise error(f'x{op} kernel @{k}: @{fid} must use only integer/boolean values')
            for n in walk(f.body):
                if n.typ not in ('','i','b','d'):
                    raise error(f'x{op} kernel @{k}: aggregate reference in @{fid}')
                floating=n.typ=='d' or n.op in ('float','sqrt') or n.op=='cast' and n.a[0]=='d'
                if floating:
                    local=True
                    if not fp_allowed:raise error(f'x{op} kernel @{k}: floating-point workers are not supported')
                if n.op not in SCALAR_OPS and n.op not in ('float','sqrt'):
                    raise error(f'x{op} kernel @{k}: effect in @{fid}: {n.op}')
                if n.op in ('/','%') and n.typ!='d' and (n.a[1].op!='int' or n.a[1].a[0]<=0):
                    raise error(f'x{op} kernel @{k}: @{fid} division needs a positive literal divisor')
                if n.op=='call':callees.add(n.a[0])
            active.add(key);active_data[key]=(local,callees);stack.append((fid,True))
            stack.extend((callee,False) for callee in sorted(callees,reverse=True))
        if done[(k,fp_allowed)]:
            from kernel_ranges import prove_x23
            prove_x23(byid,k,walk,error)
    return set(kernels)
