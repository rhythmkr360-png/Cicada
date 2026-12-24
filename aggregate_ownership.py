"""Opt-in, whole-program linear ownership for Niral's flat typed aggregates.

Runs after ordinary type checking and before erasure. No code generation, wire
tags or runtime changes. A checked function owns its locals, borrows aggregate
inputs for the call and transfers an owned result. No stored/escaping loans.
"""
from collections import defaultdict, deque
import aggregate_types as agg


def _writer_params(fs):
    """Least fixed point, including recursive call cycles, in graph-linear time."""
    writes = set()
    dependents = defaultdict(set)
    for f in fs:
        params = {i for i, t in enumerate(f.args) if agg.aggregate(t)}
        for x in agg.walk(f.body):
            if x.op == 'element_set':
                slot = x.a[0].a[0]  # the type checker requires a variable
                if slot in params:
                    writes.add((f.id, slot))
            elif x.op == 'call':
                dest, args = x.a
                for i, v in enumerate(args):
                    if v.op == 'var' and v.a[0] in params:
                        dependents[dest, i].add((f.id, v.a[0]))
    todo = deque(writes)
    while todo:
        for parent in dependents.get(todo.popleft(), ()):
            if parent not in writes:
                writes.add(parent)
                todo.append(parent)
    return writes


def check(fs, error):
    """Check fully type-annotated, linked Fn nodes; raise the frontend error."""
    fs = tuple(fs)
    writers = _writer_params(fs)
    for f in fs:
        _Function(f, writers, error).run()


class _Function:
    def __init__(self, f, writers, error):
        self.f = f
        self.writers = writers
        self.error = error
        self.rolling=dict(f.rolling_loans)
        self.frozen=[]

    def fail(self, msg):
        f = self.f
        raise self.error(f'{"&" if f.test else "@"}{f.id}: ownership: {msg}')

    def place(self, x, state):
        if x.op != 'var':
            self.fail('a borrow requires a named array or record; bind the owned result to a slot first')
        slot = x.a[0]
        if state[slot] == 'dead':
            self.fail(f'${slot} was moved or released; reinitialize it before use')
        return slot

    def take(self, x, state):
        """Consume an owned expression. Fresh results are born directly at their destination."""
        if x.op == 'var':
            slot = self.place(x, state)
            if state[slot] == 'loan':
                self.fail(f'cannot move, return or release borrowed parameter ${slot}')
            state[slot] = 'dead'
        elif x.op == 'array_new':
            self.scalar(x.a[1], state)
        elif x.op == 'record_new':
            for v in x.a[1]:
                self.scalar(v, state)
        elif x.op == 'call':
            self.call(x, state)
        else:
            self.fail(f'cannot establish an owner for {x.op}')

    def call(self, x, state):
        callee, args = x.a
        # No scalar expression may move or drop an owner. Scalar argument
        # evaluation completes before the call; loans last for its invocation.
        seen = {}
        for i, v in enumerate(args):
            if not agg.aggregate(v.typ):
                self.scalar(v, state)
                continue
            slot = self.place(v, state)
            write = (callee, i) in self.writers
            if write and slot in self.frozen:
                self.fail(f'@{callee}: rolling input ${slot} cannot be passed to a writer')
            if slot in seen and (write or seen[slot]):
                self.fail(f'@{callee}: overlapping borrows of ${slot}; a writer needs exclusive access')
            seen[slot] = write

    def scalar(self, x, state):
        """Check an expression without changing ownership state (incl. short-circuit)."""
        op, a = x.op, x.a
        if agg.aggregate(x.typ):
            self.fail('owned result would be discarded; bind, return or release it')
        if op in ('int', 'float', 'bool', 'var'):
            return
        if op == 'element':
            self.place(a[0], state)
            self.scalar(a[1], state)
        elif op == 'length':
            self.place(a[0], state)
        elif op == 'call':
            self.call(x, state)
        elif op == 'release':
            self.fail('release must be a standalone f(value); statement')
        elif op == 'sys':
            # x10 (argc) is the only stable builtin with no handle, allocation
            # or foreign control flow. Fail closed for new integer-handle APIs.
            if a[0] != 10:
                self.fail(f'raw runtime operation x{a[0]} is outside checked ownership')
        elif op == 'bytes':
            self.fail('raw byte/string handles are outside checked ownership')
        elif op in ('cast', 'sqrt', 'neg', 'not'):
            self.scalar(a[-1], state)
        elif op in ('+', '-', '*', '/', '%', '==', '!=', '<', '<=', '>', '>=', '&&', '||'):
            self.scalar(a[0], state)
            self.scalar(a[1], state)
        else:
            self.fail(f'unsupported expression {op} in checked mode')

    def finish(self, v, state):
        if agg.aggregate(v.typ):
            self.take(v, state)
        else:
            self.scalar(v, state)
        self.no_live(state, state, 'return')

    def no_live(self, state, slots, where):
        for slot in sorted(slots):
            if state[slot] == 'owner':
                self.fail(f'live owner ${slot} at {where}; release it with f(${slot}); or move it out')

    def agree(self, left, right, where):
        for slot in sorted(left):
            if left[slot] != right[slot]:
                self.fail(f'${slot} has incompatible ownership at {where} ({left[slot]} vs {right[slot]})')

    def block(self, x, outer):
        # The marker is a unique named frontend slot in the exact generated
        # user-body block. A checked caller excludes mutable duplicate loans;
        # checked back-edge agreement excludes a move/release on surviving
        # paths. Early-return consumption does not affect another iteration.
        first=x.a[0][0] if x.a[0] else None
        source=self.rolling.get(first.a[0]) if first and first.op=='decl' else None
        if source is not None:self.frozen.append(source)
        try:return self._block(x,outer)
        finally:
            if source is not None:self.frozen.pop()

    def _block(self, x, outer):
        # A surviving path returns the visible outer state; None means a
        # definite return (no incoming edge for a following merge).
        state = outer.copy()
        for s in x.a[0]:
            op, a = s.op, s.a
            if op in ('decl', 'set'):
                slot, value = a[0], a[-1]
                if op=='set' and slot in self.frozen:
                    self.fail(f'rolling input ${slot} cannot be rebound')
                if agg.aggregate(value.typ):
                    if op == 'set' and state[slot] != 'dead':
                        if state[slot] == 'loan':
                            self.fail(f'cannot rebind borrowed parameter ${slot}')
                        self.fail(f'cannot overwrite live owner ${slot}; release or move it first')
                    self.take(value, state)
                    state[slot] = 'owner'
                else:
                    self.scalar(value, state)
            elif op == 'element_set':
                slot=self.place(a[0], state)
                if slot in self.frozen:self.fail(f'rolling input ${slot} cannot be written')
                self.scalar(a[1], state)
                self.scalar(a[2], state)
            elif op == 'callstmt' and a[0].op == 'release':
                self.take(a[0].a[0], state)
            elif op in ('callstmt', 'print'):
                self.scalar(a[0], state)
            elif op == 'return':
                self.finish(a[0], state)
                return None
            elif op == 'block':
                state = self.block(s, state)
                if state is None:
                    return None
            elif op == 'if':
                self.scalar(a[0], state)
                yes, no = self.block(a[1], state), self.block(a[2], state)
                if yes is not None and no is not None:
                    self.agree(yes, no, 'branch join')
                state = yes if yes is not None else no
                if state is None:
                    return None
            elif op == 'while':
                self.scalar(a[0], state)
                back = self.block(a[1], state)
                if back is not None:
                    self.agree(state, back, 'loop back edge')
                # The loop may run zero times.
            else:
                self.fail(f'unsupported statement {op} in checked mode')
        self.no_live(state, state.keys() - outer.keys(), 'scope exit')
        return {slot: state[slot] for slot in outer}

    def run(self):
        state = {i: 'loan' for i, t in enumerate(self.f.args) if agg.aggregate(t)}
        if self.f.body.op == 'block':
            self.block(self.f.body, state)
        else:
            self.finish(self.f.body, state)
