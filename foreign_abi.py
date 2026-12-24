"""Explicit, trusted scalar C imports for the native Linux x86-64 backend."""
import re
import struct

MAX_NAME = 127
MAX_ARGS = 64
# A bare DT_NEEDED SONAME, never a path or loader search directive.
LIBRARY = r'lib[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*\.so(?:\.[0-9]+)*'
SYMBOL = r'[A-Za-z_][A-Za-z0-9_]*'


def signature(f):
    lib, symbol = f.body.a
    return f"{lib}:{symbol}({''.join(f.args)}){f.ret}"


def declarations(fs, error, *, checked=False):
    """A foreign symbol shares a process-wide ELF namespace, even across modules."""
    symbols = {}
    result = set()
    for f in fs:
        if f.body.op != 'foreign':
            continue
        def fail(reason):
            raise error(f'@{f.id}: {reason}')
        if f.id == 0 or f.test:
            fail('an entry point or test cannot be a foreign declaration')
        if checked:
            fail('foreign declarations require manual ownership; native code is trusted')
        if len(f.args) > MAX_ARGS or f.ret not in ('i','d') or any(t not in ('i','d') for t in f.args):
            fail(f'foreign signature allows only i=int64_t and d=double (at most {MAX_ARGS} arguments)')
        if len(f.body.a) != 2:
            fail('foreign declaration needs a library SONAME and symbol')
        lib, symbol = f.body.a
        for value, pattern, name in ((lib, LIBRARY, 'library SONAME'), (symbol, SYMBOL, 'symbol')):
            if (not isinstance(value, str) or len(value) > MAX_NAME or
                    not re.fullmatch(pattern, value, flags=re.ASCII)):
                fail(f'invalid foreign {name}')
        spec = signature(f)
        if symbol in symbols and symbols[symbol] != spec:
            fail(f'conflicting foreign declarations for {symbol!r}')
        symbols[symbol] = spec
        result.add(spec)
    return result


def authorize(fs, allowed, target, freestanding, error):
    required = declarations(fs, error)
    if required and (target != 'linux-x64' or freestanding):
        raise error('foreign imports require a hosted native Linux x64 build')
    # A permit covers the SONAME, symbol AND complete signature. A source,
    # packed artifact, package or lockfile must never grant its own permit.
    given = set(allowed)
    if required - given:
        raise error('unapproved foreign import; review its C prototype, then pass --allow-ffi '
                    + repr(sorted(required - given)[0]))
    if given - required:
        raise error('unused or malformed --allow-ffi permit: ' + repr(sorted(given - required)[0]))


def emit(c, f, typed):
    """Adapt either private Niral calling convention to a fixed SysV prototype.

    Typed Niral's first six GP and eight SSE registers already match SysV;
    its overflow vector is descending from R10, unlike the ascending C stack.
    Older optimization levels pass *every* argument in a vector at R10 and
    return binary64 bits in RAX. No external compiler, linker or assembly tool.
    """
    m = c.m
    m.label('fn:' + str(f.id))
    plan = []
    gprs = (7, 6, 2, 1, 8, 9)  # rdi,rsi,rdx,rcx,r8,r9
    ni = nf = ns = 0
    for t in f.args:
        if t == 'i' and ni < len(gprs):
            plan.append(('g', gprs[ni])); ni += 1
        elif t == 'd' and nf < 8:
            plan.append(('f', nf)); nf += 1
        else:
            plan.append(('s', ns)); ns += 1
    # On entry RSP+8 is aligned. RBP is the sole nonvolatile GPR we touch.
    # The outgoing stack starts at RSP, with final alignment padding ABOVE
    # the arguments. Niral's private callee-preserved XMM8..15 are volatile
    # in SysV. Save all 128 bits, not just the low binary64 scalar.
    save = ns * 8
    frame = (save + (128 if typed else 0) + 15) & ~15
    m.code('55 48 89 e5')
    if frame:
        m.code('48 81 ec'); m.raw(struct.pack('<I', frame))

    def xmm_slot(index, write):
        m.code('f3 44 0f ' + ('7f' if write else '6f'))
        m.raw(bytes((0x84 | (index << 3), 0x24)) + struct.pack('<I', save + 16 * index))

    if typed:
        for i in range(8):
            xmm_slot(i, True)
    for i, (kind, dest) in enumerate(plan):
        if typed and kind != 's':
            continue
        # RAX = [R10 - 8 * vector_index].
        m.code('49 8b 82')
        m.raw(struct.pack('<i', -8 * (dest if typed else i)))
        if kind == 's':
            m.code('48 89 84 24'); m.raw(struct.pack('<I', 8 * dest))
        elif kind == 'f':
            m.code('66 48 0f 6e'); m.raw(bytes((0xc0 | (dest << 3),)))
        else:
            c.move_reg(0, dest)
    lib, symbol = f.body.a
    m.imp(symbol, lib)
    if typed:
        for i in range(8):
            xmm_slot(i, False)
    elif f.ret == 'd':
        m.code('66 48 0f 7e c0')
    m.code('c9 c3')
    c.hit('foreign_sysv_adapters')
