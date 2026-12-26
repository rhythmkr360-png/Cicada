#!/usr/bin/env python3
"""Niral: compact symbolic source / binary AST -> direct x86-64 native code."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from buffer_runtime import BUILTINS, SIGNATURES, C_RUNTIME
from parallel_jobs import callee_id, is_map, validate_jobs
import aggregate_types as agg
import aggregate_updates
import integer_pairs
import declarative
import scoped_cleanup
import named_vectors

MAGIC = b'NRL\x01'
TYPES = 'ibd'
MAX_ID = (1 << 31) - 1
MAX_BYTES = 16 * 1024 * 1024
MIN_I, MAX_I = -(1 << 63), (1 << 63) - 1

class Error(Exception):
    pass

@dataclass
class Node:
    op: str
    a: tuple = ()
    typ: str = field(default='', compare=False)

@dataclass
class Fn:
    id: int
    args: str | tuple[str, ...]
    ret: str
    body: Node
    test: bool = False
    span: tuple[int, int] = field(default=(0, 0), compare=False)
    bodyspan: tuple[int, int] = field(default=(0, 0), compare=False)
    # Source-only: (element type, ordered local aliases, shared declaration digest).
    generic: tuple = field(default=(), compare=False, repr=False)
    # Named-source alias, concrete family selector, exact declaration source digest.
    named: tuple = field(default=(), compare=False, repr=False)
    # Source-only implicit entry declaration. Packed AST remains ordinary @0.
    script: bool = field(default=False, compare=False, repr=False)
    # Source-only slots introduced by lexical using declarations.
    managed: tuple[int, ...] = field(default=(), compare=False, repr=False)
    shortcuts: tuple[str, ...] = field(default=(), compare=False, repr=False)
    # Source-only (fresh rolling-body marker slot, borrowed input slot).
    rolling_loans: tuple[tuple[int, int], ...] = field(default=(), compare=False, repr=False)

    # Original named parameter grouping, source-only.
    vector_args: tuple[str, ...] = field(default=(), compare=False, repr=False)
    # Named-only internal vector result and its hygienically expanded source dependencies.
    vector_ret: str = field(default='', compare=False, repr=False)
    vector_inline_deps: tuple[int, ...] = field(default=(), compare=False, repr=False)
    vector_inline_depth: int = field(default=0, compare=False, repr=False)

    @property
    def requires_checked(self):
        return bool(self.managed or self.rolling_loans)

def n(op, *a):
    return Node(op, a)

TOKEN = re.compile(r'extern\b|self\b|"(?:[^"\\\x00-\x1f]|\\.)*"|\s+|#[^\n]*|\d+\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+|\d+|==|!=|<=|>=|&&|\|\||[:@&$(),;{}=+*/%<>?!^~.\[\]\-]|[ibdsxTFIBDrlfta]', re.ASCII)
# Legacy adjacent type tokens (e.g. ii) keep their original tokenizer.
NAME_TOKEN = re.compile(r'\+=|-=|\*=|/=|%=|'+TOKEN.pattern.rsplit('[',1)[0] + r'[A-Za-z_][A-Za-z_0-9]*', re.ASCII)
NAMED_HEADER = re.compile(r'(?:\s|#[^\n]*(?:\n|$))*:names\b', re.ASCII)
LEADING_TRIVIA = re.compile(r'(?:\s|#[^\n]*(?:\n|$))*', re.ASCII)

def bare_named_script(src):
    """Only formerly invalid top-level statement starts opt into names.

    Legacy @/& declarations and empty/trivia-only input remain numeric.
    An explicit :names header is still required for named declarations first.
    """
    pos=LEADING_TRIVIA.match(src).end()
    if pos==len(src):return False
    return src[pos] in '!?~{^:' or re.match(r'[A-Za-z_]',src[pos],re.ASCII) is not None
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z_0-9]{0,63}\Z',re.ASCII)
RESERVED_NAMES = frozenset(('i','d','b','I','D','B','a','t','r','s','l','f','x','T','F','extern','self'))
PREC = {'||': 1, '&&': 2, '==': 3, '!=': 3, '<': 4, '<=': 4, '>': 4, '>=': 4,
        '+': 5, '-': 5, '*': 6, '/': 6, '%': 6}
BIN = tuple(PREC)
STMT = ('decl','set','return','print','if','while','block','callstmt')

@dataclass
class Tok:
    val: str
    start: int
    end: int

class Parser:
    def __init__(self, src, *, project_imports=False):
        self.project_imports = project_imports
        self.uses = set()
        self.src = src
        self.ts = []
        header = NAMED_HEADER.match(src)
        self.named_mode = header is not None or bare_named_script(src)
        self.aliases = {}
        lexer = NAME_TOKEN if self.named_mode else TOKEN
        p = header.end() if header else 0
        while p < len(src):
            m = lexer.match(src, p)
            if not m:
                self.fail_at(p, 'unexpected character ' + repr(src[p]))
            s = m.group()
            if not s.isspace() and not s.startswith('#'):
                self.ts.append(Tok(s, p, m.end()))
            p = m.end()
        self.ts.append(Tok('<eof>', len(src), len(src)))
        self.i = 0
        self.in_template = False
        self.condition_depth = 0

    def fail_at(self, p, msg):
        line = self.src.count('\n', 0, p) + 1
        col = p - self.src.rfind('\n', 0, p)
        raise Error(f'{line}:{col}: {msg}')

    def fail(self, msg):
        self.fail_at(self.ts[self.i].start, msg)

    def peek(self):
        return self.ts[self.i].val

    def take(self):
        t = self.ts[self.i]
        if t.val == '<eof>':
            self.fail('unexpected end of input')
        self.i += 1
        return t.val

    def accept(self, s):
        if self.peek() == s:
            self.take()
            return True
        return False

    def need(self, s):
        if not self.accept(s):
            self.fail(f'expected {s!r}; got {self.peek()!r}')

    def uint(self):
        if not self.peek().isdigit():
            self.fail('expected numeric ID')
        try:
            v = int(self.take())
        except ValueError:
            self.fail('numeric ID too large')
        if v > MAX_ID:
            self.fail('ID out of range')
        return v

    def name(self, alias=False):
        name = self.peek()
        if not IDENTIFIER.fullmatch(name) or name in ('T','F','extern','self'):
            self.fail('expected ASCII identifier (1..64 characters)')
        if alias and (name in RESERVED_NAMES or re.fullmatch(r'x[0-9]+',name)):
            self.fail('reserved function alias '+name)
        return self.take()

    def named_alias(self):
        return self.name(alias=True) if self.named_mode and self.accept(':') else ''

    def fresh_slot(self):
        if self.next_named_slot>MAX_ID:self.fail('too many named locals')
        slot=self.next_named_slot
        self.next_named_slot+=1
        return slot

    def attach_name(self,name,slot):
        if any(name in scope for scope in self.named_scopes):
            self.fail('local name already declared: '+name)
        self.named_scopes[-1][name]=slot
        return slot

    def bind_name(self,name):
        return self.attach_name(name,self.fresh_slot())

    def local_name(self,name):
        for scope in reversed(self.named_scopes):
            if name in scope:return scope[name]
        self.fail('unknown local name '+name)

    def annotate_named(self,fs,alias):
        if not self.named_mode:return
        start,end=fs[0].span
        digest=hashlib.sha256(self.src[start:end].encode()).hexdigest()
        for f in fs:
            f.named=(alias,f.generic[0] if f.generic else '',digest)
        if alias:
            if alias in self.uses:self.fail('function alias shadows :use module '+alias)
            if alias in self.aliases:self.fail('duplicate function alias '+alias)
            self.aliases[alias]={f.named[1]:f.id for f in fs}

    def typ(self):
        t=self.peek()
        if t in ('t','a'):
            if not self.in_template:self.fail('generic type parameter outside a template')
            return self.take()
        if agg.scalar(t) or agg.array(t) or self.named_mode and t in named_vectors.WIDTHS:return self.take()
        if self.accept('r'):
            self.need('(');fields=''
            allowed = 'ibdt' if self.in_template else 'ibd'
            while self.peek() and all(c in allowed for c in self.peek()) and (self.named_mode or len(self.peek())==1):
                fields+=self.take()
                if len(fields)>agg.MAX_FIELDS:self.fail('record has too many fields')
            self.need(')')
            if not fields:self.fail('record requires at least one scalar field')
            return 'r('+fields+')'
        self.fail('expected scalar, scalar array or flat record type')

    def program(self):
        fs = []
        while self.named_mode and self.accept(':'):
            self.need('use')
            if not self.project_imports:
                self.fail('source module imports require an .nproj project')
            module=self.name(alias=True)
            self.need(';')
            if module in self.uses:self.fail('duplicate :use module '+module)
            self.uses.add(module)
        while self.peek() != '<eof>':
            if self.named_mode and not self.top_declaration():
                if any(f.id==0 for f in fs):
                    self.fail('cannot mix top-level script with explicit @0 entry')
                script=self.script_body()
                self.annotate_named([script],'')
                fs.append(script)
                break
            if self.peek() == '@' and self.ts[self.i+1].val == '<':
                fs.extend(self.template())
            else:
                fs.append(self.function())
            self.accept(';')
        if self.named_mode:
            from named_source import resolve_calls
            resolve_calls(fs,self.aliases,Error)
            fs=named_vectors.lower(fs,Error,n,MAX_ID)
        return fs


    def top_declaration(self):
        """At named top level, distinguish @ID(...)ret from @ID(...);."""
        if self.peek()=='&':return True
        if self.peek()!='@':return False
        k=self.i+1
        if k>=len(self.ts)-1:return True
        if self.ts[k].val=='<':return True
        if not self.ts[k].val.isdigit():return True
        k+=1
        if self.ts[k].val==':':return True
        if self.ts[k].val!='(':return True
        depth=1;k+=1
        while k<len(self.ts)-1 and depth:
            token=self.ts[k].val
            if token=='(':depth+=1
            elif token==')':depth-=1
            k+=1
        if depth:return True  # let the declaration parser diagnose malformed syntax
        return self.ts[k].val in ('i','d','b','I','D','B','r','a','t','{','=',*named_vectors.WIDTHS)

    @staticmethod
    def returns(x):
        # The same conservative definite-return shapes as Checker.block.
        if x.op=='return':return True
        if x.op=='block':return any(Parser.returns(s) for s in x.a[0])
        return x.op=='if' and Parser.returns(x.a[1]) and Parser.returns(x.a[2])

    def script_body(self):
        start=self.ts[self.i].start
        self.named_scopes=[{}]
        self.next_named_slot=0
        self.readonly_slots=set()
        self.return_type='i'
        self.shortcuts=set();self.rolling_loans=[]
        scoped_cleanup.begin(self)
        self.cleanup_scopes.append([])
        ss=[]
        while self.peek()!='<eof>':
            if self.top_declaration():
                self.fail('function/test declarations must precede top-level script')
            x=self.stmt()
            if isinstance(x,tuple):ss.extend(x)
            else:ss.append(x)
        end=self.ts[self.i-1].end
        if not any(self.returns(x) for x in ss):
            scoped_cleanup.end_scope(self,n,ss)
            ss.append(n('return',n('int',0)))
        self.cleanup_scopes.pop()
        return Fn(0,'','i',n('block',tuple(ss)),False,(start,end),(start,end),script=True,
                  managed=tuple(sorted(self.managed_slots)),shortcuts=tuple(sorted(self.shortcuts)),
                  rolling_loans=tuple(self.rolling_loans))

    def template(self):
        start = self.ts[self.i].start
        self.need('@'); self.need('<')
        aliases = {}
        while True:
            ty = self.peek()
            if not agg.scalar(ty): self.fail('specialization requires an element type i, d or b')
            if ty in aliases: self.fail('duplicate generic element type '+ty)
            self.take(); self.need(':')
            tok = self.peek()
            fid = self.uint()
            if fid == 0 or str(fid) != tok:
                self.fail('generic alias requires a positive canonical numeric ID')
            if fid in aliases.values(): self.fail(f'duplicate generic alias @{fid}')
            aliases[ty] = fid
            if not self.accept(','): break
        self.need('>')
        alias=self.named_alias()
        self.in_template = True
        try:
            proto = self.function_body(start, False, 0)
        finally:
            self.in_template = False
        from generic_functions import expand
        concrete=expand(proto, tuple(aliases.items()), self.src, args_type=lambda ts:named_vectors.args_type(ts,agg.args_type), error=Error)
        self.annotate_named(concrete,alias)
        return concrete

    def function(self):
        start = self.ts[self.i].start
        test = self.accept('&')
        if not test:
            self.need('@')
        fid=self.uint()
        alias='' if test else self.named_alias()
        f=self.function_body(start,test,fid)
        self.annotate_named([f],alias)
        return f

    def function_body(self, start, test, fid):
        if self.named_mode:
            self.named_scopes=[{}]
            self.next_named_slot=0
            self.readonly_slots=set()
            self.shortcuts=set();self.rolling_loans=[]
            scoped_cleanup.begin(self)
        if test:
            args, ret = '', 'b'
        else:
            self.need('(')
            types=[]
            if self.named_mode and self.peek()!=')':
                while True:
                    parameter=self.name()
                    if self.accept(':'):
                        types.append(self.typ())
                    else:
                        types.append('i')
                        self.shortcuts.add('default_i')
                    self.bind_name(parameter)
                    if not self.accept(','):break
            else:
                while self.peek() != ')':
                    types.append(self.typ())
            args=tuple(types) if self.in_template else named_vectors.args_type(types,agg.args_type)
            self.need(')')
            if self.named_mode and self.peek() in ('{','='):
                ret='i'
                self.shortcuts.add('default_i')
            else:ret = self.typ()
        self.return_type=ret
        body_start = self.ts[self.i].start
        if self.accept('='):
            if self.accept('extern'):
                if self.in_template:self.fail('foreign declarations cannot be generic')
                if self.named_mode and 'default_i' in self.shortcuts:self.fail('foreign declarations require explicit parameter and return types')
                self.need('(')
                def name():
                    word = self.peek()
                    if not word.startswith('"'): self.fail('expected quoted foreign name')
                    self.take()
                    try: return json.loads(word)
                    except ValueError: self.fail('invalid foreign name string')
                lib = name(); self.need(','); symbol = name(); self.need(')')
                body = n('foreign', lib, symbol)
            elif declarative.form_at(self,declarative.VALUES):
                ss,result=declarative.value(self,n,ret)
                body=n('block',tuple(ss+[n('return',n('var',result))]))
            else:
                body = self.expr()
        else:
            body = self.block()
        end = self.ts[self.i - 1].end
        return Fn(fid, args, ret, body, test, (start, end), (body_start, end),
                  managed=tuple(sorted(self.managed_slots)) if self.named_mode else (),
                  shortcuts=tuple(sorted(self.shortcuts)) if self.named_mode else (),
                  rolling_loans=tuple(self.rolling_loans) if self.named_mode else ())

    def block(self):
        self.need('{')
        ss = []
        if self.named_mode:
            self.named_scopes.append({})
            self.cleanup_scopes.append([])
        try:
            while self.peek() != '}':
                s=self.stmt()
                if isinstance(s,tuple):ss.extend(s)
                else:ss.append(s)
            self.need('}')
            if self.named_mode:scoped_cleanup.end_scope(self,n,ss)
        finally:
            if self.named_mode:
                self.cleanup_scopes.pop()
                self.named_scopes.pop()
        return n('block', tuple(ss))

    def single_body(self):
        # Exactly the same lexical scopes and cleanup semantics as braces.
        self.shortcuts.add('single_body')
        self.named_scopes.append({})
        self.cleanup_scopes.append([])
        try:
            s=self.stmt()
            ss=list(s) if isinstance(s,tuple) else [s]
            scoped_cleanup.end_scope(self,n,ss)
            return n('block',tuple(ss))
        finally:
            self.cleanup_scopes.pop()
            self.named_scopes.pop()

    def control_body(self):
        if self.named_mode and self.accept(':'):
            if self.peek()=='{':self.fail('omit colon before a braced body')
            return self.single_body()
        return self.block()

    def alternate_body(self):
        return self.single_body() if self.named_mode and self.peek()!='{' else self.block()

    def group_decl(self):
        names=[self.name()]
        while self.accept(','):names.append(self.name())
        self.need(':')
        ty='' if self.peek()=='=' else self.typ()
        if ty and ty not in ('i','d','b','t'):
            self.fail('group declaration requires a scalar type')
        self.need('=')
        if integer_pairs.at(self):return integer_pairs.declare(self,n,names,ty)
        value=self.expr()
        # Without annotation, use only a scalar literal (including signed
        # numeric literals). With an explicit scalar type, evaluate once.
        if not ty and not (value.op in ('int','float','bool') or
                           value.op=='neg' and value.a[0].op in ('int','float')):
            self.fail('group declaration requires a scalar literal or explicit scalar type')
        self.need(';')
        ids=[self.bind_name(name) for name in names]
        self.shortcuts.add('group_decl')
        return (n('decl',ids[0],ty,value),*(n('decl',slot,ty,n('var',ids[0])) for slot in ids[1:]))

    def stmt(self):
        if self.named_mode and IDENTIFIER.fullmatch(self.peek()) and self.ts[self.i+1].val==',':
            return self.group_decl()
        if scoped_cleanup.form_at(self):return scoped_cleanup.declaration(self,n)
        if declarative.form_at(self,('for',)):return declarative.for_stmt(self,n)
        if aggregate_updates.form_at(self):return aggregate_updates.statement(self,n)
        if (self.named_mode and IDENTIFIER.fullmatch(self.peek()) and self.i+3<len(self.ts) and
                self.ts[self.i+1].val=='.' and self.ts[self.i+2].val in ('x','y','z','w') and
                self.ts[self.i+3].val in ('=','+=','-=','*=','/=','%=')):
            name=self.name();slot=self.local_name(name);self.need('.');component=self.take()
            if slot in self.readonly_slots:self.fail('iteration binding is read-only: '+name)
            if slot in self.managed_slots:self.fail('using owner cannot be rebound: '+name)
            op=self.take();value=self.expr();self.need(';')
            if op!='=':value=n(op[0],n('vector_component',n('var',slot),component),value)
            return n('vector_set_component',slot,component,value)
        if self.named_mode and IDENTIFIER.fullmatch(self.peek()) and self.ts[self.i+1].val in (':','=','[','+=','-=','*=','/=','%='):
            name=self.name()
            if self.accept(':'):
                ty='' if self.peek()=='=' else self.typ()
                self.need('=')
                if declarative.form_at(self,declarative.VALUES):
                    ss,result=declarative.value(self,n,ty)
                    self.attach_name(name,result);self.need(';')
                    return tuple(ss)
                value=self.expr()
                s=n('decl',self.bind_name(name),ty,value)
            elif self.accept('['):
                v=self.local_name(name)
                j=self.expr();self.need(']');self.need('=')
                s=n('element_set',n('var',v),j,self.expr())
            else:
                v=self.local_name(name)
                if v in self.readonly_slots:self.fail('iteration binding is read-only: '+name)
                if v in self.managed_slots:self.fail('using owner cannot be rebound: '+name)
                op=self.take()
                value=self.expr()
                s=n('set',v,value if op=='=' else n(op[0],n('var',v),value))
        elif self.accept('$'):
            if self.named_mode:self.fail('numeric slots are not allowed in :names source')
            v = self.uint()
            if self.accept(':'):
                ty = '' if self.peek() == '=' else self.typ()
                self.need('=')
                s = n('decl', v, ty, self.expr())
            elif self.accept('['):
                j=self.expr();self.need(']');self.need('=')
                s=n('element_set',n('var',v),j,self.expr())
            else:
                self.need('=')
                s = n('set', v, self.expr())
        elif self.accept('^'):
            if declarative.form_at(self,declarative.VALUES):
                ss,result=declarative.value(self,n,self.return_type)
                self.need(';')
                if self.named_mode:return scoped_cleanup.returning(self,n,n('var',result),ss)
                return tuple(ss+[n('return',n('var',result))])
            value=self.expr()
            if self.named_mode and scoped_cleanup.active(self):
                self.need(';')
                return scoped_cleanup.returning(self,n,value)
            s = n('return', value)
        elif self.accept('!'):
            s = n('print', self.expr())
            if self.named_mode and self.accept(','):
                prints=[s,n('print',self.expr())]
                while self.accept(','):prints.append(n('print',self.expr()))
                self.need(';')
                self.shortcuts.add('multi_print')
                return tuple(prints)
        elif self.accept('?'):
            cond = self.condition()
            yes = self.control_body()
            no = self.alternate_body() if self.accept(':') else n('block', ())
            if self.named_mode:
                import named_conditions
                return named_conditions.branch(self,n,cond,yes,no)
            return n('if', cond, yes, no)
        elif self.accept('~'):
            cond=self.condition();body=self.control_body()
            if self.named_mode:
                import named_conditions
                return named_conditions.loop(self,n,cond,body)
            return n('while',cond,body)
        elif self.peek() in ('@','x','f','self') or self.named_mode and IDENTIFIER.fullmatch(self.peek()) and self.ts[self.i+1].val in ('(','.'):
            s = n('callstmt', self.expr())
        elif self.peek() == '{':
            return self.block()
        else:
            self.fail('expected statement ($, ^, !, ?, ~, @ or {)')
        self.need(';')
        return s

    def condition(self):
        self.condition_depth+=1
        try:return self.expr()
        finally:self.condition_depth-=1

    def expr(self, minimum=1):
        t = self.take()
        if (self.named_mode and IDENTIFIER.fullmatch(t) and t not in ('T','F') and
            (self.peek() not in ('(','.') or self.peek()=='.' and self.i+2<len(self.ts) and
             self.ts[self.i+1].val in ('x','y','z','w') and self.ts[self.i+2].val!='(')):
            lhs=n('var',self.local_name(t))
        elif self.named_mode and re.fullmatch(r'x[0-9]+',t) and self.peek()=='(':
            try:fid=int(t[1:])
            except ValueError:self.fail('runtime ID too large')
            if fid>MAX_ID:self.fail('ID out of range')
            self.need('(');args=[]
            if self.peek()!=')':
                args.append(self.expr())
                while self.accept(','):args.append(self.expr())
            self.need(')');lhs=n('sys',fid,tuple(args))
        elif self.named_mode and IDENTIFIER.fullmatch(t) and t not in RESERVED_NAMES and self.peek() in ('(','.'):
            selector=''
            export=''
            if t in self.uses:
                self.need('.')
                export=self.name()
            if self.accept('.'):
                selector=self.take()
                if selector not in ('i','d','b','t') or selector=='t' and not self.in_template:
                    self.fail('family selector must be i, d, b or t inside a template')
            self.need('(');args=[]
            if self.peek()!=')':
                args.append(self.expr())
                while self.accept(','):args.append(self.expr())
            self.need(')');lhs=n('import_call',t,export,selector,tuple(args)) if export else n('named_call',t,selector,tuple(args))
        elif t == '(':
            lhs = self.expr()
            self.need(')')
        elif t == '$':
            if self.named_mode:self.fail('numeric slots are not allowed in :names source')
            lhs = n('var', self.uint())
        elif t.startswith('"'):
            try:
                value=json.loads(t)
                value.encode('utf-8')
            except (ValueError,UnicodeError):
                self.fail('invalid UTF-8 string literal')
            lhs=n('bytes',value)
        elif t in ('@','x','self'):
            if t=='self' and not self.in_template:self.fail('self call outside a generic template')
            fid = self.uint() if t!='self' else None
            self.need('(')
            args = []
            if self.peek() != ')':
                args.append(self.expr())
                while self.accept(','):
                    args.append(self.expr())
            self.need(')')
            lhs = n('generic_self', tuple(args)) if t=='self' else n('call' if t=='@' else 'sys', fid, tuple(args))
        elif t in ('-', '!'):
            lhs = n('neg' if t == '-' else 'not', self.expr(7))
        elif t in ('T','F'):
            lhs = n('bool', t == 'T')
        elif t == 's':
            self.need('(');lhs=n('sqrt',self.expr());self.need(')')
        elif t in ('t','a'):
            if not self.in_template:self.fail('generic type parameter outside a template')
            self.need('(');lhs=n('cast' if t=='t' else 'array_new',t,self.expr());self.need(')')
        elif t in TYPES and len(t) == 1:
            self.need('(')
            lhs = n('cast', t, self.expr())
            self.need(')')
        elif agg.array(t):
            self.need('(');lhs=n('array_new',t,self.expr());self.need(')')
        elif t=='r':
            self.i-=1;t=self.typ();self.need('(')
            vals=[]
            if self.peek()!=')':
                vals.append(self.expr())
                while self.accept(','):vals.append(self.expr())
            self.need(')');lhs=n('record_new',t,tuple(vals))
        elif t in ('l','f'):
            self.need('(');value=self.expr();self.need(')')
            if t=='f' and self.named_mode and value.op=='var' and value.a[0] in self.managed_slots:
                self.fail('using owner is automatically released; do not call f on it')
            lhs=n('length' if t=='l' else 'release',value)
        elif t.isdigit():
            try:
                value = int(t)
            except ValueError:
                self.fail('integer too large')
            lhs = n('int', value)
        elif t[0].isdigit():
            lhs = n('float', float(t))
        else:
            self.fail(f'expected expression; got {t!r}')
        while True:
            if self.accept('['):
                j=self.expr();self.need(']');lhs=n('element',lhs,j)
            elif self.named_mode and self.accept('.'):
                component=self.take()
                if component not in ('x','y','z','w'):self.fail('vector component must be x, y, z or w')
                lhs=n('vector_component',lhs,component)
            else:break
        while PREC.get(self.peek(), 0) >= minimum:
            op = self.take()
            rhs = self.expr(PREC[op] + 1)
            ordered=('<','<=','>','>=')
            if self.named_mode and self.condition_depth and op in ordered and self.peek() in ordered:
                ops=[op];terms=[lhs,rhs]
                while self.peek() in ordered:
                    if len(ops)>=64:self.fail('comparison chain has too many operands')
                    ops.append(self.take());terms.append(self.expr(PREC[op]+1))
                lhs=n('compare_chain',tuple(ops),tuple(terms))
            else:lhs=n(op,lhs,rhs)
        return lhs

class Checker:
    def __init__(self, fs):
        self.fs = {}
        self.has_parallel_jobs = False
        if len(fs)>100000:
            raise Error('too many functions')
        for f in fs:
            if len(f.args)>100000:
                raise Error('too many parameters')
            stack=[(f.body,0)]
            while stack:
                node, depth=stack.pop()
                if depth>200:
                    raise Error(f'@{f.id}: AST nesting too deep')
                for part in node.a:
                    if isinstance(part,Node):
                        stack.append((part,depth+1))
                    elif isinstance(part,tuple):
                        if len(part)>100000:
                            raise Error(f'@{f.id}: AST list too long')
                        stack.extend((child,depth+1) for child in part if isinstance(child,Node))
            if f.id in self.fs:
                raise Error(f'duplicate ID @{f.id}')
            if f.test and (f.args or f.ret != 'b'):
                raise Error(f'invalid test &{f.id}')
            if any(not agg.valid(t) for t in f.args) or not agg.valid(f.ret):
                raise Error(f'invalid signature @{f.id}')
            self.fs[f.id] = f

    def check(self, ownership='manual'):
        if ownership not in ('manual', 'checked'):
            raise Error('ownership mode must be manual or checked')
        if ownership!='checked' and any(f.managed for f in self.fs.values()):
            raise Error('using source requires --ownership checked')
        if ownership!='checked' and any(f.rolling_loans for f in self.fs.values()):
            raise Error('rolling source requires --ownership checked')
        if any(f.body.op == 'foreign' for f in self.fs.values()):
            from foreign_abi import declarations
            declarations(self.fs.values(), Error, checked=(ownership == 'checked'))
        for f in self.fs.values():
            try:
                self.current_managed=set(f.managed)
                if f.body.op == 'foreign':
                    f.body.typ = f.ret
                    continue
                env = dict(enumerate(f.args))
                if f.body.op == 'block':
                    if not self.block(f.body, env, f.ret):
                        raise Error('not all paths return a value')
                else:
                    self.require(self.expr(f.body, env), f.ret)
                if f.vector_ret and any(x.op=='decl' and agg.aggregate(x.typ) for x in walk(f.body)):
                    raise Error('vector-return helpers do not support aggregate owners')
                if f.managed:
                    declared={x.a[0]:x.typ for x in agg.walk(f.body) if x.op=='decl'}
                    if any(not agg.aggregate(declared.get(slot,'')) for slot in f.managed):
                        raise Error('using requires a locally owned array or record')
            except Error as e:
                which = f' (generic t={f.generic[0]})' if f.generic else ''
                raise Error(f'{"&" if f.test else "@"}{f.id}{which}: {e}') from None
        if 0 in self.fs:
            f = self.fs[0]
            if f.test or f.args or f.ret != 'i':
                raise Error('entry @0 must have signature @0()i')
        if self.has_parallel_jobs:validate_jobs(self.fs.values(),walk,Error)
        if ownership == 'checked':
            from aggregate_ownership import check as check_ownership
            check_ownership(self.fs.values(), Error)
        return self

    @staticmethod
    def require(actual, expected):
        if actual != expected:
            raise Error(f'type mismatch: expected {expected}, got {actual}'+('; use explicit cast' if agg.scalar(actual) and agg.scalar(expected) else ''))

    def element_type(self,h,j,env):
        ty=self.expr(h,env)
        self.require(self.expr(j,env),'i')
        if agg.array(ty):return ty.lower()
        if agg.record(ty):
            fields=ty[2:-1]
            if j.op!='int' or not 0<=j.a[0]<len(fields):raise Error('record field requires an in-range literal index')
            return fields[j.a[0]]
        raise Error('indexing requires an array or record')
    def expr(self, x, env):
        op, a = x.op, x.a
        if op == 'int':
            if not MIN_I <= a[0] <= MAX_I:
                raise Error('integer literal out of i64 range')
            ty = 'i'
        elif op == 'float':
            if not math.isfinite(a[0]):
                raise Error('non-finite floating-point literal')
            ty = 'd'
        elif op == 'bool':
            ty = 'b'
        elif op == 'var':
            if a[0] not in env:
                raise Error(f'undefined slot ${a[0]}')
            ty = env[a[0]]
        elif op == 'bytes':
            if not isinstance(a[0],str):raise Error('invalid string literal')
            try:size=len(a[0].encode('utf-8'))
            except UnicodeError:raise Error('invalid UTF-8 string literal') from None
            if size>MAX_BYTES:raise Error('string literal too large')
            ty='i'
        elif op=='array_new':
            if not agg.array(a[0]):raise Error('invalid array constructor type')
            self.require(self.expr(a[1],env),'i');ty=a[0]
        elif op=='record_new':
            ty=a[0]
            if not agg.record(ty) or len(a[1])!=len(ty)-3:raise Error('record constructor field count/type mismatch')
            for field,val in zip(ty[2:-1],a[1]):self.require(self.expr(val,env),field)
        elif op=='element':
            ty=self.element_type(a[0],a[1],env)
        elif op in ('length','release'):
            if not agg.aggregate(self.expr(a[0],env)):raise Error('length/release requires an array or record')
            ty='i'
        elif op == 'sys':
            if is_map(x):self.has_parallel_jobs = True
            info=BUILTINS.get(a[0])
            if info is None or len(a[1])!=info[1]:raise Error(f'invalid runtime operation x{a[0]} or argument count')
            sig,ty=SIGNATURES[a[0]]
            for arg,want in zip(a[1],sig):self.require(self.expr(arg,env),want)
        elif op == 'call':
            callee = self.fs.get(a[0])
            if callee is None or callee.test or a[0] == 0:
                raise Error(f'unknown or non-callable function @{a[0]}')
            if callee.vector_ret:
                raise Error(f'@{a[0]} is an internal named vector-return helper; use a scalar/explicit record wrapper across source units')
            if len(a[1]) != len(callee.args):
                raise Error(f'@{a[0]} expects {len(callee.args)} argument(s)')
            for arg, want in zip(a[1], callee.args):
                self.require(self.expr(arg, env), want)
            ty = callee.ret
        elif op == 'cast':
            if not agg.scalar(a[0]):
                raise Error('invalid cast')
            if not agg.scalar(self.expr(a[1],env)):raise Error('aggregate reference cannot be cast to a scalar')
            ty = a[0]
        elif op == 'sqrt':
            self.require(self.expr(a[0],env),'d')
            ty='d'
        elif op == 'neg':
            # Accept the spelling -9223372036854775808.
            if a[0].op == 'int' and a[0].a[0] == 1 << 63:
                x.op, x.a = 'int', (MIN_I,)
                ty = 'i'
            else:
                ty = self.expr(a[0], env)
                if ty not in 'id':
                    raise Error('numeric negation requires i or d')
        elif op == 'not':
            self.require(self.expr(a[0], env), 'b')
            ty = 'b'
        elif op in BIN:
            l, r = self.expr(a[0], env), self.expr(a[1], env)
            self.require(r, l)
            if not agg.scalar(l):raise Error('aggregate references do not support arithmetic or comparison')
            if op in ('&&', '||'):
                self.require(l, 'b')
                ty = 'b'
            elif op in ('==', '!='):
                ty = 'b'
            elif op in ('<','<=','>','>='):
                if l not in 'id':
                    raise Error('ordered comparison requires numbers')
                ty = 'b'
            else:
                if l not in 'id' or (op == '%' and l != 'i'):
                    raise Error(f'invalid operand type for {op}')
                ty = l
        else:
            raise Error(f'invalid expression opcode {op}')
        x.typ = ty
        return ty

    def block(self, x, outer, ret):
        if x.op != 'block':
            raise Error('expected block')
        env = outer.copy()
        returned = False
        for s in x.a[0]:
            if returned:
                raise Error('unreachable statement')
            op, a = s.op, s.a
            if op == 'decl':
                slot, ty, value = a
                if slot in env:
                    raise Error(f'slot ${slot} already defined')
                actual = self.expr(value, env)
                if slot in getattr(self,'current_managed',()) and not agg.aggregate(actual):
                    raise Error('using requires a locally owned array or record')
                if ty:
                    self.require(actual, ty)
                env[slot] = actual
                s.typ = actual
            elif op == 'set':
                if a[0] not in env:
                    raise Error(f'undefined slot ${a[0]}')
                self.require(self.expr(a[1], env), env[a[0]])
            elif op=='element_set':
                ty=self.element_type(a[0],a[1],env)
                self.require(self.expr(a[2],env),ty)
                if a[0].op!='var':raise Error('aggregate assignment requires a local or parameter reference')
            elif op == 'return':
                self.require(self.expr(a[0], env), ret)
                returned = True
            elif op == 'print':
                if not agg.scalar(self.expr(a[0],env)):raise Error('cannot print aggregate reference; print its elements')
            elif op == 'callstmt':
                if a[0].op not in ('call','sys','release'):
                    raise Error('only direct calls may be discarded')
                self.expr(a[0], env)
            elif op == 'if':
                self.require(self.expr(a[0], env), 'b')
                yes = self.block(a[1], env, ret)
                no = self.block(a[2], env, ret)
                returned = yes and no
            elif op == 'while':
                self.require(self.expr(a[0], env), 'b')
                self.block(a[1], env, ret)
            elif op == 'block':
                returned = self.block(s, env, ret)
            else:
                raise Error(f'invalid statement opcode {op}')
        return returned

# The binary format is a typed AST, not a compressed text file or an interpreter.
# Stable opcode order is part of the v1 format.
OPS = ('int','float','bool','var','call','cast','neg','not') + BIN + STMT + ('sqrt','sys','bytes','array_new','record_new','element','element_set','length','release','foreign')
OPCODE = {op: i + 1 for i, op in enumerate(OPS)}
TYCODE = {t: i + 1 for i, t in enumerate(TYPES)}
TYPECODE={**TYCODE,'I':4,'B':5,'D':6}
def type_bytes(t):
    if t=='':return b'\0'
    if t in TYPECODE:return bytes([TYPECODE[t]])
    if agg.record(t):
        fields=t[2:-1];b=bytearray([7]);b.extend(uv(len(fields)))
        for start in range(0,len(fields),4):
            b.append(sum(TYCODE[v]<<(2*i) for i,v in enumerate(fields[start:start+4])))
        return bytes(b)
    raise Error('invalid aggregate type')
def uv(v):
    if not 0 <= v <= (1 << 64)-1:
        raise Error('varint out of range')
    b = bytearray()
    while v >= 128:
        b.append((v & 127) | 128)
        v >>= 7
    b.append(v)
    return bytes(b)

def seq(xs):
    return uv(len(xs)) + b''.join(enc(x) for x in xs)

def enc(x):
    op, a = x.op, x.a
    # Single-byte fast paths encode the operand directly in the opcode.
    if op == 'var' and a[0] < 32:
        return bytes([0x40+a[0]])
    if op == 'int' and -8 <= a[0] <= 23:
        return bytes([0x60+a[0]+8])
    if op == 'bool':
        return bytes([0x81 if a[0] else 0x80])
    head = bytes([OPCODE[op]])
    if op == 'int':
        return head + uv((a[0] << 1) ^ (a[0] >> 63))
    if op == 'float':
        return head + struct.pack('<d', a[0])
    if op == 'bool':
        return head + bytes([a[0]])
    if op == 'var':
        return head + uv(a[0])
    if op in ('call','sys'):
        return head + uv(a[0]) + seq(a[1])
    if op == 'bytes':
        b=a[0].encode('utf-8');return head+uv(len(b))+b
    if op == 'foreign':
        return head + b''.join(uv(len(v)) + v.encode('ascii') for v in a)
    if op=='array_new':
        return head+type_bytes(a[0])+enc(a[1])
    if op=='record_new':
        return head+type_bytes(a[0])+seq(a[1])
    if op == 'cast':
        return head + bytes([TYCODE[a[0]]]) + enc(a[1])
    if op == 'decl':
        return head + uv(a[0]) + type_bytes(a[1]) + enc(a[2])
    if op == 'set':
        return head + uv(a[0]) + enc(a[1])
    if op == 'block':
        return head + seq(a[0])
    return head + b''.join(enc(y) for y in a)

def encfn(f):
    argc = len(f.args)
    if agg.aggregate(f.ret) or any(agg.aggregate(t) for t in f.args):
        # Header zero was invalid in scalar-only format-1. A reserved marker
        # extends signatures without rewriting any historical function.
        return uv(f.id)+b'\0'+uv(argc)+type_bytes(f.ret)+b''.join(type_bytes(t) for t in f.args)+enc(f.body)
    header = TYCODE[f.ret] | (int(f.test)<<2) | (min(argc,31)<<3)
    buf = bytearray(uv(f.id)+bytes([header]))
    if argc >= 31:
        buf.extend(uv(argc))
    for start in range(0,argc,4):
        byte = 0
        for k,t in enumerate(f.args[start:start+4]):
            byte |= TYCODE[t] << (2*k)
        buf.append(byte)
    return bytes(buf)+enc(f.body)

def pack(fs):
    if any(f.requires_checked for f in fs):Checker(fs).check('checked')
    return MAGIC + uv(len(fs)) + b''.join(encfn(f) for f in fs)

class Reader:
    def __init__(self, data):
        self.data = data
        self.i = len(MAGIC)

    def read(self, k):
        if k > len(self.data) - self.i:
            raise Error('truncated binary')
        b = self.data[self.i:self.i+k]
        self.i += k
        return b

    def byte(self):
        return self.read(1)[0]

    def var(self, limit=(1 << 64)-1):
        value = 0
        for k in range(10):
            b = self.byte()
            value |= (b & 127) << (7*k)
            if b < 128:
                if value > limit or (k and b == 0):
                    raise Error('invalid/noncanonical varint')
                return value
        raise Error('varint exceeds 64 bits')

    def count(self):
        return self.var(min(100000, len(self.data)-self.i))

    def typ(self, optional=False,extended=False):
        c = self.byte()
        if c == 0 and optional:
            return ''
        if 1<=c<=3:return TYPES[c-1]
        if extended and 4<=c<=6:return 'IBD'[c-4]
        if extended and c==7:
            count=self.var(agg.MAX_FIELDS)
            if count==0:raise Error('empty record type')
            return 'r('+''.join(self.scalar_signature(count))+')'
        raise Error('invalid type code')
    def scalar_signature(self,argc):
        args=[]
        for i in range(0,argc,4):
            byte=self.byte();used=min(4,argc-i)
            for k in range(used):
                code=(byte>>(2*k))&3
                if not code:raise Error('invalid argument type code')
                args.append(TYPES[code-1])
            if byte>>(2*used):raise Error('nonzero signature padding')
        return args

    def list(self, depth):
        return tuple(self.node(depth) for _ in range(self.count()))

    def node(self, depth=0):
        if depth > 200:
            raise Error('binary expression nesting too deep')
        d = depth + 1
        c = self.byte()
        if 0x40 <= c < 0x60:
            return n('var', c-0x40)
        if 0x60 <= c < 0x80:
            return n('int', c-0x60-8)
        if c in (0x80,0x81):
            return n('bool', c==0x81)
        if not 1 <= c <= len(OPS):
            raise Error('invalid opcode')
        op = OPS[c-1]
        if op == 'int':
            v = self.var()
            return n(op, (v >> 1) ^ -(v & 1))
        if op == 'float':
            return n(op, struct.unpack('<d', self.read(8))[0])
        if op == 'bool':
            v = self.byte()
            if v > 1: raise Error('invalid boolean')
            return n(op, bool(v))
        if op == 'var':
            return n(op, self.var(MAX_ID))
        if op in ('call','sys'):
            return n(op, self.var(MAX_ID), self.list(d))
        if op=='bytes':
            try:return n(op,self.read(self.var(MAX_BYTES)).decode('utf-8'))
            except UnicodeError:raise Error('invalid UTF-8 binary string') from None
        if op == 'foreign':
            from foreign_abi import MAX_NAME
            try: return n(op, *(self.read(self.var(MAX_NAME)).decode('ascii') for _ in range(2)))
            except UnicodeError: raise Error('invalid ASCII foreign name') from None
        if op=='array_new':return n(op,self.typ(extended=True),self.node(d))
        if op=='record_new':return n(op,self.typ(extended=True),self.list(d))
        if op=='element_set':return n(op,self.node(d),self.node(d),self.node(d))
        if op=='element':return n(op,self.node(d),self.node(d))
        if op == 'cast':
            return n(op, self.typ(), self.node(d))
        if op == 'decl':
            return n(op, self.var(MAX_ID), self.typ(True,extended=True), self.node(d))
        if op == 'set':
            return n(op, self.var(MAX_ID), self.node(d))
        if op == 'block':
            return n(op, self.list(d))
        arity = 2 if op in BIN or op == 'while' else 3 if op == 'if' else 1
        return n(op, *(self.node(d) for _ in range(arity)))

    def program(self):
        fs = []
        for _ in range(self.count()):
            fid, header = self.var(MAX_ID), self.byte()
            if header==0:
                argc=self.var(min(100000,len(self.data)-self.i));ret=self.typ(extended=True)
                args=[self.typ(extended=True) for _ in range(argc)]
                if not (agg.aggregate(ret) or any(agg.aggregate(t) for t in args)):raise Error('noncanonical extended signature')
                fs.append(Fn(fid,agg.args_type(args),ret,self.node()));continue
            retcode, flag, argc = header&3, bool(header&4), header>>3
            if retcode == 0:
                raise Error('invalid return type code')
            if argc == 31:
                argc = self.var(100000)
                if argc < 31:
                    raise Error('noncanonical argument count')
            args=self.scalar_signature(argc)
            fs.append(Fn(fid, ''.join(args), TYPES[retcode-1], self.node(), flag))
        if self.i != len(self.data):
            raise Error('unexpected trailing binary data')
        return fs

def parse_bytes(data):
    if len(data) > MAX_BYTES:
        raise Error('input exceeds 16 MiB')
    src = None
    if data.startswith(MAGIC):
        fs = Reader(data).program()
    else:
        try:
            src = data.decode('utf-8')
        except UnicodeError:
            raise Error('unknown binary format or invalid UTF-8') from None
        fs = Parser(src).program()
    return fs, src

def load(path,check=True,ownership='manual'):
    if Path(path).suffix=='.nproj':
        from niral_project import Project
        return Project(sys.modules[__name__],path).linked(ownership,check=check),None
    fs,src=parse_bytes(Path(path).read_bytes())
    if check:Checker(fs).check(ownership)
    return fs,src

def fmt(x, parent=0):
    op, a = x.op, x.a
    if op == 'int':
        s = str(a[0])
        return '(' + s + ')' if a[0] < 0 and parent > 6 else s
    if op == 'float':
        return repr(a[0])
    if op == 'bool':
        return 'T' if a[0] else 'F'
    if op == 'var':
        return '$'+str(a[0])
    if op=='bytes':return json.dumps(a[0],ensure_ascii=True)
    if op == 'foreign': return 'extern(' + ','.join(map(json.dumps,a)) + ')'
    if op=='import_call':return a[0]+'.'+a[1]+('.'+a[2] if a[2] else '')+'('+','.join(fmt(y) for y in a[3])+')'
    if op in ('call','sys'):
        return ('@' if op=='call' else 'x')+str(a[0])+'('+','.join(fmt(y) for y in a[1])+')'
    if op=='array_new':return a[0]+'('+fmt(a[1])+')'
    if op=='record_new':return a[0]+'('+','.join(fmt(y) for y in a[1])+')'
    if op=='element':return fmt(a[0],8)+'['+fmt(a[1])+']'
    if op=='element_set':return fmt(a[0],8)+'['+fmt(a[1])+']='+fmt(a[2])+';'
    if op in ('length','release'):return ('l' if op=='length' else 'f')+'('+fmt(a[0])+')'
    if op == 'cast':
        return a[0]+'('+fmt(a[1])+')'
    if op == 'sqrt':return 's('+fmt(a[0])+')'
    if op in ('neg','not'):
        s=('-' if op == 'neg' else '!')+'('+fmt(a[0])+')'
        return '('+s+')' if parent>7 else s
    if op in BIN:
        p = PREC[op]
        s = fmt(a[0], p)+op+fmt(a[1], p+1)
        return '('+s+')' if p < parent else s
    if op == 'block':
        return '{'+''.join(fmt(s) for s in a[0])+'}'
    if op == 'decl':
        return f'${a[0]}:{a[1]}={fmt(a[2])};'
    if op == 'set':
        return f'${a[0]}={fmt(a[1])};'
    if op in ('return','print','callstmt'):
        return {'return':'^','print':'!','callstmt':''}[op]+fmt(a[0])+';'
    if op == 'if':
        return '?'+fmt(a[0])+fmt(a[1])+(':'+fmt(a[2]) if a[2].a[0] else '')
    if op == 'while':
        return '~'+fmt(a[0])+fmt(a[1])
    raise Error('cannot format '+op)

def sig(f):
    return f'&{f.id}' if f.test else f"@{f.id}({''.join(f.args)}){f.ret}"
def fmtfn(f):
    return sig(f)+('' if f.body.op == 'block' else '=')+fmt(f.body)
def digest(f):
    return hashlib.sha256(encfn(f)).hexdigest()

# C11 backend. Int add/sub/mul wrap via unsigned arithmetic and a signed
# bit-preserving conversion. Divide by zero and out-of-range d->i trap.
RUNTIME = r'''
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
#include <string.h>
#include <math.h>
static inline void nr_trap(const char *m) { fprintf(stderr,"Niral trap: %s\n",m); exit(70); }
static inline int64_t nr_signed(uint64_t v){ int64_t r; memcpy(&r,&v,sizeof r); return r; }
static inline int64_t nr_add(int64_t a,int64_t b){return nr_signed((uint64_t)a+(uint64_t)b);}
static inline int64_t nr_sub(int64_t a,int64_t b){return nr_signed((uint64_t)a-(uint64_t)b);}
static inline int64_t nr_mul(int64_t a,int64_t b){return nr_signed((uint64_t)a*(uint64_t)b);}
static inline int64_t nr_neg(int64_t a){return nr_sub(0,a);}
static inline int64_t nr_div(int64_t a,int64_t b){if(!b)nr_trap("division by zero");if(a==INT64_MIN&&b==-1)nr_trap("division overflow");return a/b;}
static inline int64_t nr_mod(int64_t a,int64_t b){if(!b)nr_trap("remainder by zero");if(a==INT64_MIN&&b==-1)return 0;return a%b;}
static inline int64_t nr_dtoi(double v){if(!isfinite(v)||v < -0x1p63||v>=0x1p63)nr_trap("float to integer out of range");return (int64_t)v;}
'''
CTYPE = {'i':'int64_t','b':'bool','d':'double'}
INTOPS = {'+':'nr_add','-':'nr_sub','*':'nr_mul','/':'nr_div','%':'nr_mod'}

class Generator:
    # Sequenced temporaries preserve left-to-right evaluation even for calls
    # that print. Short-circuit operands are emitted inside a C branch.
    def __init__(self, fs, tests=False):
        if any(f.body.op == 'foreign' for f in fs):
            raise Error('foreign imports require the direct native Linux x64 backend; C emission is unsupported')
        self.fs = agg.lower(fs,Checker)
        self.tests = tests
        self.lines = []
        self.depth = 0
        self.temp = 0

    def line(self,s):
        self.lines.append('  '*self.depth+s)

    def tmp(self, ty, value):
        self.temp += 1
        t = 'q'+str(self.temp)
        self.line(f'{CTYPE[ty]} {t} = {value};')
        return t

    def expr(self, x):
        op,a = x.op,x.a
        if op == 'int':
            v = a[0]
            return 'INT64_MIN' if v == MIN_I else ('(-INT64_C('+str(-v)+'))' if v < 0 else 'INT64_C('+str(v)+')')
        if op == 'float':
            return a[0].hex()
        if op == 'bool':
            return 'true' if a[0] else 'false'
        if op == 'var':
            # Snapshot variable before evaluating another operand.
            return self.tmp(x.typ, 'v'+str(a[0]))
        if op=='bytes':
            raw=a[0].encode('utf-8');lit=','.join(str(b) for b in raw) or '0'
            return self.tmp('i',f'nr_literal((const unsigned char[]){{{lit}}},{len(raw)})')
        if op=='sys':
            vals=[self.expr(y) for y in a[1]]
            return self.tmp(x.typ,f'nr_x{a[0]}('+','.join(vals)+')')
        if op == 'call':
            vals = [self.expr(y) for y in a[1]]
            return self.tmp(x.typ, f'n{a[0]}('+','.join(vals)+')')
        if op == 'cast':
            val = self.expr(a[1])
            code = f'nr_dtoi({val})' if x.typ == 'i' and a[1].typ == 'd' else f'({CTYPE[x.typ]})({val})'
            return self.tmp(x.typ, code)
        if op == 'sqrt':
            return self.tmp('d',f'sqrt({self.expr(a[0])})')
        if op in ('neg','not'):
            val = self.expr(a[0])
            code = f'nr_neg({val})' if op == 'neg' and x.typ == 'i' else ('-' if op == 'neg' else '!')+val
            return self.tmp(x.typ, code)
        if op in ('&&','||'):
            l = self.expr(a[0])
            result = self.tmp('b', l)
            cond = result if op == '&&' else '!'+result
            self.line(f'if ({cond}) {{')
            self.depth += 1
            r = self.expr(a[1])
            self.line(f'{result} = {r};')
            self.depth -= 1
            self.line('}')
            return result
        if op in BIN:
            l = self.expr(a[0])
            r = self.expr(a[1])
            code = f'{INTOPS[op]}({l},{r})' if x.typ == 'i' and op in INTOPS else f'({l} {op} {r})'
            return self.tmp(x.typ, code)
        raise Error('cannot emit expression '+op)

    def block_content(self, b):
        for s in b.a[0]:
            op,a = s.op,s.a
            if op == 'decl':
                v = self.expr(a[2])
                self.line(f'{CTYPE[s.typ]} v{a[0]} = {v};')
            elif op == 'set':
                v = self.expr(a[1])
                self.line(f'v{a[0]} = {v};')
            elif op == 'return':
                v = self.expr(a[0])
                self.line(f'return {v};')
            elif op == 'print':
                v = self.expr(a[0]); ty = a[0].typ
                code = f'printf("%" PRId64 "\\n", {v});' if ty == 'i' else f'printf("%.17g\\n", {v});' if ty == 'd' else f'puts({v} ? "true" : "false");'
                self.line(code)
            elif op == 'callstmt':
                v = self.expr(a[0])
                self.line('(void)'+v+';')
            elif op == 'if':
                cond = self.expr(a[0])
                self.line(f'if ({cond}) {{')
                self.depth += 1
                self.block_content(a[1])
                self.depth -= 1
                self.line('} else {')
                self.depth += 1
                self.block_content(a[2])
                self.depth -= 1
                self.line('}')
            elif op == 'while':
                self.line('while (true) {')
                self.depth += 1
                cond = self.expr(a[0])
                self.line(f'if (!({cond})) break;')
                self.line('{')
                self.depth += 1
                self.block_content(a[1])
                self.depth -= 1
                self.line('}')
                self.depth -= 1
                self.line('}')
            elif op == 'block':
                self.line('{')
                self.depth += 1
                self.block_content(s)
                self.depth -= 1
                self.line('}')
            else:
                raise Error('cannot emit statement '+op)

    def fsig(self,f):
        return f'static {CTYPE[f.ret]} n{f.id}('+(','.join(CTYPE[t]+' v'+str(i) for i,t in enumerate(f.args)) or 'void')+')'

    def generate(self):
        parallel=next((x.a[0] for f in self.fs for x in walk(f.body) if is_map(x)),None)
        if parallel is not None:
            raise Error(f'x{parallel} parallel map requires the direct Linux x64 backend (glibc 2.34+); no C fallback')
        self.lines.append(RUNTIME)
        uses_runtime=any(x.op in ('sys','bytes') for f in self.fs for x in walk(f.body))
        if uses_runtime:self.lines.append(C_RUNTIME)
        for f in self.fs:
            self.line(self.fsig(f)+';')
        for f in self.fs:
            self.line(self.fsig(f)+' {')
            self.depth = 1
            self.temp = 0
            if f.body.op == 'block':
                self.block_content(f.body)
            else:
                val = self.expr(f.body)
                self.line('return '+val+';')
            self.depth = 0
            self.line('}')
        self.line('int main(int argc,char **argv) {' if uses_runtime else 'int main(void) {')
        self.depth = 1
        if uses_runtime:self.line('nr_argc=argc;nr_argv=argv;')
        if self.tests:
            tests = [f for f in self.fs if f.test]
            if not tests:
                raise Error('no tests; define &ID=boolean_expression')
            self.line('int failures=0;')
            for f in tests:
                self.line(f'if (n{f.id}()) puts("PASS &{f.id}"); else {{ puts("FAIL &{f.id}"); failures++; }}')
            self.line(f'printf("%d/{len(tests)} passed\\n", {len(tests)}-failures);')
            self.line('return failures != 0;')
        else:
            if not any(f.id == 0 for f in self.fs):
                raise Error('missing entry function @0()i')
            self.line('int64_t status = n0();')
            self.line('if(status < 0 || status > 255) nr_trap("exit status out of range");')
            self.line('return (int)status;')
        self.depth = 0
        self.line('}')
        return '\n'.join(self.lines)+'\n'

def walk(x):
    yield x
    for a in x.a:
        if isinstance(a,Node):
            yield from walk(a)
        elif isinstance(a,tuple):
            for b in a:
                if isinstance(b,Node):
                    yield from walk(b)

def make_index(fs):
    rows = {};runtime_calls={}
    for f in fs:
        nodes = list(walk(f.body))
        runtime_calls[f.id]={fid for x in nodes if (fid:=callee_id(x)) is not None}
        rows[f.id] = {'id':f.id,'signature':sig(f),'test':f.test,'sha256':digest(f),
                      'calls':sorted(runtime_calls[f.id]|set(f.vector_inline_deps)),
                      'prints':any(x.op=='print' or x.op=='sys' and x.a[0] in (12,15) for x in nodes),
                      'runtime_ops':sorted({x.a[0] for x in nodes if x.op=='sys'}.union(*(agg.runtime_ops(x) for x in nodes))),
                      'allocates_literals':any(x.op=='bytes' for x in nodes),
                      'binary_bytes':len(encfn(f))}
        if f.vector_ret:rows[f.id]['named_vector_result']=f.vector_ret
        if f.vector_inline_deps:rows[f.id]['source_inlined_vectors']=list(f.vector_inline_deps)
        if f.generic:
            element, local_ids, source_hash = f.generic
            rows[f.id]['generic'] = {'element':element, 'local_ids':dict(local_ids), 'source_sha256':source_hash}
        if f.named:
            alias,variant,source_hash=f.named
            rows[f.id]['named']={'alias':alias+('.'+variant if alias and variant else ''),'source_sha256':source_hash}
        if f.body.op == 'foreign':
            from foreign_abi import signature
            rows[f.id]['foreign_import'] = signature(f)
    for row in rows.values():
        row['may_print'] = row['prints'] or 'foreign_import' in row
        row['may_use_runtime']=bool(row['runtime_ops'] or row['allocates_literals'] or 'foreign_import' in row)
    changed = True
    while changed:
        changed = False
        for row in rows.values():
            if not row['may_print'] and any(rows[c]['may_print'] for c in runtime_calls[row['id']]):
                row['may_print'] = changed = True
            if not row['may_use_runtime'] and any(rows[c]['may_use_runtime'] for c in runtime_calls[row['id']]):
                row['may_use_runtime'] = changed = True
    for row in rows.values():
        row['called_by'] = sorted(r['id'] for r in rows.values() if row['id'] in r['calls'])
    return rows

def atomic(path,data):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.'+path.name+'.',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data)
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def compile_c_backend(fs, out, cc=None, opt='2', tests=False):
    out = Path(out).absolute()
    code = Generator(fs,tests).generate()
    out.parent.mkdir(parents=True,exist_ok=True)
    cmd = shlex.split(cc or os.environ.get('CC','cc'))
    if not cmd:
        raise Error('empty C compiler command')
    with tempfile.TemporaryDirectory(prefix='.niral-',dir=out.parent) as d:
        src = Path(d)/'program.c'; dst = Path(d)/('program.exe' if os.name=='nt' else 'program')
        src.write_text(code,encoding='utf-8')
        try:
            p = subprocess.run(cmd+['-std=c11','-O'+opt,str(src),'-o',str(dst),'-lm'],capture_output=True,text=True)
        except FileNotFoundError:
            raise Error('C compiler not found; install GCC or Clang or set CC') from None
        if p.returncode:
            raise Error('native compiler failed:\n'+p.stderr)
        os.replace(dst,out)

def compile_native(fs, out, cc=None, opt='3', tests=False, backend='native', target=None, freestanding=False, *, allow_ffi=(), inline_buffers=True, hoist_buffer_ranges=True, register_arithmetic=True, prove_division_ranges=False, prove_indexed_records=False, bind_reused_args=True, split_slots=True, exact_fp_scales=True, hoist_loop_values=True, eager_buffer_descriptors=True, packed_bytes=True, packed_doubles=True, ordered_dots=True, row_tiles=True, array_streams=True, batch_workers=1, batch_min_records=0, schedule_float_inlines=True, induction_tables=True, polynomial_loops=True, packed_reductions=True, bounded_reciprocals=True, extra_fp_registers=True, local_lane_simd=True, small_select_loops=True, integer_affine_sharing=True, cached_field_spans=True, scheduled_quotient_trees=True, branchless_integer_updates=True, direct_fp_memory=True, affine_streams=True, machine_spill_allocation=False, machine_value_dce=False, vector_chains=False):
    if backend=='c':
        if allow_ffi:raise Error('--allow-ffi requires the direct native backend')
        if batch_workers!=1 or batch_min_records:raise Error('parallel records require the direct native backend')
        if not packed_reductions:raise Error('--no-packed-reductions is for the direct native backend only')
        if not bounded_reciprocals:raise Error('--no-bounded-reciprocals is for the direct native backend only')
        if not extra_fp_registers:raise Error('--no-extra-fp-registers is for the direct native backend only')
        if not local_lane_simd:raise Error('--no-local-lane-simd is for the direct native backend only')
        if not small_select_loops:raise Error('--no-small-select-loops is for the direct native backend only')
        if not integer_affine_sharing:raise Error('--no-integer-affine-sharing is for the direct native backend only')
        if not cached_field_spans:raise Error('--no-cached-field-spans is for the direct native backend only')
        if not scheduled_quotient_trees:raise Error('--no-scheduled-quotient-trees is for the direct native backend only')
        if not branchless_integer_updates:raise Error('--no-branchless-integer-updates is for the direct native backend only')
        if not affine_streams:raise Error('--no-affine-streams is for the direct native backend only')
        if machine_spill_allocation:raise Error('--machine-spill-allocation is for the direct native backend only')
        if vector_chains:raise Error('--vector-chains is for the direct native backend only')
        if machine_value_dce:raise Error('--machine-value-dce is for the direct native backend only')
        if not direct_fp_memory:raise Error('--no-direct-fp-memory is for the direct native backend only')
        if not polynomial_loops:raise Error('--no-polynomial-loops is for the direct native backend only')
        if not induction_tables:raise Error('--no-induction-tables is for the direct native backend only')
        if not schedule_float_inlines:raise Error('--no-schedule-float-inlines is for the direct native backend only')
        if not row_tiles:raise Error('--no-row-tiles is for the direct native backend only')
        if not array_streams:raise Error('--no-array-streams is for the direct native backend only')
        if not ordered_dots:raise Error('--no-ordered-dots is for the direct native backend only')
        if not packed_doubles:raise Error('--no-packed-doubles is for the direct native backend only')
        if not packed_bytes:raise Error('--no-packed-bytes is for the direct native backend only')
        if not eager_buffer_descriptors:raise Error('--no-eager-buffer-descriptors is for the direct native backend only')
        if not hoist_loop_values:raise Error('--no-hoist-loop-values is for the direct native backend only')
        if not exact_fp_scales:raise Error('--no-exact-fp-scales is for the direct native backend only')
        if not split_slots:raise Error('--no-split-typed-slots is for the direct native backend only')
        if not bind_reused_args:raise Error('--no-bind-reused-args is for the direct native backend only')
        if prove_indexed_records:
            raise Error('--prove-indexed-records is for the direct native backend only')
        if prove_division_ranges:
            raise Error('--prove-division-ranges is for the direct native backend only')
        if not register_arithmetic:
            raise Error('--no-register-arithmetic is for the direct native backend only')
        if not hoist_buffer_ranges:
            raise Error('--no-hoist-buffer-ranges is for the direct native backend only')
        if not inline_buffers:
            raise Error('--no-inline-buffers is for the direct native backend only')
        if target is not None or freestanding:
            raise Error('--target and --freestanding are for the direct native backend only')
        return compile_c_backend(fs,out,cc,opt,tests)
    if cc is not None:
        raise Error('--cc is only used with --backend c')
    from native_x64 import generate
    code=generate(fs,target,tests,opt,freestanding,allow_ffi=allow_ffi,inline_buffers=inline_buffers,hoist_buffer_ranges=hoist_buffer_ranges,register_arithmetic=register_arithmetic,prove_division_ranges=prove_division_ranges,prove_indexed_records=prove_indexed_records,bind_reused_args=bind_reused_args,split_slots=split_slots,exact_fp_scales=exact_fp_scales,hoist_loop_values=hoist_loop_values,eager_buffer_descriptors=eager_buffer_descriptors,packed_bytes=packed_bytes,packed_doubles=packed_doubles,ordered_dots=ordered_dots,row_tiles=row_tiles,array_streams=array_streams,batch_workers=batch_workers,batch_min_records=batch_min_records,schedule_float_inlines=schedule_float_inlines,induction_tables=induction_tables,polynomial_loops=polynomial_loops,packed_reductions=packed_reductions,bounded_reciprocals=bounded_reciprocals,extra_fp_registers=extra_fp_registers,local_lane_simd=local_lane_simd,small_select_loops=small_select_loops,integer_affine_sharing=integer_affine_sharing,cached_field_spans=cached_field_spans,scheduled_quotient_trees=scheduled_quotient_trees,branchless_integer_updates=branchless_integer_updates,direct_fp_memory=direct_fp_memory,affine_streams=affine_streams,machine_spill_allocation=machine_spill_allocation,machine_value_dce=machine_value_dce,vector_chains=vector_chains)
    atomic(out,code)
    if os.name!='nt':
        os.chmod(out,0o755)

def replacement(original,expr,definition):
    if original.generic:
        raise Error('cannot patch a single specialization: use --definition with the complete generic template')
    if expr is not None:
        if original.body.op=='block':
            raise Error('expression patch requires expression-bodied function; use --definition')
        patch=Parser(sig(original)+'='+expr).program()
    else:
        patch=Parser(definition).program()
    if len(patch)!=1 or patch[0].generic or patch[0].named or patch[0].id!=original.id or patch[0].test!=original.test:
        raise Error('patch must contain exactly one matching stable ID and kind')
    return patch[0]

def cli(language_name='Niral'):
    compiler_label='Star Thought optimizing reference compiler' if language_name=='Cicada' else 'optimizing reference compiler'
    p = argparse.ArgumentParser(description=f'{language_name} v0.7: {compiler_label} and native self-hosting bootstrap')
    p.add_argument('--version',action='version',version=f'{language_name} 0.7')
    sub = p.add_subparsers(dest='cmd',required=True)
    a=sub.add_parser('lock', help='snapshot exact vendored dependencies after review; never downloads or installs')
    a.add_argument('--target',choices=('native','wasm'),default='native',help='target declaration checks before writing a package lock (no host access is granted)')
    a.add_argument('file', help='an .nproj project with an explicit packages object')
    for name in ('check','index','stats'):
        a=sub.add_parser(name); a.add_argument('file')
        a.add_argument('--lib',action='append',default=[])
        if name=='index':
            a.add_argument('--tiny',action='store_true')
            a.add_argument('--symbols',action='append',default=[],help='optional JSON symbol notes; repeat for libraries')
            a.add_argument('--query',help='search the supplied symbol notes')
            a.add_argument('--limit',type=int,help='maximum symbol search results (default 3)')
    a=sub.add_parser('gpu-kernel',help='compile one checked x23 kernel (not the whole host program) for Vulkan 1.1')
    a.add_argument('file');a.add_argument('kernel',help='numeric ID or qualified project export');a.add_argument('-o','--output',required=True)
    a.add_argument('--format',choices=['spirv','glsl','header'],default='spirv');a.add_argument('--lib',action='append',default=[])
    a=sub.add_parser('gpu-shader',help='compile a checked scalar vertex or fragment entry for Vulkan 1.1 graphics')
    a.add_argument('file');a.add_argument('entry',help='stable numeric @ID, standalone alias or qualified project export')
    a.add_argument('--stage',choices=('vertex','fragment'),required=True)
    a.add_argument('--profile',choices=('flat','material'),default='flat',help='flat color ABI or material UV/normal and one sampled texture ABI')
    a.add_argument('--precision',choices=('f32','f64'),required=True,help='explicit shader arithmetic profile; graphics inputs/outputs are f32 in both modes')
    a.add_argument('-o','--output',required=True);a.add_argument('--format',choices=('spirv','glsl','header'),default='spirv')
    a.add_argument('--lib',action='append',default=[])
    a=sub.add_parser('gpu-image',help='compile a checked portable 2D per-pixel kernel for Vulkan 1.1 compute')
    a.add_argument('file');a.add_argument('entry',help='stable numeric @ID, standalone alias or qualified project export')
    a.add_argument('--precision',choices=('f32','f64'),required=True,help='explicit shader arithmetic profile; scene and RGBA boundary f32')
    a.add_argument('--scene-count',type=int,required=True,help='exact number of read-only f32 scene entries (0..1048576)')
    a.add_argument('-o','--output',required=True);a.add_argument('--format',choices=('spirv','glsl','header'),default='spirv')
    a.add_argument('--lib',action='append',default=[])
    a=sub.add_parser('opt-report');a.add_argument('file');a.add_argument('-O',choices=['0','1','2','3','s'],default='3');a.add_argument('--target',choices=['linux-x64','windows-x64']);a.add_argument('--tests',action='store_true')
    a.add_argument('--lib',action='append',default=[])
    a.add_argument('--no-inline-buffers',action='store_true',help='keep native buffer helpers as calls at -O3')
    a.add_argument('--no-hoist-buffer-ranges',action='store_true',help='keep per-access buffer metadata validation at -O3')
    a.add_argument('--no-register-arithmetic',action='store_true',help='disable the additional -O3 integer register scheduling pass')
    a.add_argument('--no-exact-fp-scales', action='store_true', help='retain binary64 division by exactly invertible constants at native -O3')
    a.add_argument('--no-hoist-loop-values', action='store_true', help='keep arithmetic integer loop bounds inside their loops at Linux native -O3')
    a.add_argument('--no-packed-bytes',action='store_true',help='disable packed SSE2 for proved byte record loops')
    a.add_argument('--no-packed-doubles',action='store_true',help='disable packed SSE2 for independent binary64 record arithmetic')
    a.add_argument('--no-row-tiles',action='store_true',help='disable independent row tiling in ordered matrix reductions')
    a.add_argument('--no-array-streams',action='store_true',help='disable checked multi-buffer elementwise SIMD')
    a.add_argument('--batch-workers',type=int,default=1,help='opt in to parallel independent record loops (1..64)')
    a.add_argument('--batch-min-records',type=int,default=0,help='minimum records for dispatch; 0 chooses the work estimate')
    a.add_argument('--no-ordered-dots',action='store_true',help='disable proving contiguous binary64 dot-product spans')
    a.add_argument('--no-schedule-float-inlines',action='store_true',help='disable register scheduling for literal operands and straight-line inlined floating helpers')
    a.add_argument('--no-induction-tables',action='store_true',help='disable read-only value tables for exact, small integer inductions')
    a.add_argument('--no-bounded-reciprocals',action='store_true',help='disable exact range-proved short integer reciprocals')
    a.add_argument('--no-extra-fp-registers',action='store_true',help='disable borrowing volatile XMM locals in hot scalar leaf functions')
    a.add_argument('--no-local-lane-simd',action='store_true',help='disable persistent packed SSE2 for independent paired local floating loops')
    a.add_argument('--no-small-select-loops',action='store_true',help='disable bounded integer loop specialization for index-dependent conditions')
    a.add_argument('--no-integer-affine-sharing',action='store_true',help='disable residual integer specialization and shared affine bases')
    a.add_argument('--no-cached-field-spans',action='store_true',help='disable shared bounds checks for nearby fields in stable buffer loops')
    a.add_argument('--no-scheduled-quotient-trees',action='store_true',help='disable register scheduling of pure arithmetic trees with wide constant division')
    a.add_argument('--no-branchless-integer-updates',action='store_true',help='disable conditional wrapping integer updates for checked buffer fields')
    a.add_argument('--no-direct-fp-memory',action='store_true',help='disable direct XMM checked binary64 loads and stores')
    a.add_argument('--no-affine-streams',action='store_true',help='disable guarded affine pointer induction for binary64 memory loops')
    a.add_argument('--machine-spill-allocation',action='store_true',help='experimental CFG-aware physical register allocation of scalar spills (Linux x64 O3 only; off by default)')
    a.add_argument('--vector-chains',action='store_true',help='pack independent straight-line binary64 arithmetic chains (experimental Linux x64 O3)')
    a.add_argument('--machine-value-dce',action='store_true',help='experimental machine CFG raw-value propagation and dead bit moves/stores (Linux x64 O3; off by default)')
    a.add_argument('--no-polynomial-loops',action='store_true',help='disable exact linear and quadratic forward differences in bounded numeric loops')
    a.add_argument('--no-packed-reductions',action='store_true',help='disable paired SSE2 reductions of proved bounded numeric streams')
    a.add_argument('--no-eager-buffer-descriptors',action='store_true', help='keep lazy buffer descriptor checks in native -O3 byte loops')
    a.add_argument('--no-split-typed-slots', action='store_true', help='disable separation of differently typed, disjoint locals at native -O3')
    a.add_argument('--no-bind-reused-args',action='store_true',help='keep calls when a small expression helper would repeat a computed argument at -O3')
    a.add_argument('--prove-division-ranges',action='store_true',help='experiment: omit proved-redundant division checks and use proved u32 operands on Linux x64 at -O2/-O3')
    a.add_argument('--prove-indexed-records',action='store_true',help='experiment: hoist checks for affine record maps on Linux x64 at -O3')
    for name in ('pack','unpack','emit-c','build'):
        a=sub.add_parser(name); a.add_argument('file'); a.add_argument('-o','--output',required=True);a.add_argument('--lib',action='append',default=[])
        if name=='build':
            a.add_argument('--cc'); a.add_argument('-O',choices=['0','1','2','3','s'],default='3'); a.add_argument('--backend',choices=['native','c'],default='native'); a.add_argument('--target',choices=['linux-x64','windows-x64']); a.add_argument('--freestanding',action='store_true')
            a.add_argument('--no-inline-buffers',action='store_true',help='keep native buffer helpers as calls at -O3')
            a.add_argument('--no-hoist-buffer-ranges',action='store_true',help='keep per-access buffer metadata validation at -O3')
            a.add_argument('--no-register-arithmetic',action='store_true',help='disable the additional -O3 integer register scheduling pass')
            a.add_argument('--no-exact-fp-scales', action='store_true', help='retain binary64 division by exactly invertible constants at native -O3')
            a.add_argument('--no-hoist-loop-values', action='store_true', help='keep arithmetic integer loop bounds inside their loops at Linux native -O3')
            a.add_argument('--no-packed-bytes',action='store_true',help='disable packed SSE2 for proved byte record loops')
            a.add_argument('--no-packed-doubles',action='store_true',help='disable packed SSE2 for independent binary64 record arithmetic')
            a.add_argument('--no-row-tiles',action='store_true',help='disable independent row tiling in ordered matrix reductions')
            a.add_argument('--no-array-streams',action='store_true',help='disable checked multi-buffer elementwise SIMD')
            a.add_argument('--batch-workers',type=int,default=1,help='opt in to parallel independent record loops (1..64)')
            a.add_argument('--batch-min-records',type=int,default=0,help='minimum records for dispatch; 0 chooses the work estimate')
            a.add_argument('--no-ordered-dots',action='store_true',help='disable proving contiguous binary64 dot-product spans')
            a.add_argument('--no-schedule-float-inlines',action='store_true',help='disable register scheduling for literal operands and straight-line inlined floating helpers')
            a.add_argument('--no-induction-tables',action='store_true',help='disable read-only value tables for exact, small integer inductions')
            a.add_argument('--no-bounded-reciprocals',action='store_true',help='disable exact range-proved short integer reciprocals')
            a.add_argument('--no-extra-fp-registers',action='store_true',help='disable borrowing volatile XMM locals in hot scalar leaf functions')
            a.add_argument('--no-local-lane-simd',action='store_true',help='disable persistent packed SSE2 for independent paired local floating loops')
            a.add_argument('--no-small-select-loops',action='store_true',help='disable bounded integer loop specialization for index-dependent conditions')
            a.add_argument('--no-integer-affine-sharing',action='store_true',help='disable residual integer specialization and shared affine bases')
            a.add_argument('--no-cached-field-spans',action='store_true',help='disable shared bounds checks for nearby fields in stable buffer loops')
            a.add_argument('--no-scheduled-quotient-trees',action='store_true',help='disable register scheduling of pure arithmetic trees with wide constant division')
            a.add_argument('--no-branchless-integer-updates',action='store_true',help='disable conditional wrapping integer updates for checked buffer fields')
            a.add_argument('--no-direct-fp-memory',action='store_true',help='disable direct XMM checked binary64 loads and stores')
            a.add_argument('--no-affine-streams',action='store_true',help='disable guarded affine pointer induction for binary64 memory loops')
            a.add_argument('--machine-spill-allocation',action='store_true',help='experimental CFG-aware physical register allocation of scalar spills (Linux x64 O3 only; off by default)')
            a.add_argument('--vector-chains',action='store_true',help='pack independent straight-line binary64 arithmetic chains (experimental Linux x64 O3)')
            a.add_argument('--machine-value-dce',action='store_true',help='experimental machine CFG raw-value propagation and dead bit moves/stores (Linux x64 O3; off by default)')
            a.add_argument('--no-polynomial-loops',action='store_true',help='disable exact linear and quadratic forward differences in bounded numeric loops')
            a.add_argument('--no-packed-reductions',action='store_true',help='disable paired SSE2 reductions of proved bounded numeric streams')
            a.add_argument('--no-eager-buffer-descriptors',action='store_true', help='keep lazy buffer descriptor checks in native -O3 byte loops')
            a.add_argument('--no-split-typed-slots', action='store_true', help='disable separation of differently typed, disjoint locals at native -O3')
            a.add_argument('--no-bind-reused-args',action='store_true',help='keep calls when a small expression helper would repeat a computed argument at -O3')
            a.add_argument('--prove-division-ranges',action='store_true',help='experiment: omit proved-redundant division checks and use proved u32 operands on Linux x64 at -O2/-O3')
            a.add_argument('--prove-indexed-records',action='store_true',help='experiment: hoist checks for affine record maps on Linux x64 at -O3')
    for name in ('run','test'):
        a=sub.add_parser(name); a.add_argument('file'); a.add_argument('--cc'); a.add_argument('-O',choices=['0','1','2','3','s'],default='3'); a.add_argument('--backend',choices=['native','c'],default='native')
        a.add_argument('--lib',action='append',default=[]);a.add_argument('--arg',action='append',default=[])
        a.add_argument('--no-inline-buffers',action='store_true',help='keep native buffer helpers as calls at -O3')
        a.add_argument('--no-hoist-buffer-ranges',action='store_true',help='keep per-access buffer metadata validation at -O3')
        a.add_argument('--no-register-arithmetic',action='store_true',help='disable the additional -O3 integer register scheduling pass')
        a.add_argument('--no-exact-fp-scales', action='store_true', help='retain binary64 division by exactly invertible constants at native -O3')
        a.add_argument('--no-hoist-loop-values', action='store_true', help='keep arithmetic integer loop bounds inside their loops at Linux native -O3')
        a.add_argument('--no-packed-bytes',action='store_true',help='disable packed SSE2 for proved byte record loops')
        a.add_argument('--no-packed-doubles',action='store_true',help='disable packed SSE2 for independent binary64 record arithmetic')
        a.add_argument('--no-row-tiles',action='store_true',help='disable independent row tiling in ordered matrix reductions')
        a.add_argument('--no-array-streams',action='store_true',help='disable checked multi-buffer elementwise SIMD')
        a.add_argument('--batch-workers',type=int,default=1,help='opt in to parallel independent record loops (1..64)')
        a.add_argument('--batch-min-records',type=int,default=0,help='minimum records for dispatch; 0 chooses the work estimate')
        a.add_argument('--no-ordered-dots',action='store_true',help='disable proving contiguous binary64 dot-product spans')
        a.add_argument('--no-schedule-float-inlines',action='store_true',help='disable register scheduling for literal operands and straight-line inlined floating helpers')
        a.add_argument('--no-induction-tables',action='store_true',help='disable read-only value tables for exact, small integer inductions')
        a.add_argument('--no-bounded-reciprocals',action='store_true',help='disable exact range-proved short integer reciprocals')
        a.add_argument('--no-extra-fp-registers',action='store_true',help='disable borrowing volatile XMM locals in hot scalar leaf functions')
        a.add_argument('--no-local-lane-simd',action='store_true',help='disable persistent packed SSE2 for independent paired local floating loops')
        a.add_argument('--no-small-select-loops',action='store_true',help='disable bounded integer loop specialization for index-dependent conditions')
        a.add_argument('--no-integer-affine-sharing',action='store_true',help='disable residual integer specialization and shared affine bases')
        a.add_argument('--no-cached-field-spans',action='store_true',help='disable shared bounds checks for nearby fields in stable buffer loops')
        a.add_argument('--no-scheduled-quotient-trees',action='store_true',help='disable register scheduling of pure arithmetic trees with wide constant division')
        a.add_argument('--no-branchless-integer-updates',action='store_true',help='disable conditional wrapping integer updates for checked buffer fields')
        a.add_argument('--no-direct-fp-memory',action='store_true',help='disable direct XMM checked binary64 loads and stores')
        a.add_argument('--no-affine-streams',action='store_true',help='disable guarded affine pointer induction for binary64 memory loops')
        a.add_argument('--machine-spill-allocation',action='store_true',help='experimental CFG-aware physical register allocation of scalar spills (Linux x64 O3 only; off by default)')
        a.add_argument('--vector-chains',action='store_true',help='pack independent straight-line binary64 arithmetic chains (experimental Linux x64 O3)')
        a.add_argument('--machine-value-dce',action='store_true',help='experimental machine CFG raw-value propagation and dead bit moves/stores (Linux x64 O3; off by default)')
        a.add_argument('--no-polynomial-loops',action='store_true',help='disable exact linear and quadratic forward differences in bounded numeric loops')
        a.add_argument('--no-packed-reductions',action='store_true',help='disable paired SSE2 reductions of proved bounded numeric streams')
        a.add_argument('--no-eager-buffer-descriptors',action='store_true', help='keep lazy buffer descriptor checks in native -O3 byte loops')
        a.add_argument('--no-split-typed-slots', action='store_true', help='disable separation of differently typed, disjoint locals at native -O3')
        a.add_argument('--no-bind-reused-args',action='store_true',help='keep calls when a small expression helper would repeat a computed argument at -O3')
        a.add_argument('--prove-division-ranges',action='store_true',help='experiment: omit proved-redundant division checks and use proved u32 operands on Linux x64 at -O2/-O3')
        a.add_argument('--prove-indexed-records',action='store_true',help='experiment: hoist checks for affine record maps on Linux x64 at -O3')
    a=sub.add_parser('inspect'); a.add_argument('file'); a.add_argument('id',help='numeric ID or name from --symbols'); a.add_argument('--deps',action='store_true'); a.add_argument('--tiny',action='store_true');a.add_argument('--lib',action='append',default=[])
    a.add_argument('--symbols',action='append',default=[],help='optional JSON symbol notes; repeat for libraries')
    a=sub.add_parser('edit-context',help='show the target, direct call sites and affected in-source tests')
    a.add_argument('file');a.add_argument('id',help='numeric ID or name from --symbols')
    a.add_argument('--symbols',action='append',default=[]);a.add_argument('--lib',action='append',default=[])
    a.add_argument('--tiny',action='store_true',help='render compact text instead of JSON')
    a.add_argument('--runnable',action='store_true',help='include full direct caller bodies and resolve all references')
    a=sub.add_parser('ai-context',help='compact checked snapshot, authored source and exact pinned API contracts')
    a.add_argument('file')
    a.add_argument('--also',action='append',default=[],help='another project root sharing this directory')
    a.add_argument('--target',action='append',default=[],help='stable ID, source alias or qualified project symbol')
    a.add_argument('--include',action='append',default=[],help='related stable function to include without marking it for edit')
    a.add_argument('--mode',choices=('auto','focused','whole','catalog','slice','slice-catalog','literal'),default='auto')
    a.add_argument('--library',choices=('interface','source'),default='interface')
    a.add_argument('--metric',choices=('bytes','o200k_base','cl100k_base'),default='bytes',
                   help='auto preflight metric; tokenizers are optional local dependencies')
    a.add_argument('--no-card',action='store_true',help='omit syntax reminder, not ownership/contract information')
    a.add_argument('--json',action='store_true',help='structured packet including exact patch provenance')
    a.add_argument('--model-payload',action='store_true',help='with --json, auto-select by semantic model_text size; host retains provenance')
    a.add_argument('--guide',choices=('compact','full'),help='model_text syntax reminder; --model-payload defaults to compact, otherwise full; human text unchanged')
    a.add_argument('--exact-inputs',action='store_true',help='audit all validated original input bytes as base64 JSON')
    a.add_argument('--expect-context',help='require the exact snapshot digest for follow-up retrieval')
    a=sub.add_parser('patch'); a.add_argument('file'); a.add_argument('id',help='numeric ID or qualified project symbol')
    a.add_argument('--expect',help='current function digest, or generic.source_sha256 for a shared template')
    a.add_argument('--expect-context',help='require the exact ai-context snapshot digest before patching')
    a.add_argument('--also',action='append',default=[],help='also validate these project roots for a context-bound patch')
    group=a.add_mutually_exclusive_group(required=True); group.add_argument('--expr'); group.add_argument('--definition')
    a.add_argument('--literal-only',action='store_true',help='checked --replace: change exactly one scalar numeric/bool literal, retain all other text and AST structure')
    group.add_argument('--replace', metavar='["OLD","NEW"]', help='replace one exact, unique token-aligned named-body fragment; requires both digests')
    for name in ('build','run','test','opt-report'):
        sub.choices[name].add_argument('--allow-ffi', action='append', default=[], metavar='SONAME:SYMBOL(ARGS)RET',
                                       help='trust one exact external C declaration; repeat per reviewed prototype')
    for command in sub.choices.values():
        if command in (sub.choices['gpu-shader'],sub.choices['gpu-image']):
            command.add_argument('--ownership',choices=('checked',),default='checked',help='GPU graphics/image shaders always validate checked ownership')
        else:
            command.add_argument('--ownership', choices=('manual','checked'), default='manual',
                                 help='check typed aggregate moves, borrows and explicit releases before lowering (default: manual)')
    args=p.parse_args()
    if args.cmd=='ai-context':
        from ai_context import run
        return run(sys.modules[__name__],args)
    libs=getattr(args,'lib',[])
    # Check the replacement, not the old ownership violation a patch may repair.
    initial_mode = 'manual' if args.cmd == 'patch' else args.ownership
    project=None
    if args.cmd == 'lock' and Path(args.file).suffix != '.nproj':
        raise Error('lock requires a .nproj project manifest')
    if args.cmd=='lock' and args.target=='wasm':
        import wasm_backend
        try: name,count=wasm_backend.lock_project(args.file)
        except wasm_backend.nr.Error as exc: raise Error(str(exc)) from None
        print(f'{name}: locked {count} local package(s)')
        return 0
    inputs={Path(path).resolve() for path in (args.file,*libs)}
    if any(Path(p).suffix=='.nproj' for p in libs):raise Error('a project cannot be added with --lib')
    if Path(args.file).suffix=='.nproj':
        if libs:raise Error('a project uses explicit imports; do not add --lib')
        from niral_project import Project
        project=Project(sys.modules[__name__],args.file,refresh_lock=args.cmd=='lock')
        if args.cmd=='patch' and args.ownership=='checked' and any(f.requires_checked for u in project.units.values() for f in u.fs.values()):
            initial_mode='checked'
        fs,src=project.linked(initial_mode),None
        inputs=project.paths
    else:
        if args.cmd=='patch' and args.ownership=='checked':
            fs,src=load(args.file,check=False)
            if any(f.requires_checked for f in fs):initial_mode='checked'
            if not libs:Checker(fs).check(initial_mode)
        else:
            fs,src=load(args.file,check=not libs,ownership=initial_mode)
    lib_sources={}
    if libs:
        for lib in libs:
            extra, library_text=load(lib,check=False)
            if any(f.script for f in extra):
                raise Error('implicit top-level script is only allowed in the primary input, not --lib')
            if args.cmd=='edit-context':
                lib_sources.update((f.id,library_text) for f in extra if f.generic or f.named)
            fs.extend(extra)
        Checker(fs).check(initial_mode)
    rows=make_index(fs) if args.cmd in ('index','inspect','edit-context') else None
    if project and rows is not None:
        for fid,row in rows.items():row['origin']=project.origin(fid)
    notes,names={},{}
    if rows is not None and args.symbols:
        from symbol_notes import load_notes
        notes,names=load_notes(args.symbols,fs)
        for fid,note in notes.items():rows[fid]['meaning']=note
    if args.cmd=='lock':
        project.packages.write()
        print(f'{project.packages.lock_path.name}: locked {len(project.packages.pins)} local package(s)')
    elif args.cmd=='check':
        suffix = ' (checked ownership)' if args.ownership == 'checked' else ''
        print(f'OK: {len(fs)} function(s)/test(s){suffix}')
    elif args.cmd=='index':
        if args.query is None:
            if args.limit is not None:raise Error('--limit requires --query')
            indexed=list(rows.values())
        else:
            if not args.symbols and not project and not any(f.named and f.named[0] for f in fs):
                raise Error('--query requires at least one --symbols file')
            limit=3 if args.limit is None else args.limit
            if not 1<=limit<=50:raise Error('--limit must be between 1 and 50')
            from symbol_notes import search_notes
            searchable=dict(notes)
            for f in fs:
                if f.named and f.named[0]:
                    label=f.named[0]+('.'+f.named[1] if f.named[1] else '')
                    old=searchable.get(f.id,{})
                    searchable[f.id]={**old,'name':' '.join((old.get('name',''),label))}
            if project:
                for fid,row in rows.items():
                    origin=row['origin'];n=notes.get(fid,{})
                    labels=[origin['module']+'.'+e for e in origin['exports']]
                    searchable[fid]={**n,'name':' '.join([n.get('name',''),*labels])}
            indexed=[rows[i] for i in search_notes(searchable,args.query,limit)]
        if args.tiny:
            for row in indexed:
                line=row['signature']+':'+','.join(map(str,row['calls']))+('!' if row['may_print'] or row['may_use_runtime'] else '')
                if row['id'] in notes:
                    from symbol_notes import label
                    if meaning:=label(notes[row['id']]):line+=' # '+meaning
                if 'named' in row and row['named']['alias']:line+=' # alias '+row['named']['alias']
                if project:line+=' # '+row['origin']['qualified']
                print(line)
        else:
            print(json.dumps({'format':1,'symbols':indexed},indent=2))
    elif args.cmd=='gpu-kernel':
        from gpu_kernel import compile_glsl,build_spirv,c_header
        args.kernel=project.select(args.kernel) if project else int(args.kernel,10)
        if Path(args.output).resolve() in inputs:
            raise Error('GPU output must not overwrite the input source')
        glsl=compile_glsl(fs,args.kernel,Error)
        data=glsl.encode('utf-8') if args.format=='glsl' else build_spirv(glsl,Error)
        atomic(args.output,c_header(data,args.kernel) if args.format=='header' else data)
    elif args.cmd=='gpu-shader':
        from graphics_shader import select_entry,compile_glsl,build_glsl_spirv,c_header
        selector=args.entry
        entry=project.select(selector.lstrip('@') if selector.startswith('@') and selector[1:].isdigit() else selector) if project else select_entry(fs,selector,Error)
        if any(f.id==entry and f.vector_ret for f in fs):raise Error('GPU entry requires an explicit scalar/record boundary, not an internal vector helper')
        if Path(args.output).resolve() in inputs:raise Error('GPU graphics output must not overwrite input source')
        glsl=compile_glsl(fs,entry,args.stage,args.precision,Error,profile=args.profile)
        data=glsl.encode('utf-8') if args.format=='glsl' else build_glsl_spirv(glsl,args.stage,args.precision,Error,profile=args.profile)
        atomic(args.output,c_header(data,entry,args.stage,args.precision,Error,profile=args.profile) if args.format=='header' else data)
    elif args.cmd=='gpu-image':
        from graphics_shader import select_entry
        from image_shader import compile_glsl,build_glsl_spirv,c_header
        selector=args.entry
        entry=project.select(selector.lstrip('@') if selector.startswith('@') and selector[1:].isdigit() else selector) if project else select_entry(fs,selector,Error)
        if any(f.id==entry and f.vector_ret for f in fs):raise Error('GPU entry requires an explicit scalar/record boundary, not an internal vector helper')
        if Path(args.output).resolve() in inputs:raise Error('GPU image output must not overwrite input source')
        glsl=compile_glsl(fs,entry,args.precision,args.scene_count,Error)
        data=glsl.encode('utf-8') if args.format=='glsl' else build_glsl_spirv(glsl,args.precision,Error)
        atomic(args.output,c_header(data,entry,args.precision,args.scene_count,Error) if args.format=='header' else data)
    elif args.cmd=='opt-report':
        from native_x64 import generate
        counters={}
        image=generate(fs,target=args.target,allow_ffi=args.allow_ffi,tests=args.tests,opt=args.O,report=counters,inline_buffers=not args.no_inline_buffers,hoist_buffer_ranges=not args.no_hoist_buffer_ranges,register_arithmetic=not args.no_register_arithmetic,prove_division_ranges=args.prove_division_ranges,prove_indexed_records=args.prove_indexed_records,bind_reused_args=not args.no_bind_reused_args,split_slots=not args.no_split_typed_slots,exact_fp_scales=not args.no_exact_fp_scales,hoist_loop_values=not args.no_hoist_loop_values,eager_buffer_descriptors=not args.no_eager_buffer_descriptors,packed_bytes=not args.no_packed_bytes,packed_doubles=not args.no_packed_doubles,ordered_dots=not args.no_ordered_dots,row_tiles=not args.no_row_tiles,array_streams=not args.no_array_streams,batch_workers=args.batch_workers,batch_min_records=args.batch_min_records,schedule_float_inlines=not args.no_schedule_float_inlines,induction_tables=not args.no_induction_tables,polynomial_loops=not args.no_polynomial_loops,packed_reductions=not args.no_packed_reductions,bounded_reciprocals=not args.no_bounded_reciprocals,extra_fp_registers=not args.no_extra_fp_registers,local_lane_simd=not args.no_local_lane_simd,small_select_loops=not args.no_small_select_loops,integer_affine_sharing=not args.no_integer_affine_sharing,cached_field_spans=not args.no_cached_field_spans,scheduled_quotient_trees=not args.no_scheduled_quotient_trees,branchless_integer_updates=not args.no_branchless_integer_updates,direct_fp_memory=not args.no_direct_fp_memory,affine_streams=not args.no_affine_streams,machine_spill_allocation=args.machine_spill_allocation,machine_value_dce=args.machine_value_dce,vector_chains=args.vector_chains)
        print(json.dumps({'optimization_level':args.O,'executable_bytes':len(image),'counts':counters},indent=2,sort_keys=True))
    elif args.cmd=='stats':
        raw=project.input_bytes if project else Path(args.file).stat().st_size+sum(Path(lib).stat().st_size for lib in libs)
        text_bytes=len(('\n'.join(fmtfn(f) for f in fs)+'\n').encode())
        packed=len(pack(fs))
        print(json.dumps({'input_bytes':raw,'canonical_text_bytes':text_bytes,'packed_ast_bytes':packed,
                          'packed_vs_canonical_percent_saved':round(100*(1-packed/max(1,text_bytes)),2)},indent=2))
    elif args.cmd in ('inspect','edit-context'):
        if project and (args.id in project.names or '.' in args.id):
            fid=project.select(args.id)
        elif args.id in names:
            fid=names[args.id]
        else:
            from named_source import select
            fid=select(fs,args.id,Error)
            if fid is None:
                try:fid=int(args.id,10)
                except ValueError:raise Error('unknown ID or symbol name') from None
        if fid not in rows:
            raise Error('unknown ID')
        if args.cmd=='edit-context':
            from edit_context import collect_edit_context, render_tiny
            report=collect_edit_context(fs,rows,fid,fmt,fmtfn,walk,args.runnable)
            if 'generic' in rows[fid]:
                selected = next(f for f in fs if f.id==fid)
                original_source = project.units[project.owners[fid][0]].src if project else lib_sources.get(fid,src)
                a,b = selected.span
                from generic_functions import family_context
                report['generic'] = family_context(rows,fid)
                if original_source is not None:
                    fragment = original_source[a:b]
                    if hashlib.sha256(fragment.encode()).hexdigest()==selected.generic[2]:
                        report['generic']['definition']=fragment
            if 'named' in rows[fid]:
                selected=next(f for f in fs if f.id==fid)
                original_source=project.units[project.owners[fid][0]].src if project else lib_sources.get(fid,src)
                a,b=selected.span
                report['named']=dict(rows[fid]['named'])
                if original_source is not None:
                    fragment=original_source[a:b]
                    if hashlib.sha256(fragment.encode()).hexdigest()==selected.named[2]:
                        report['named']['definition']=fragment
            if project:
                report['origin']=project.origin(fid,source=True)
                for row in report['source']:row['origin']=project.origin(row['id'])
            if args.tiny:
                from symbol_notes import comments
                if project:print('# edit '+report['origin']['qualified']+': '+report['origin']['local_source'])
                if 'generic' in report:
                    g=report['generic']
                    print('# shared generic template '+g['source_sha256']+'; edits affect IDs '+','.join(map(str,g['ids']))+
                          '; affected tests '+(','.join(map(str,g['affected_tests'])) or 'none'))
                print(render_tiny(report,comments))
            else:
                print(json.dumps(report,indent=2))
            return 0
        ids={fid}
        if args.deps:
            todo=[fid]
            while todo:
                for c in rows[todo.pop()]['calls']:
                    if c not in ids:
                        ids.add(c); todo.append(c)
        if args.tiny:
            from symbol_notes import comments
            for f in fs:
                if f.id not in ids:continue
                if project:print('# '+project.origin(f.id)['qualified']+': '+project.origin(f.id,source=True)['local_source'])
                print('\n'.join((*comments(f.id,notes.get(f.id,{})),fmtfn(f))))
        else:
            print(json.dumps([{**rows[f.id],'source':fmtfn(f),**({'origin':project.origin(f.id,source=True)} if project else {})} for f in fs if f.id in ids],indent=2))
    elif args.cmd in ('pack','unpack','emit-c','build'):
        if Path(args.output).resolve() in inputs:
            raise Error('output must not overwrite input')
        if args.cmd=='pack':
            blob=pack(fs)
            if len(blob)>MAX_BYTES:
                if project: raise Error('linked packed file exceeds 16 MiB')
                if any(f.generic for f in fs): raise Error('specialized packed file exceeds 16 MiB')
            atomic(args.output,blob)
        elif args.cmd=='unpack':
            atomic(args.output,('\n'.join(fmtfn(f) for f in fs)+'\n').encode())
        elif args.cmd=='emit-c':
            atomic(args.output,Generator(fs).generate().encode())
        else:
            compile_native(fs,args.output,args.cc,args.O,backend=args.backend,allow_ffi=args.allow_ffi,target=args.target,freestanding=args.freestanding,inline_buffers=not args.no_inline_buffers,hoist_buffer_ranges=not args.no_hoist_buffer_ranges,register_arithmetic=not args.no_register_arithmetic,prove_division_ranges=args.prove_division_ranges,prove_indexed_records=args.prove_indexed_records,bind_reused_args=not args.no_bind_reused_args,split_slots=not args.no_split_typed_slots,exact_fp_scales=not args.no_exact_fp_scales,hoist_loop_values=not args.no_hoist_loop_values,eager_buffer_descriptors=not args.no_eager_buffer_descriptors,packed_bytes=not args.no_packed_bytes,packed_doubles=not args.no_packed_doubles,ordered_dots=not args.no_ordered_dots,row_tiles=not args.no_row_tiles,array_streams=not args.no_array_streams,batch_workers=args.batch_workers,batch_min_records=args.batch_min_records,schedule_float_inlines=not args.no_schedule_float_inlines,induction_tables=not args.no_induction_tables,polynomial_loops=not args.no_polynomial_loops,packed_reductions=not args.no_packed_reductions,bounded_reciprocals=not args.no_bounded_reciprocals,extra_fp_registers=not args.no_extra_fp_registers,local_lane_simd=not args.no_local_lane_simd,small_select_loops=not args.no_small_select_loops,integer_affine_sharing=not args.no_integer_affine_sharing,cached_field_spans=not args.no_cached_field_spans,scheduled_quotient_trees=not args.no_scheduled_quotient_trees,branchless_integer_updates=not args.no_branchless_integer_updates,direct_fp_memory=not args.no_direct_fp_memory,affine_streams=not args.no_affine_streams,machine_spill_allocation=args.machine_spill_allocation,machine_value_dce=args.machine_value_dce,vector_chains=args.vector_chains)
    elif args.cmd in ('run','test'):
        with tempfile.TemporaryDirectory(prefix='niral-') as d:
            dst=Path(d)/('app.exe' if os.name=='nt' else 'app')
            compile_native(fs,dst,args.cc,args.O,args.cmd=='test',backend=args.backend,allow_ffi=args.allow_ffi,inline_buffers=not args.no_inline_buffers,hoist_buffer_ranges=not args.no_hoist_buffer_ranges,register_arithmetic=not args.no_register_arithmetic,prove_division_ranges=args.prove_division_ranges,prove_indexed_records=args.prove_indexed_records,bind_reused_args=not args.no_bind_reused_args,split_slots=not args.no_split_typed_slots,exact_fp_scales=not args.no_exact_fp_scales,hoist_loop_values=not args.no_hoist_loop_values,eager_buffer_descriptors=not args.no_eager_buffer_descriptors,packed_bytes=not args.no_packed_bytes,packed_doubles=not args.no_packed_doubles,ordered_dots=not args.no_ordered_dots,row_tiles=not args.no_row_tiles,array_streams=not args.no_array_streams,batch_workers=args.batch_workers,batch_min_records=args.batch_min_records,schedule_float_inlines=not args.no_schedule_float_inlines,induction_tables=not args.no_induction_tables,polynomial_loops=not args.no_polynomial_loops,packed_reductions=not args.no_packed_reductions,bounded_reciprocals=not args.no_bounded_reciprocals,extra_fp_registers=not args.no_extra_fp_registers,local_lane_simd=not args.no_local_lane_simd,small_select_loops=not args.no_small_select_loops,integer_affine_sharing=not args.no_integer_affine_sharing,cached_field_spans=not args.no_cached_field_spans,scheduled_quotient_trees=not args.no_scheduled_quotient_trees,branchless_integer_updates=not args.no_branchless_integer_updates,direct_fp_memory=not args.no_direct_fp_memory,affine_streams=not args.no_affine_streams,machine_spill_allocation=args.machine_spill_allocation,machine_value_dce=args.machine_value_dce,vector_chains=args.vector_chains)
            return subprocess.run([str(dst),*args.arg]).returncode
    elif args.cmd=='patch':
        if args.literal_only and (args.ownership!='checked' or args.replace is None):
            raise Error('--literal-only requires checked --replace and both digests')
        if args.replace is not None and not (args.expect_context and args.expect):
            raise Error('fragment patch requires --expect-context and --expect')
        from ai_context import guard_patch,check_standalone_current
        guard_patch(sys.modules[__name__],args,project,fs,src)
        if project:
            print(json.dumps(project.patch(args,fs)))
            return 0
        from named_source import select, patch_source, patch_fragment
        named_id=select(fs,args.id,Error)
        args.id=named_id if named_id is not None else int(args.id,10)
        original=next((f for f in fs if f.id==args.id),None)
        if original is None:
            raise Error('unknown ID')
        if args.replace is not None and not original.named:
            raise Error('fragment patch requires named source')
        if original.named:
            if args.replace is not None:
                result,group,before,after=patch_fragment(original,src,args.replace,args.expect,Parser,Error,literal_only=args.literal_only)
            else:
                result,group,before,after=patch_source(original,src,args.expr,args.definition,args.expect,Parser,Error)
            payload=result.encode()
            updated,_=parse_bytes(payload)
            Checker(updated).check(args.ownership)
            if Path(args.file).read_bytes()!=src.encode():raise Error('source changed during named patch; inspect and retry')
            check_standalone_current(sys.modules[__name__],args)
            atomic(args.file,payload)
            print(json.dumps({'ids':group,'previous_source_sha256':before,'source_sha256':after}))
            return 0
        if original.generic:
            from generic_functions import patch_text
            result, group, before, after = patch_text(original,src,args.expr,args.definition,args.expect,Parser,Error)
            payload=result.encode()
            updated,_=parse_bytes(payload)
            Checker(updated).check(args.ownership)
            if Path(args.file).read_bytes()!=src.encode():
                raise Error('source changed during template patch; inspect and retry')
            check_standalone_current(sys.modules[__name__],args)
            atomic(args.file,payload)
            print(json.dumps({'ids':group,'previous_template_sha256':before,'template_sha256':after}))
            return 0
        if args.expect and args.expect!=digest(original):
            raise Error('digest mismatch; inspect the current function before patching')
        new=replacement(original,args.expr,args.definition)
        idx=fs.index(original); fs[idx]=new
        Checker(fs).check(args.ownership)
        if src is None:
            result=pack(fs)
        else:
            start,end=original.span
            result=(src[:start]+fmtfn(new)+src[end:]).encode()
            # Validate the precise bytes written, not just the replacement AST.
            Checker(Parser(result.decode()).program()).check(args.ownership)
        check_standalone_current(sys.modules[__name__],args)
        atomic(args.file,result)
        print(json.dumps({'id':new.id,'previous':digest(original),'sha256':digest(new)}))
    return 0

def main(language_name='Niral'):
    try:
        return cli(language_name)
    except (Error,OSError,RecursionError,ValueError) as e:
        print('error:',e,file=sys.stderr)
        return 2

if __name__=='__main__':
    sys.exit(main())
