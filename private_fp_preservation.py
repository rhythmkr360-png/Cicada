"""Closed-world native private ABI proof for callee high-XMM saves.

For each prepared function we know the exact local high-XMM allocation
(a prefix of XMM8..15). A direct caller's allocated registers and every
possible ancestor's registers may be live at entry, even when an
intervening function owns none. Propagate their union along the complete
direct call graph, including cycles, to a monotone fixed point.
"""
from collections import deque
from optimizer import walk

HIGH_COUNT=8
HIGH_BASE=8
# Safe runtime accesses use only GPRs; their trap paths never return.
DIRECT_GPR_ONLY=frozenset((1,2,3,7,8,10,16,17))
KNOWN=frozenset(("block","return","decl","set","print","callstmt","if","while","var","int","float","bool",
                 "sys","bytes","call","inline","cast","neg","not","sqrt","+","-","*","/","%",
                 "==","!=","<","<=",">",">=","&&","||","induction_lut"))


def direct_external(f):
    """Unknown future operations conservatively may clobber high XMMs."""
    return any(x.op not in KNOWN or x.op in ('print','bytes')
               or x.op=='sys' and x.a[0] not in DIRECT_GPR_ONLY
               for x in walk(f.body))


def analyze(prepared,*,node_budget=250000,function_budget=4096):
    """prepared maps fid to (fully prepared Function, allocated high count).

    Return map fid -> tuple of high register indices to save at entry.
    Retain all existing allocated saves and protect unallocated
    ancestor values against direct external calls. Returns
    None if any future/unsupported node, indirect call or resource bound
    makes the proof uncertain. Caller must already exclude foreign
    declarations, threaded dispatch and non-private/Windows ABI targets.
    """
    if len(prepared)>function_budget:return None
    own={};graph={};external={}
    for fid,(f,count) in prepared.items():
        if not 0<=count<=HIGH_COUNT or f.body.op=="foreign":return None
        own[fid]=(1<<count)-1
        calls=set();clobber=False
        for x in walk(f.body):
            node_budget-=1
            if node_budget<0 or x.op not in KNOWN:return None
            if x.op=="call":
                target=x.a[0]
                if target not in prepared:return None
                calls.add(target)
            elif x.op=="sys":
                if x.a[0] in (21,22,23):return None
                clobber|=x.a[0] not in DIRECT_GPR_ONLY
            elif x.op in ("print","bytes"):clobber=True
        graph[fid]=calls;external[fid]=clobber
    # Every entry root (including the generated C main wrapper) begins
    # without private live high regs. Starting all nodes lets even closed
    # recursive SCCs conservatively acquire their own ancestors' masks.
    ancestors={fid:0 for fid in prepared}
    queue=deque(prepared);pending=set(prepared)
    while queue:
        fid=queue.popleft();pending.remove(fid)
        mask=ancestors[fid]|own[fid]
        for callee in graph[fid]:
            merged=ancestors[callee]|mask
            if merged!=ancestors[callee]:
                ancestors[callee]=merged
                if callee not in pending:
                    queue.append(callee);pending.add(callee)
    result={}
    for fid,mask in ancestors.items():
        # A nonreturning failed bounds check requires no preservation.
        # A normal libc/OS call, however, may clobber *any* high XMM —
        # including one this function doesn't allocate. Snapshot those
        # incoming ancestor values at function entry as well. Existing
        # per-site saves continue to protect the function's own locals.
        keep=own[fid] | (mask if external[fid] else 0)
        result[fid]=tuple(HIGH_BASE+i for i in range(HIGH_COUNT) if keep&(1<<i))
    return result
