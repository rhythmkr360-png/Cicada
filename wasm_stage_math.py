"""Lazy, exact trig tables for small proof-backed loop indices.

Recognize the checked AST shape of a bounded counted loop (including packed
input). No source spellings are trusted. Each admitted call's *entire* input
depends only on this iteration's index and literals, through immutable
lexically visible locals and nontrapping operations. All other sites retain
the original call. No transcendental function is evaluated by the compiler.
"""
from collections import Counter
from dataclasses import dataclass
from itertools import islice
import niral as nr

# Batch v1 uses [0, 16 + 768 * 80). Reserve only its empty tail even when
# compiling a scalar stage: at most 4080 bytes of tables in one private page.
START = 16 + 768 * 80
END = 65536
MAX_TRIPS = 256
MAX_NODES = 512
MAX_SITES = 16

@dataclass(frozen=True)
class Site:
    index: int
    flags: int
    values: int
    trips: int

def counted(block):
    if block.op != 'block' or len(block.a[0]) != 3:
        return None
    start, limit, loop = block.a[0]
    if (start.op,limit.op,loop.op) != ('decl','decl','while'):
        return None
    ctr, lim = start.a[0], limit.a[0]
    const = limit.a[-1]
    if (ctr == lim or start.typ != 'i' or limit.typ != 'i'
            or start.a[-1].op != 'int' or start.a[-1].a != (0,)
            or const.op != 'int' or not 2 <= const.a[0] <= MAX_TRIPS):
        return None
    cond, body = loop.a
    def var(x,slot): return x.op == 'var' and x.a == (slot,)
    if cond.op != '<' or not var(cond.a[0],ctr) or not var(cond.a[1],lim) or len(body.a[0]) != 3:
        return None
    copy, inc, user = body.a[0]
    if copy.op != 'decl' or inc.op != 'set' or user.op != 'block':
        return None
    j = copy.a[0]
    if j in (ctr,lim) or not var(copy.a[-1],ctr) or inc.a[0] != ctr:
        return None
    plus = inc.a[1]
    if plus.op != '+' or not var(plus.a[0],ctr) or plus.a[1].op != 'int' or plus.a[1].a != (1,):
        return None
    nodes = list(islice(nr.walk(user), MAX_NODES+1))
    if len(nodes) > MAX_NODES or any(x.op == 'while' for x in nodes):
        return None
    writes = {x.a[0] for x in nodes if x.op == 'set'}
    decls = Counter(x.a[0] for x in nodes if x.op == 'decl')
    if {ctr,lim,j} & (writes | decls.keys()):
        return None
    return const.a[0],j,user,writes,decls

def candidates(info,pure):
    n,j,user,writes,decls = info
    sites = []
    # Dependency lattice: None = unknown/effectful, 0 = closed constant,
    # 1 = depends on j. Never treat another scalar/call/trapping cast as j.
    def expr(x,env):
        op,a=x.op,x.a
        if op in ('int','float','bool'): return 0
        if op == 'var': return env.get(a[0])
        if op == 'call':
            deps = [expr(arg,env) for arg in a[1]]
            if a[0] in pure and all(d is not None for d in deps) and any(deps):
                sites.append(x)
            return None
        if op == 'cast':
            d = expr(a[1],env)
            return d if a[1].typ == a[0] or a[0] == 'd' and a[1].typ in ('i','b') else None
        if op in ('neg','sqrt'): return expr(a[0],env)
        if op == 'not': expr(a[0],env); return None
        if op in nr.BIN:
            d,e = (expr(q,env) for q in a)
            if d is not None and e is not None and (op in ('+','-','*') or op == '/' and x.typ == 'd'):
                return d|e
        return None
    def visit(b,outer):
        env=dict(outer)
        for stmt in b.a[0]:
            op,a=stmt.op,stmt.a
            if op == 'decl':
                d=expr(a[-1],env)
                env[a[0]] = d if a[0] not in writes and decls[a[0]] == 1 else None
            elif op == 'set': expr(a[1],env); env[a[0]]=None
            elif op in ('callstmt','print','return'): expr(a[0],env)
            elif op == 'if':
                expr(a[0],env); visit(a[1],env); visit(a[2],env)
            elif op == 'block': visit(stmt,env)
    visit(user,{j:1})
    return sites

def plan(functions,foreign):
    pure={fid for fid,(lib,symbol) in foreign.items() if lib=='cicada.browser' and symbol in ('sin','cos','atan2')}
    out={}; cursor=START
    if pure:
        for f in functions:
            for block in nr.walk(f.body):
                info=counted(block)
                if not info: continue
                n,j,*_=info
                for call in candidates(info,pure):
                    if len(out)>=MAX_SITES: return out
                    values=(cursor+n+7)&~7
                    end=values+n*8
                    if end>END: break
                    out[id(call)]=Site(j,cursor,values,n);cursor=end
    return out
