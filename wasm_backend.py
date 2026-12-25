"""Checked scalar / borrowed-array Cicada -> standard WebAssembly binary (no translator/runtime).

The browser ABI is a small explicit scalar host interface, not the native
foreign ABI. Unsupported constructs fail before a module is written.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path
import struct
import sys

import niral as nr
from aggregate_ownership import _writer_params
from buffer_runtime import MAX_BUFFER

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

WEB_ARRAYS={'I','D','B'}
ARRAY_OPS={'element','element_set','length'}
WEB_ABI='cicada.web-arrays.v1'

def checked(fs,browser,web_arrays):
    """Reuse the checked frontend, permitting only an exact scalar host ABI.

    Browser imports are shadowed with a typed constant *only for validation*:
    the actual definitions are retained as imports by the Wasm emitter.
    Checked aggregate ownership cannot be affected by these scalar imports.
    Native FFI and the ordinary compiler's checker remain unchanged.
    """
    imports={}
    shadow=[]
    for f in fs:
        if f.ret not in VT or any(t not in VT and not (web_arrays and t in WEB_ARRAYS) for t in f.args):
            fail(f,'Wasm supports scalar results and i/d/b arguments (borrowed I/D/B inputs require --web-arrays)')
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
            if x.op not in SCALAR_EXPR|SCALAR_STMT and not (web_arrays and x.op in ARRAY_OPS):
                fail(f,'unsupported opcode '+x.op+' (no owned allocations, records, runtime syscalls or native FFI)')
            if x.typ and x.typ not in VT and not (web_arrays and x.typ in WEB_ARRAYS):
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
    def __init__(self,f,indices,prints,helpers,writers,exported):
        self.f=f;self.indices=indices;self.prints=prints;self.locals=[]
        self.helpers=helpers;self.writers=writers;self.exported=exported
    def local(self,t):
        idx=len(self.f.args)+len(self.locals);self.locals.append(t);return idx

    def expr(self,x,env):
        op,a=x.op,x.a
        e=lambda v:self.expr(v,env)
        if op=='int':return intconst(a[0])
        if op=='float':return floatconst(a[0])
        if op=='bool':return boolconst(a[0])
        if op=='var':return indexed(0x20,env[a[0]])
        if op=='length':return e(a[0])+intconst(32)+b'\x88'
        if op=='element':
            # Array parameters have already been validated as spans at entry.
            addr=e(a[0])+e(a[1])+indexed(0x10,self.helpers['address'])
            if x.typ=='d':return addr+b'\x2b\x03\x00'
            return addr+b'\x29\x03\x00'+(b'\x50\x45' if x.typ=='b' else b'')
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
            elif op=='element_set':
                # Exactly once and left to right, including RHS before the
                # bounds check, just like checked native array stores.
                out.append(b''.join(e(v) for v in a)+indexed(0x10,self.helpers['put_'+a[-1].typ]))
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
        if self.exported and self.helpers:
            owned=[i for i,t in enumerate(self.f.args) if t in WEB_ARRAYS]
            if len(owned)>64:fail(self.f,'web-array exports support at most 64 array parameters')
            prologue+=b''.join(indexed(0x20,i)+indexed(0x10,self.helpers['validate']) for i in owned)
            for k,i in enumerate(owned):
                for j in owned[k+1:]:
                    if (self.f.id,i) in self.writers or (self.f.id,j) in self.writers:
                        prologue+=indexed(0x20,i)+indexed(0x20,j)+indexed(0x10,self.helpers['disjoint'])
        if self.f.body.op=='block':
            code=self.block(self.f.body,env)+b'\x00' # checker proved every path returns
        else:code=self.expr(self.f.body,env)
        groups=[]
        for t in self.locals:
            if groups and groups[-1][1]==t:groups[-1]=(groups[-1][0]+1,t)
            else:groups.append((1,t))
        body=vec(u(n)+raw(VT[t]) for n,t in groups)+prologue+code+END
        return u(len(body))+body


def array_helpers(start):
    """Standard Wasm code, not per-element host imports. A validated span's
    upper 32 bits contain element count; lower 32 bits an aligned byte offset.
    All range comparisons that could overflow wasm32 are performed in i64.
    Each exported entry validates descriptors before executing the user body.
    Internal checked Cicada calls can only propagate an existing array loan.
    """
    ops={}
    g=lambda n:indexed(0x20,n)
    length=lambda a:g(a)+intconst(32)+b'\x88'
    base=lambda a:g(a)+intconst(0xffffffff)+b'\x83'
    end=lambda a:base(a)+length(a)+intconst(3)+b'\x86\x7c'
    trap_if=b'\x04\x40\x00\x0b'
    ops['validate']=('i',None,
        base(0)+intconst(7)+b'\x83\x50\x45'+trap_if
        +length(0)+intconst(MAX_BUFFER//8)+b'\x56'+trap_if
        +end(0)+b'\x3f\x00\xad'+intconst(16)+b'\x86\x56'+trap_if)
    # Empty spans never overlap. Read-only borrowers may overlap. Distinct
    # partially overlapping views must not reach a checked writer together.
    ops['disjoint']=('ii',None,length(0)+b'\x50'+length(1)+b'\x50\x72\x04\x40\x0f\x0b'
        +base(0)+end(1)+b'\x54'+base(1)+end(0)+b'\x54\x71'+trap_if)
    # Unsigned comparison rejects negative and arbitrarily large i64 indices
    # before wrapping the offset. The checked total memory cap is 256 MiB.
    # Return i32 (internal wasm-only type, not Cicada boolean semantics).
    ops['address']=('ii','b',g(1)+length(0)+b'\x5a'+trap_if
        +g(0)+b'\xa7'+g(1)+b'\xa7\x41\x03\x74\x6a')
    address=indexed(0x10,start+list(ops).index('address'))
    for t,store in [('i',b'\x37'),('b',b'\xad\x37'),('d',b'\x39')]:
        ops['put_'+t]=('ii'+t,None,g(0)+g(1)+address+g(2)+store+b'\x03\x00')
    return ops


def compile_wasm(fs,*,browser=False,exports=(),web_arrays=False):
    foreign=checked(fs,browser,web_arrays)
    fs=sorted(fs,key=lambda f:f.id)
    selected=select_exports(fs,foreign,exports)
    defined=[f for f in fs if f.id not in foreign]
    types=[];type_index={}
    def type_id(args,ret):
        key=(tuple(args),ret)
        if key not in type_index:
            type_index[key]=len(types)
            types.append(b'\x60'+vec(raw(VT['i' if t in WEB_ARRAYS else t]) for t in args)+vec(() if ret is None else (raw(VT[ret]),)))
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
    enabled=web_arrays and any(t in WEB_ARRAYS for f in defined for t in f.args)
    helpers={};writers=set();memory=b'';custom=b'';helper_bodies=[]
    if enabled:
        # One local non-shared linear memory per module instance. The JS side
        # owns allocation. 1 initial page, at most 4096 (256 MiB).
        memory=section(5,vec([b'\x01'+u(1)+u(4096)]))
        rows.append(name('cicada.memory')+b'\x02\x00')
        first=len(import_rows)+len(defined)
        for i,(key,(args,result,code)) in enumerate(array_helpers(first).items()):
            helpers[key]=first+i;func_types.append(u(type_id(args,result)))
            body=b'\x00'+code+END
            helper_bodies.append(u(len(body))+body)
        writers=_writer_params(defined)
        byid={f.id:f for f in defined}
        abi=[[label,''.join(byid[fid].args),byid[fid].ret] for label,fid in selected.items()]
        custom=section(0,name(WEB_ABI)+json.dumps(abi,separators=(',',':'),ensure_ascii=True).encode())
    public=set(selected.values())
    bodies=[Function(f,indices,prints,helpers,writers,f.id in public).body() for f in defined]+helper_bodies
    return (b'\0asm\x01\0\0\0'+section(1,vec(types))
            +(section(2,vec(import_rows)) if import_rows else b'')
            +section(3,vec(func_types))+memory+section(7,vec(rows))+section(10,vec(bodies))+custom)


def main(argv):
    p=argparse.ArgumentParser(prog='cicada wasm',description='Compile checked scalar source directly to standard WebAssembly')
    p.add_argument('file',type=Path)
    p.add_argument('-o','--output',type=Path,required=True)
    p.add_argument('--browser',action='store_true',help='permit the documented scalar cicada.browser imports')
    p.add_argument('--web-arrays',action='store_true',help='accept checked host-borrowed I/D/B array parameters in linear memory')
    p.add_argument('--export',action='append',default=[],metavar='SYMBOL',help='export only selected alias or @ID; repeat (tests via &ID)')
    p.add_argument('--ownership',choices=('checked',),default='checked',help='Wasm always validates checked ownership')
    args=p.parse_args(argv)
    try:
        if args.file.resolve()==args.output.resolve():raise nr.Error('Wasm output must not overwrite input')
        if args.file.suffix=='.nproj':raise nr.Error('Wasm v1 accepts standalone source or packed .nb; projects unsupported')
        fs,_=nr.parse_bytes(args.file.read_bytes())
        code=compile_wasm(fs,browser=args.browser,exports=args.export,web_arrays=args.web_arrays)
        nr.atomic(args.output,code)
    except (nr.Error,OSError,RecursionError) as exc:
        print('error: '+str(exc),file=sys.stderr);return 2
    return 0
