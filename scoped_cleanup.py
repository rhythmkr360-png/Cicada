"""Contextual lexical owners in the readable frontend; no wire/runtime opcodes."""
from __future__ import annotations
import declarative

CARD='using name:=owned; auto-releases at scope/return; direct ^name transfers. No rebind/manual release/other move. Checked only.'


def form_at(p):
    return (p.named_mode and p.peek()=='using' and p.i+2<len(p.ts)
            and p.ts[p.i+1].val.isidentifier() and p.ts[p.i+2].val==':')


def begin(p):
    p.cleanup_scopes=[]
    p.managed_slots=set()


def active(p):
    return [slot for scope in p.cleanup_scopes for slot in scope]


def release(n,slot):
    return n('callstmt',n('release',n('var',slot)))


def drops(n,slots,except_slot=None):
    return [release(n,slot) for slot in reversed(slots) if slot!=except_slot]


def end_scope(p,n,stmts):
    """The parser leaves actual unreachable source for Checker to reject.

    Only omit the generated fallthrough releases on definite-return paths;
    those have already been inserted at each syntactic return.
    """
    if p.cleanup_scopes[-1] and not any(p.returns(x) for x in stmts):
        stmts.extend(drops(n,p.cleanup_scopes[-1]))


def declaration(p,n):
    p.need('using');name=p.name();p.need(':')
    ty='' if p.peek()=='=' else p.typ()
    p.need('=')
    if declarative.form_at(p,declarative.VALUES):
        stmts,slot=declarative.value(p,n,ty)
        p.attach_name(name,slot)
    else:
        val=p.expr();slot=p.bind_name(name)
        stmts=[n('decl',slot,ty,val)]
    p.need(';')
    p.cleanup_scopes[-1].append(slot);p.managed_slots.add(slot)
    return tuple(stmts)


def returning(p,n,value,earlier=()):
    """Evaluate once before release. Direct managed-owner return transfers.

    The existing checked ownership analysis verifies each generated release,
    all aliases/moves and the owned result at every exit. No other move out
    of a managed local is accepted (it would leave a generated release dead).
    """
    slots=active(p)
    if not slots:
        return tuple(earlier)+(n('return',value),) if earlier else n('return',value)
    except_slot=value.a[0] if value.op=='var' and value.a[0] in slots else None
    tmp=p.fresh_slot()
    return tuple(earlier)+(n('decl',tmp,p.return_type,value),*drops(n,slots,except_slot),n('return',n('var',tmp)))
