"""Checked scalar Cicada -> standard WebAssembly binary (no translator/runtime).

The browser ABI is a small explicit scalar host interface, not the native
foreign ABI. Unsupported constructs fail before a module is written.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
import struct
import sys

import niral as nr

VT={'i':0x7e,'d':0x7c,'b':0x7f}
END=b'\x0b'
INT={'+':0x7c,'-':0x7d,'*':0x7e,'/':0x7f,'%':0x81,
     '==':0x51,'!=':0x52,'<':0x53,'>':0x55,'<=':0x57,'>=':0x59}
FLOAT={'+':0xa0,'-':0xa1,'*':0xa2,'/':0xa3,
       '==':0x61,'!=':0x62,'<':0x63,'>':0x64,'<=':0x65,'>=':0x66}
BOOL={'==':0x46,'!=':0x47}
# Host results from drawing operations are i64 status (0 or -1). No memory
# pointers, file/network APIs, dynamic symbol names, or native ABI adapters.
BROWSER={
 'clear':('dddd','i'),
 'circle':('ddddddd','i'),
 'rect':('dddddddd','i'),
 'line':('ddddddddd','i'),
 'sin':('d','d'),
 'cos':('d','d'),
 'atan2':('dd','d'),
}
SCALAR_EXPR={'int','float','bool','var','call','cast','neg','not','sqrt',*nr.BIN}
SCALAR_STMT={'decl','set','return','print','if','while','block','callstmt'}

def u(v):
    if not 0<=v<1<<32:raise nr.Error('Wasm section length/index outside u32')
    out=bytearray()
    while v>=0x80:
        out.append((v&127)|128);v>>=7
    out.append(v)
    return bytes(out)

def s(v):
    out=bytearray()
    while True:
        b=v&127;v>>=7
        done=(v==0 and b&64==0) or (v==-1 and b&64!=0)
        out.append(b if done else b|128)
        if done:return bytes(out)

def raw(*ops):return bytes(ops)
def indexed(op,i):return raw(op)+u(i)
def intconst(v):return b'\x42'+s(v)
def boolconst(v):return b'\x41'+s(int(bool(v)))
def floatconst(v):return b'\x44'+struct.pack('<d',v)
def vec(rows):
    rows=list(rows);return u(len(rows))+b''.join(rows)
def name(v):
    data=v.encode('utf-8');return u(len(data))+data
def section(number,data):return raw(number)+u(len(data))+data

def fail(f,what):raise nr.Error(f'Wasm @{f.id}: {what}')

def checked(fs,browser):
    """Reuse the checked frontend, permitting only an exact scalar host ABI.

    Browser imports are shadowed with a typed constant *only for validation*:
    the actual definitions are retained as imports by the Wasm emitter.
    Checked aggregate ownership cannot be affected by these scalar imports.
    Native FFI and the ordinary compiler's checker remain unchanged.
    """
    imports={}
    shadow=[]
    for f in fs:
        if f.ret not in VT or any(t not in VT for t in f.args):
            fail(f,'only scalar i/d/b signatures are supported')
        if f.body.op=='foreign':
            lib,symbol=f.body.a
            if not browser:fail(f,'browser imports require --browser; native extern is unsupported')
            if f.id==0 or f.test or lib!='cicada.browser' or symbol not in BROWSER:
                fail(f,'only documented cicada.browser imports are permitted')
            if (tuple(f.args),f.ret)!=(tuple(BROWSER[symbol][0]),BROWSER[symbol][1]):
                fail(f,'wrong signature for cicada.browser.'+symbol)
            imports[f.id]=symbol
            stub=nr.n('int',0) if f.ret=='i' else nr.n('float',0.0)
            shadow.append(replace(f,body=stub))
        else:shadow.append(f)
    nr.Checker(shadow).check('checked')
    for f in fs:
        if f.id in imports:continue
        for x in nr.walk(f.body):
            if x.op not in SCALAR_EXPR|SCALAR_STMT:
                fail(f,'unsupported opcode '+x.op+' (scalar backend; no arrays, records, runtime syscalls or native FFI)')
            if x.typ and x.typ not in VT:
                fail(f,'unsupported non-scalar type '+str(x.typ))
    return imports


def export_name(f):
    if f.named and f.named[0]:
        return f.named[0]+('.'+f.named[1] if f.named[1] else '')
    if f.id==0:return 'main'
    return 'test'+str(f.id) if f.test else 'f'+str(f.id)


def select_exports(fs,foreign,requested):
    allowed=[f for f in fs if f.id not in foreign]
    if requested:
        selected=[]
        for query in requested:
            if query.startswith('@') and query[1:].isdigit():
                matching=[f for f in allowed if f.id==int(query[1:]) and not f.test]
            elif query.startswith('&') and query[1:].isdigit():
                matching=[f for f in allowed if f.id==int(query[1:]) and f.test]
            else:matching=[f for f in allowed if export_name(f)==query]
            if len(matching)!=1:raise nr.Error('unknown/ambiguous Wasm export '+query)
            selected.extend(matching)
    else:selected=[f for f in allowed if not f.test]
    exports={}
    for f in selected:
        label=export_name(f)
        if label in exports:
            raise nr.Error('duplicate Wasm export '+label+'; select unambiguous exports')
        exports[label]=f.id
    if not exports:raise nr.Error('Wasm module needs at least one exported function')
    return exports


class Function:
    def __init__(self,f,indices,prints):
        self.f=f;self.indices=indices;self.prints=prints;self.locals=[]
    def local(self,t):
        idx=len(self.f.args)+len(self.locals);self.locals.append(t);return idx

    def expr(self,x,env):
        op,a=x.op,x.a
        e=lambda v:self.expr(v,env)
        if op=='int':return intconst(a[0])
        if op=='float':return floatconst(a[0])
        if op=='bool':return boolconst(a[0])
        if op=='var':return indexed(0x20,env[a[0]])
        if op=='call':return b''.join(e(v) for v in a[1])+indexed(0x10,self.indices[a[0]])
        if op=='sqrt':return e(a[0])+b'\x9f'
        if op=='neg':
            if x.typ=='i':return intconst(0)+e(a[0])+b'\x7d'
            return e(a[0])+b'\x9a'
        if op=='not':return e(a[0])+b'\x45'
        if op=='cast':
            dest,v=a;src=v.typ;head=e(v)
            if src==dest:return head
            if dest=='b':
                return head+(b'\x50\x45' if src=='i' else floatconst(0.0)+b'\x62')
            if src=='b':
                head+=b'\xad'
                return head if dest=='i' else head+b'\xb9'
            if src=='i' and dest=='d':return head+b'\xb9'
            if src=='d' and dest=='i':return head+b'\xb0'
            fail(self.f,'unsupported cast')
        if op=='&&':
            return e(a[0])+b'\x04\x7f'+e(a[1])+b'\x05'+boolconst(False)+END
        if op=='||':
            return e(a[0])+b'\x04\x7f'+boolconst(True)+b'\x05'+e(a[1])+END
        if op in nr.BIN:
            code={'i':INT,'d':FLOAT,'b':BOOL}[a[0].typ][op]
            return e(a[0])+e(a[1])+raw(code)
        fail(self.f,'unsupported expression '+op)

    def block(self,x,outer):
        # Numeric slots can be reused at different types in separate scopes.
        # Every declaration gets its own Wasm local; only lexical environment
        # bindings are inherited into branches/loop bodies.
        env=dict(outer);out=[]
        for y in x.a[0]:
            op,a=y.op,y.a
            e=lambda v:self.expr(v,env)
            if op=='decl':
                v=e(a[2]);idx=self.local(y.typ);env[a[0]]=idx
                out.append(v+indexed(0x21,idx))
            elif op=='set':out.append(e(a[1])+indexed(0x21,env[a[0]]))
            elif op=='return':out.append(e(a[0])+b'\x0f')
            elif op=='print':out.append(e(a[0])+indexed(0x10,self.prints[a[0].typ]))
            elif op=='callstmt':out.append(e(a[0])+b'\x1a')
            elif op=='block':out.append(self.block(y,env))
            elif op=='if':
                out.append(e(a[0])+b'\x04\x40'+self.block(a[1],env)+b'\x05'+self.block(a[2],env)+END)
            elif op=='while':
                out.append(b'\x02\x40\x03\x40'+e(a[0])+b'\x45\x0d\x01'
                    +self.block(a[1],env)+b'\x0c\x00'+END+END)
            else:fail(self.f,'unsupported statement '+op)
        return b''.join(out)

    def body(self):
        env=dict(enumerate(range(len(self.f.args))))
        # JS i32 inputs need not contain just 0/1. Canonicalize every boolean
        # parameter before the language sees it, preserving its truth semantics.
        prologue=b''.join(indexed(0x20,i)+b'\x45\x45'+indexed(0x21,i)
                          for i,t in enumerate(self.f.args) if t=='b')
        if self.f.body.op=='block':
            code=self.block(self.f.body,env)+b'\x00' # checker proved every path returns
        else:code=self.expr(self.f.body,env)
        groups=[]
        for t in self.locals:
            if groups and groups[-1][1]==t:groups[-1]=(groups[-1][0]+1,t)
            else:groups.append((1,t))
        body=vec(u(n)+raw(VT[t]) for n,t in groups)+prologue+code+END
        return u(len(body))+body


def compile_wasm(fs,*,browser=False,exports=()):
    foreign=checked(fs,browser)
    fs=sorted(fs,key=lambda f:f.id)
    selected=select_exports(fs,foreign,exports)
    defined=[f for f in fs if f.id not in foreign]
    types=[];type_index={}
    def type_id(args,ret):
        key=(tuple(args),ret)
        if key not in type_index:
            type_index[key]=len(types)
            types.append(b'\x60'+vec(raw(VT[t]) for t in args)+vec(() if ret is None else (raw(VT[ret]),)))
        return type_index[key]
    import_rows=[];prints={};indices={};browser_indices={}
    used_print={x.a[0].typ for f in defined for x in nr.walk(f.body) if x.op=='print'}
    for t in sorted(used_print):
        prints[t]=len(import_rows)
        import_rows.append(name('cicada.host')+name('print_'+t)+b'\x00'+u(type_id(t,None)))
    for f in fs:
        if f.id not in foreign:continue
        symbol=foreign[f.id]
        if symbol not in browser_indices:
            browser_indices[symbol]=len(import_rows)
            import_rows.append(name('cicada.browser')+name(symbol)+b'\x00'+u(type_id(f.args,f.ret)))
        indices[f.id]=browser_indices[symbol]
    for i,f in enumerate(defined):indices[f.id]=len(import_rows)+i
    func_types=[u(type_id(f.args,f.ret)) for f in defined]
    rows=[name(label)+b'\x00'+u(indices[fid]) for label,fid in selected.items()]
    bodies=[Function(f,indices,prints).body() for f in defined]
    return (b'\0asm\x01\0\0\0'+section(1,vec(types))
            +(section(2,vec(import_rows)) if import_rows else b'')
            +section(3,vec(func_types))+section(7,vec(rows))+section(10,vec(bodies)))


def main(argv):
    p=argparse.ArgumentParser(prog='cicada wasm',description='Compile checked scalar source directly to standard WebAssembly')
    p.add_argument('file',type=Path)
    p.add_argument('-o','--output',type=Path,required=True)
    p.add_argument('--browser',action='store_true',help='permit the documented scalar cicada.browser imports')
    p.add_argument('--export',action='append',default=[],metavar='SYMBOL',help='export only selected alias or @ID; repeat (tests via &ID)')
    p.add_argument('--ownership',choices=('checked',),default='checked',help='Wasm always validates checked ownership')
    args=p.parse_args(argv)
    try:
        if args.file.resolve()==args.output.resolve():raise nr.Error('Wasm output must not overwrite input')
        if args.file.suffix=='.nproj':raise nr.Error('Wasm v1 accepts standalone source or packed .nb; projects unsupported')
        fs,_=nr.parse_bytes(args.file.read_bytes())
        code=compile_wasm(fs,browser=args.browser,exports=args.export)
        nr.atomic(args.output,code)
    except (nr.Error,OSError,RecursionError) as exc:
        print('error: '+str(exc),file=sys.stderr);return 2
    return 0
