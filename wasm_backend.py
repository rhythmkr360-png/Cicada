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
# Explicit UI ABI. This is not a native FFI, DOM selector engine, or
# arbitrary JavaScript gateway. The host owns numeric control bindings.
UI={
 'get_number':('i','d'), 'set_number':('id','i'),
 'get_checked':('i','b'), 'set_checked':('ib','i'),
 'set_text':('ii','i'), 'format_number':('idi','i'),
 'set_hidden':('ib','i'), 'set_enabled':('ib','i'), 'set_invalid':('ib','i'),
 'state_i':('i','i'), 'state_d':('i','d'), 'state_b':('i','b'),
 'put_i':('ii','i'), 'put_d':('id','i'), 'put_b':('ib','i'),
}
UI_PRELUDE=(
 ('num','get_number'),('setNum','set_number'),('flag','get_checked'),('setFlag','set_checked'),
 ('label','set_text'),('display','format_number'),('hide','set_hidden'),('enable','set_enabled'),('invalid','set_invalid'),
 ('memory','state_i'),('remember','put_i'),('memoryD','state_d'),('rememberD','put_d'),
 ('memoryB','state_b'),('rememberB','put_b'),
)
UI_PRELUDE_BASE=900000000

def ui_source(data):
    """Inject known aliases only when requested; no arbitrary source or
    external files are loaded. The unused standard imports are omitted.
    """
    import re
    match=re.match(rb'\s*:names(?=[\s@&]|$)',data)
    if not match:raise nr.Error('--ui-prelude requires standalone :names source, not packed input')
    lines=[]
    for i,(alias,symbol) in enumerate(UI_PRELUDE):
        args,result=UI[symbol]
        params=','.join(f'v{j}:{t}' for j,t in enumerate(args))
        lines.append(f'@{UI_PRELUDE_BASE+i}:{alias}({params}){result}=extern("cicada.ui","{symbol}")')
    injected=data[:match.end()]+b'\n'+('\n'.join(lines)+'\n').encode()+data[match.end():]
    fs,_=nr.parse_bytes(injected)
    ids={UI_PRELUDE_BASE+i for i in range(len(UI_PRELUDE))}
    if len({f.id for f in fs})!=len(fs):raise nr.Error('UI prelude declaration ID collision')
    used={x.a[0] for f in fs for x in nr.walk(f.body) if x.op=='call'}
    return [f for f in fs if f.id not in ids or f.id in used]

STAGE={'play':('b','i')}
STAGE_ABI='cicada.stage.v1'
STAGE_BATCH_ABI='cicada.stage-batch.v1'
DRAW_OPS={'clear':1,'circle':2,'rect':3,'line':4}
UI_ABI='cicada.ui.v1'
UI_BUFFERS_ABI='cicada.ui-buffers.v1'
MAX_UI_BUFFERS=16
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
COMPACT_ABI='cicada.web-arrays.v2'

def checked(fs,browser,web_arrays,web_ui=False,web_stage=False):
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
            allowed=BROWSER if lib=='cicada.browser' and browser else UI if lib=='cicada.ui' and web_ui else STAGE if lib=='cicada.stage' and web_stage else {}
            if not allowed:fail(f,'host imports require the explicit --browser or --web-ui target; native extern is unsupported')
            if f.id==0 or f.test or symbol not in allowed:
                fail(f,'only documented '+lib+' imports are permitted')
            if (tuple(f.args),f.ret)!=(tuple(allowed[symbol][0]),allowed[symbol][1]):
                fail(f,'wrong signature for '+lib+'.'+symbol)
            imports[f.id]=(lib,symbol)
            stub={'i':nr.n('int',0),'d':nr.n('float',0.0),'b':nr.n('bool',False)}[f.ret]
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
    def __init__(self,f,indices,prints,helpers,writers,exported,compact=False,fixed=None,contract=None,ranges=None,plans=None):
        self.compact=compact;self.fixed=fixed or {};self.contract=contract or {};self.scratch={};self.array_parts={}
        self.ranges=ranges or {};self.plans=plans or {};self.proven=set();self.counters={'loops':0,'bounds':0,'narrow':0,'shifts':0,'selects':0,'casts32':0}
        self.f=f;self.indices=indices;self.prints=prints;self.locals=[]
        self.helpers=helpers;self.writers=writers;self.exported=exported;self.math_sites={};self.compact_updates=False;self.update_count=0
    def local(self,t):
        idx=len(self.f.args)+len(self.locals);self.locals.append(t);return idx

    def temp(self,key,t):
        if key not in self.scratch:self.scratch[key]=self.local(t)
        return self.scratch[key]

    def parts(self,slot):
        if slot not in self.array_parts:
            self.array_parts[slot]=(self.local('i'),self.local('b'))
        return self.array_parts[slot]

    def fixed_address(self,h,j,env,stride):
        # The checked frontend guarantees h is a borrowed parameter and
        # cannot rebind. Evaluate j once (it may call or trap); compare its
        # full i64 value before wrapping to a byte address.
        idx=self.temp('index','i');g=lambda k:indexed(0x20,k);length,base=self.parts(h.a[0])
        check=g(idx)+g(length)+b'\x5a\x04\x40\x00\x0b'
        if (h.a[0],id(j)) in self.proven:
            check=b'';self.counters['bounds']+=1
        return (self.expr(j,env)+indexed(0x21,idx)+check
                +g(base)+g(idx)+b'\xa7'+(b'\x41'+s(stride)+b'\x74' if stride else b'')+b'\x6a')

    def counter_update(self,a,env,stride):
        """Exact unsigned compact RMW for a[i]=a[i]+/-positive immediate.
        Only repeated local/literal indices are pure. All other RHS shapes,
        signed storage, dynamic layouts and overflowing literals fall back.
        An out-of-range index or unrepresentable result must trap before the
        store. Earlier observable writes are unaffected.
        """
        h,j,v=a
        if stride not in (0,2) or v.typ!='i' or j.op not in ('var','int') or v.op not in ('+','-'):return None
        old,step=v.a
        if old.op!='element' or step.op!='int':return None
        oh,oj=old.a
        if oh.a!=h.a or oj.op!=j.op or oj.a!=j.a:return None
        cap=255 if stride==0 else 0xffffffff
        n=step.a[0]
        if not 0<n<=cap:return None
        addr=self.temp('update-addr','b');value=self.temp('update-old','b')
        # i32.const uses a signed immediate; comparisons and storage below
        # are unsigned even for immediates above 2**31-1.
        c=lambda i:b'\x41'+s(i if i<1<<31 else i-(1<<32))
        # Perform the original RHS read (full i64 check before narrowing).
        # Keep the same checked address. No intervening calls or writes.
        prefix=(self.fixed_address(oh,oj,env,stride)+indexed(0x22,addr)
                +(b'\x2d\x00\x00' if stride==0 else b'\x28\x02\x00')+indexed(0x22,value))
        guard=(c(cap-n)+b'\x4b' if v.op=='+' else c(n)+b'\x49')+b'\x04\x40\x00\x0b'
        self.update_count+=1
        return (prefix+guard+indexed(0x20,addr)+indexed(0x20,value)+c(n)
                +(b'\x6a' if v.op=='+' else b'\x6b')+(b'\x3a\x00\x00' if stride==0 else b'\x36\x02\x00'))

    def fixed_store(self,a,env,stride):
        # Preserve reference/index/value evaluation order; reserve an
        # independent pending index across evaluation of a nested RHS.
        if self.compact_updates:
            update=self.counter_update(a,env,stride)
            if update is not None:return update
        h,j,v=a;idx=self.temp('store_index','i');g=lambda k:indexed(0x20,k);length,base=self.parts(h.a[0])
        t=v.typ;val=self.temp('store_value_'+t,t)
        head=self.expr(j,env)+indexed(0x21,idx)+self.expr(v,env)+indexed(0x21,val)
        check=g(idx)+g(length)+b'\x5a\x04\x40\x00\x0b'
        if (h.a[0],id(j)) in self.proven:
            check=b'';self.counters['bounds']+=1
        addr=(check
              +g(base)+g(idx)+b'\xa7'+(b'\x41'+s(stride)+b'\x74' if stride else b'')+b'\x6a')
        if t=='i':
            maxval=255 if stride==0 else 0xffffffff
            cap=g(val)+intconst(maxval)+b'\x56\x04\x40\x00\x0b' if stride!=3 else b''
            vrange=self.ranges.get(id(v))
            if cap and vrange is not None and vrange.lo>=0 and vrange.hi<=maxval:
                cap=b'';self.counters['narrow']+=1
            store={0:b'\x3c\x00\x00',2:b'\x3e\x02\x00',3:b'\x37\x03\x00'}[stride]
        elif t=='d':cap=b'';store=b'\x39\x03\x00'
        else:cap=b'';store=b'\x3a\x00\x00'
        return head+addr+cap+g(val)+store

    def cached_math(self,site,call,env):
        """Lazily materialize the original host result. Preserve even the
        sign of zero. Nonfinite results are never stored or canonicalized."""
        j=indexed(0x20,env[site.index])+b'\xa7'
        flag=j+b'\x2d\x00'+u(site.flags)
        addr=j+b'\x41\x03\x74'
        val=self.temp('stage-math-value','d'); get=indexed(0x20,val)
        return (flag+b'\x04\x7c'+addr+b'\x2b\x03'+u(site.values)+b'\x05'
                +call+indexed(0x21,val)+get+b'\x99'+floatconst(float('inf'))+b'\x63\x04\x40'
                +addr+get+b'\x39\x03'+u(site.values)+j+boolconst(True)+b'\x3a\x00'+u(site.flags)
                +END+get+END)

    def expr(self,x,env):
        op,a=x.op,x.a
        e=lambda v:self.expr(v,env)
        if op=='int':return intconst(a[0])
        if op=='float':return floatconst(a[0])
        if op=='bool':return boolconst(a[0])
        if op=='var':return indexed(0x20,env[a[0]])
        if op=='length':
            if self.compact and a[0].a[0] in self.fixed:return indexed(0x20,self.parts(a[0].a[0])[0])
            return e(a[0])+intconst(32)+b'\x88'+(intconst(0x3fffffff)+b'\x83' if self.compact else b'')
        if op=='element':
            # Array parameters have already been validated as spans at entry.
            args=e(a[0])+e(a[1])
            stride=self.fixed.get(a[0].a[0]) if self.compact else None
            addr=args+indexed(0x10,self.helpers['address']) if stride is None else self.fixed_address(a[0],a[1],env,stride)
            if x.typ=='d':return addr+b'\x2b\x03\x00'
            if self.compact:
                if x.typ=='b':return addr+b'\x2d\x00\x00\x45\x45'
                if stride is not None:return addr+{0:b'\x31\x00\x00',2:b'\x35\x02\x00',3:b'\x29\x03\x00'}[stride]
                return args+indexed(0x10,self.helpers['get_i'])
            return addr+b'\x29\x03\x00'+(b'\x50\x45' if x.typ=='b' else b'')
        if op=='call':
            call=b''.join(e(v) for v in a[1])+indexed(0x10,self.indices[a[0]])
            site=self.math_sites.get(id(x))
            return self.cached_math(site,call,env) if site else call
        if op=='sqrt':return e(a[0])+b'\x9f'
        if op=='neg':
            if x.typ=='i':return intconst(0)+e(a[0])+b'\x7d'
            return e(a[0])+b'\x9a'
        if op=='not':return e(a[0])+b'\x45'
        if op=='cast':
            dest,v=a;src=v.typ
            # For proven compact unsigned loads, conversion to f64 is exact
            # directly from i32 (all u32 values fit exactly in binary64).
            if self.compact and dest=='d' and src=='i' and v.op=='element':
                h,j=v.a;stride=self.fixed.get(h.a[0])
                if stride in (0,2):
                    return self.fixed_address(h,j,env,stride)+(b'\x2d\x00\x00' if stride==0 else b'\x28\x02\x00')+b'\xb8'
            head=e(v)
            if src==dest:return head
            if dest=='b':
                return head+(b'\x50\x45' if src=='i' else floatconst(0.0)+b'\x62')
            if src=='b':
                head+=b'\xad'
                return head if dest=='i' else head+b'\xb9'
            if src=='i' and dest=='d':return head+b'\xb9'
            if src=='d' and dest=='i':
                r=self.ranges.get(id(v))
                # Non-NaN values proven within the signed i32 truncation
                # range. i32.trunc_f64_s still traps on NaN exactly as i64.
                if r is not None and r.lo>=-(1<<31) and r.hi<=(1<<31)-1:
                    self.counters['casts32']+=1
                    return head+b'\xaa\xac'
                return head+b'\xb0'
            fail(self.f,'unsupported cast')
        if op=='&&':
            return e(a[0])+b'\x04\x7f'+e(a[1])+b'\x05'+boolconst(False)+END
        if op=='||':
            return e(a[0])+b'\x04\x7f'+boolconst(True)+b'\x05'+e(a[1])+END
        if op in nr.BIN:
            # Positive power-of-two signed division equals logical shift
            # when the dividend is known nonnegative. The right operand is
            # a literal, not an expression with effects.
            divisor=a[1].a[0] if op=='/' and a[1].op=='int' else 0
            r=self.ranges.get(id(a[0]))
            if x.typ=='i' and divisor>0 and divisor&(divisor-1)==0 and r is not None and r.lo>=0:
                self.counters['shifts']+=1
                return e(a[0])+intconst(divisor.bit_length()-1)+b'\x88'
            code={'i':INT,'d':FLOAT,'b':BOOL}[a[0].typ][op]
            return e(a[0])+e(a[1])+raw(code)
        fail(self.f,'unsupported expression '+op)

    def select_assignment(self,a,env):
        # Pure local/literal operands are safe to evaluate on both paths,
        # even if the condition traps or calls a host function. Locals
        # cannot be changed by a callee. Select preserves raw FP values,
        # including NaNs and signed zero, unlike f64 min/max.
        if not self.ranges:return None
        cond,yes,no=a
        y,n=yes.a[0],no.a[0]
        if len(y)>1 or len(n)>1 or not (y or n):return None
        first=(y or n)[0]
        if first.op!='set' or first.a[0] not in env:return None
        slot=first.a[0];idx=env[slot]
        vals=[]
        for branch in (y,n):
            if not branch:vals.append(indexed(0x20,idx));continue
            stmt=branch[0]
            if stmt.op!='set' or stmt.a[0]!=slot or stmt.a[1].op not in ('var','int','float','bool') or stmt.a[1].typ not in VT:return None
            vals.append(self.expr(stmt.a[1],env))
        self.counters['selects']+=1
        return vals[0]+vals[1]+self.expr(cond,env)+b'\x1b'+indexed(0x21,idx)

    def loop(self,x,env):
        a=x.a
        return (b'\x02\x40\x03\x40'+self.expr(a[0],env)+b'\x45\x0d\x01'
                +self.block(a[1],env)+b'\x0c\x00'+END+END)

    def guarded_loop(self,plan,env):
        from wasm_ranges import MAX_TRIPS
        count=indexed(0x20,env[plan.limit])
        # Unsigned <= cap rejects every negative count. Evaluate endpoint
        # arithmetic only after this cap check has succeeded.
        check=count+b'\x50\x45'+count+intconst(MAX_TRIPS)+b'\x58\x71'
        endpoint_checks=[]
        for slot,slope,intercept in sorted(plan.endpoints):
            n=indexed(0x20,self.parts(slot)[0])
            term=intconst(intercept) if not slope else (count+intconst(1)+b'\x7d'+intconst(slope)+b'\x7e'+intconst(intercept)+b'\x7c')
            endpoint_checks.append(term+n+b'\x54') # full unsigned i64 < len
        # Each endpoint computation is pure and bounded. All must pass.
        conditions=endpoint_checks[0]+b''.join(v+b'\x71' for v in endpoint_checks[1:])
        check+=b'\x04\x7f'+conditions+b'\x05'+boolconst(False)+END
        old=self.proven
        self.proven=old|plan.sites
        fast=self.loop(plan.loop,env)
        self.proven=old
        saved_ranges=self.ranges;self.ranges={}
        slow=self.loop(plan.loop,env)
        self.ranges=saved_ranges
        self.counters['loops']+=1
        return check+b'\x04\x40'+fast+b'\x05'+slow+END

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
                stride=self.fixed.get(a[0].a[0]) if self.compact else None
                key='put_'+a[-1].typ
                out.append(self.fixed_store(a,env,stride) if stride is not None else b''.join(e(v) for v in a)+indexed(0x10,self.helpers[key]))
            elif op=='set':out.append(e(a[1])+indexed(0x21,env[a[0]]))
            elif op=='return':out.append(e(a[0])+b'\x0f')
            elif op=='print':out.append(e(a[0])+indexed(0x10,self.prints[a[0].typ]))
            elif op=='callstmt':
                call=a[0];writer=self.helpers.get(('batch-discard',call.a[0]))
                if writer is None:out.append(e(call)+b'\x1a')
                else:out.append(b''.join(e(v) for v in call.a[1])+indexed(0x10,writer))
            elif op=='block':out.append(self.block(y,env))
            elif op=='if':
                selected=self.select_assignment(a,env)
                out.append(selected if selected is not None else e(a[0])+b'\x04\x40'+self.block(a[1],env)+b'\x05'+self.block(a[2],env)+END)
            elif op=='while':
                plan=self.plans.get(id(x))
                out.append(self.guarded_loop(plan,env) if plan and plan.loop is y else self.loop(y,env))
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
            prologue+=b''.join(indexed(0x20,i)+indexed(0x10,self.helpers['validate_'+self.f.args[i] if self.compact else 'validate']) for i in owned)
            if self.compact:
                for i,tag in self.contract.items():
                    prologue+=indexed(0x20,i)+intconst(62)+b'\x88'+intconst(tag)+b'\x52\x04\x40\x00\x0b'
            for k,i in enumerate(owned):
                for j in owned[k+1:]:
                    if (self.f.id,i) in self.writers or (self.f.id,j) in self.writers:
                        prologue+=indexed(0x20,i)+indexed(0x20,j)+indexed(0x10,self.helpers['disjoint'])
        if self.f.body.op=='block':
            code=self.block(self.f.body,env)+b'\x00' # checker proved every path returns
        else:code=self.expr(self.f.body,env)
        for param,(length,base) in self.array_parts.items():
            prologue+=(indexed(0x20,param)+intconst(32)+b'\x88'+intconst(0x3fffffff)+b'\x83'+indexed(0x21,length)
                       +indexed(0x20,param)+b'\xa7'+indexed(0x21,base))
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


def compact_helpers(start):
    """v2 descriptors: 2 high tag bits (log2 stride), 30 count bits, 32 address bits.
    Tags 0,2,3 encode u8, u32 and i64/f64. Tag 1 remains reserved. All tag,
    alignment, extent, and overlap checks are on the complete byte range.
    """
    ops={}
    g=lambda n:indexed(0x20,n)
    length=lambda a:g(a)+intconst(32)+b'\x88'+intconst(0x3fffffff)+b'\x83'
    base=lambda a:g(a)+intconst(0xffffffff)+b'\x83'
    tag=lambda a:g(a)+intconst(62)+b'\x88'
    mask=lambda a:intconst(1)+tag(a)+b'\x86'+intconst(1)+b'\x7d'
    size=lambda a:length(a)+tag(a)+b'\x86'
    end=lambda a:base(a)+size(a)+b'\x7c'
    trap_if=b'\x04\x40\x00\x0b'
    # validate_I permits u8,u32,i64; D can only be 8 bytes, B can only be 1.
    for t,check in [('I',tag(0)+intconst(1)+b'\x51'),('D',tag(0)+intconst(3)+b'\x52'),
                    ('B',tag(0)+intconst(0)+b'\x52')]:
        ops['validate_'+t]=('i',None,check+trap_if
            +base(0)+mask(0)+b'\x83\x50\x45'+trap_if
            +size(0)+intconst(MAX_BUFFER)+b'\x56'+trap_if
            +end(0)+b'\x3f\x00\xad'+intconst(16)+b'\x86\x56'+trap_if)
    ops['disjoint']=('ii',None,length(0)+b'\x50'+length(1)+b'\x50\x72\x04\x40\x0f\x0b'
        +base(0)+end(1)+b'\x54'+base(1)+end(0)+b'\x54\x71'+trap_if)
    ops['address']=('ii','b',g(1)+length(0)+b'\x5a'+trap_if
        +g(0)+b'\xa7'+g(1)+b'\xa7'+tag(0)+b'\xa7\x74\x6a')
    address=g(0)+g(1)+indexed(0x10,start+list(ops).index('address'))
    # Call address first in put helpers: a bad index traps before a bad
    # representational value. Operand evaluation remains left to right.
    # Use type-specialized fixed-width ops for D and B. Integer storage
    # may differ between arrays in the same function, and is runtime-tagged.
    def branch(which,yes,no,result=False):
        return tag(0)+intconst(which)+b'\x51'+(b'\x04\x7e' if result else b'\x04\x40')+yes+b'\x05'+no+END
    ops['get_i']=('ii','i',branch(0,address+b'\x31\x00\x00',
        branch(2,address+b'\x35\x02\x00',address+b'\x29\x03\x00',True),True))
    # Bounds and value checks before store. Unsigned greater-than rejects
    # negative i64 as well as out-of-range positive values.
    def range_check(stride):
        return g(2)+intconst(255 if stride==0 else 0xffffffff)+b'\x56'+trap_if if stride!=3 else b''
    store={0:b'\x3c\x00\x00',2:b'\x3e\x02\x00',3:b'\x37\x03\x00'}
    # Spill just the proven address in an i32 local so it is computed once.
    def put(stride):
        return range_check(stride)+g(3)+g(2)+store[stride]
    ops['put_i']=('iii',None,address+indexed(0x21,3)+branch(0,put(0),branch(2,put(2),put(3))), 'b')
    ops['put_b']=('iib',None,address+g(2)+b'\x3a\x00\x00')
    ops['put_d']=('iid',None,address+g(2)+b'\x39\x03\x00')
    return ops


STORAGES={'u8':0,'u32':2,'i64':3,'f64':3,'bool':0}
VALID_STORAGE={'I':{'u8','u32','i64'},'D':{'f64'},'B':{'bool'}}

def layout_contracts(fs,selected,requests):
    """Select storage at external boundaries, then propagate possible
    strides through all checked internal array-parameter calls. A singleton
    proof permits direct constant-width loads/stores; joins/cycles with
    mixed layouts retain dynamic tag dispatch. Unreachable functions still
    compile safely with generic dispatch. All contracts are checked at entry.
    """
    from collections import defaultdict,deque
    params={f.id:{i:t for i,t in enumerate(f.args) if t in WEB_ARRAYS} for f in fs}
    contracts={};names={};byid={f.id:f for f in fs}
    for request in requests:
        label,sep,values=request.partition('=')
        if not sep or label not in selected or label in names:
            raise nr.Error('expected --web-layout EXPORTED_NAME=LAYOUT[,LAYOUT...] (no duplicate export)')
        fid=selected[label];types=params[fid]
        parts=values.split(',')
        if not types or len(parts)!=len(types) or any(v not in VALID_STORAGE[t] for v,t in zip(parts,types.values())):
            raise nr.Error('wrong compact layouts for '+label)
        names[label]=dict(zip(types,parts));contracts[fid]={i:STORAGES[v] for i,v in names[label].items()}
    possible=defaultdict(set);edges=defaultdict(set);todo=deque()
    for fid,ps in params.items():
        for i,t in ps.items():
            if t in ('B','D'):
                possible[fid,i].add(0 if t=='B' else 3);todo.append((fid,i))
    for fid in selected.values():
        for i,t in params[fid].items():
            known=contracts.get(fid,{}).get(i)
            if known is not None:possible[fid,i].add(known)
            else:possible[fid,i].update(STORAGES[v] for v in VALID_STORAGE[t])
            todo.append((fid,i))
    for f in fs:
        for x in nr.walk(f.body):
            if x.op!='call':continue
            dest,vs=x.a
            for i,t in params.get(dest,{}).items():
                v=vs[i]
                if v.op!='var' or v.a[0] not in params[f.id]:
                    fail(f,'compact array calls must pass a borrowed parameter')
                edges[f.id,v.a[0]].add((dest,i))
    while todo:
        src=todo.popleft()
        for dest in edges.get(src,()):
            if not possible[src]<=possible[dest]:
                possible[dest].update(possible[src]);todo.append(dest)
    fixed=defaultdict(dict)
    for (fid,i),tags in possible.items():
        if len(tags)==1:fixed[fid][i]=next(iter(tags))
    # An exported function can also be called internally. Its ABI contract
    # applies only at the export boundary in user intent, but the same
    # emitted entry guard runs for both. Reject reachable incompatible
    # callers rather than allowing an exported contract to change silently.
    for fid,contract in contracts.items():
        for i,tag in contract.items():
            if possible[fid,i]!={tag}:fail(byid[fid],'a call can violate its export compact layout')
    return fixed,contracts,names


def batch_writer(symbol,args,flush,discard=False):
    """Private fixed-layout D payload: one 64 KiB memory, 768 ten-word
    records at byte 16. Header u32s: count, in-frame, remaining, reserved.
    A rejected primitive is an attempted draw with tag 0 and result -1.
    The host checks all records again and retains exact Canvas call order.
    """
    n=len(args);g=lambda k:indexed(0x20,k);c=lambda v:b'\x41'+s(v)
    load=lambda off:c(0)+b'\x28\x02'+u(off)
    store=lambda off,val:c(0)+val+b'\x36\x02'+u(off)
    notify=lambda why:c(why)+indexed(0x10,flush)
    then=lambda code:b'\x04\x40'+code+END
    out=load(4)+b'\x45'+then(notify(1)+b'\x00')
    out+=load(8)+b'\x45'+then(notify(2)+b'\x00')
    out+=load(0)+c(768)+b'\x4f'+then(notify(0))
    # Never address an unchecked index, even when used outside the adapter.
    out+=load(0)+c(768)+b'\x4f'+then(b'\x00')
    # local n is the single i32 record byte address.
    out+=load(0)+c(80)+b'\x6c'+c(16)+b'\x6a'+indexed(0x21,n)
    out+=store(0,load(0)+c(1)+b'\x6a')+store(8,load(8)+c(1)+b'\x6b')
    good=b''
    for i in range(n):
        # abs(x) <= 1e6 excludes both NaNs and infinities.
        good+=g(i)+b'\x99'+floatconst(1e6)+b'\x65'+(b'\x71' if i else b'')
    for i in {'line':[4],'circle':[2],'rect':[2,3],'clear':[]}[symbol]:
        good+=g(i)+floatconst(0)+bytes([0x64 if symbol=='line' else 0x66,0x71])
    if not discard:
        out+=good+b'\x45'+then(g(n)+c(0)+b'\x36\x02\x00'+intconst(-1)+b'\x0f')
    # When the source ignores the status, the checked host can perform all
    # numeric checks exactly once during replay. Invalid attempts still count.
    out+=g(n)+c(DRAW_OPS[symbol]+(4 if discard else 0))+b'\x36\x02\x00'
    for i in range(n):out+=g(n)+g(i)+b'\x39\x03'+u(8*(i+1))
    body=b'\x01\x01\x7f'+out+(b'' if discard else intconst(0))+END
    return u(len(body))+body


def compile_wasm(fs,*,browser=False,exports=(),web_arrays=False,web_compact=False,web_layouts=(),web_opt_ranges=False,web_ui=False,ui_init=None,ui_event=None,project_roots=None,web_stage=False,stage_frame=None,web_stage_batch=False,web_cache_math=False,web_opt_updates=False):
    web_stage=web_stage or web_stage_batch
    if web_cache_math and not web_stage:raise nr.Error('--web-cache-math requires --web-stage or --web-stage-batch')
    if stage_frame is not None and not web_stage:raise nr.Error('--stage-frame requires --web-stage')
    if web_stage and (web_arrays or web_compact):
        raise nr.Error('--web-stage v1 accepts scalar handlers only; arrays and text/list bridges are separate targets')
    if not web_stage and web_ui and (browser or (web_arrays and not web_compact)):
        raise nr.Error('--web-ui accepts scalar or --web-compact handlers, not Canvas or legacy web-arrays v1')
    web_ui=web_ui or web_stage
    browser=browser or web_stage
    if (ui_init is not None or ui_event is not None) and not web_ui:raise nr.Error('--ui-init/--ui-event require --web-ui')
    if web_opt_updates and not web_compact:raise nr.Error('--web-opt-updates requires --web-compact')
    if web_opt_ranges and not web_compact:raise nr.Error('--web-opt-ranges requires --web-compact')
    if web_layouts and not web_compact:raise nr.Error('--web-layout requires --web-compact')
    web_arrays=web_arrays or web_compact
    foreign=checked(fs,browser,web_arrays,web_ui,web_stage)
    fs=sorted(fs,key=lambda f:f.id)
    if project_roots is None:
        selected=select_exports(fs,foreign,exports)
    else:
        # Only explicit root exports form the public WebAssembly surface. The
        # entire linked graph above passed the target checker; prune unreachable
        # functions/imports without changing their checked IDs, bodies or ABI.
        if not exports:raise nr.Error('Wasm projects require at least one explicit --export from the root module')
        selected=select_exports([f for f in fs if f.id in project_roots],foreign,exports)
        byid={f.id:f for f in fs};live=set();todo=list(selected.values())
        while todo:
            fid=todo.pop()
            if fid in live:continue
            live.add(fid)
            todo.extend(x.a[0] for x in nr.walk(byid[fid].body) if x.op=='call')
        fs=[f for f in fs if f.id in live]
    defined=[f for f in fs if f.id not in foreign]
    ui_metadata=None
    if web_ui:
        ui_names=[ui_init or 'init',ui_event or 'event']
        byid={f.id:f for f in defined}
        for label in ui_names:
            if label not in selected:raise nr.Error('UI handler must be an exported function: '+label)
        slots=''.join(byid[selected[ui_names[0]]].args)
        if web_compact:
            if not 1<=len(slots)<=MAX_UI_BUFFERS or any(t not in WEB_ARRAYS for t in slots):
                raise nr.Error('compact UI init requires 1–16 borrowed I/D/B array parameters')
            # The same live buffers are borrowed by both handlers throughout
            # the mount. A fixed layout on either is a contract for both;
            # validate and specialize both exported boundaries accordingly.
            chosen={k:v for k,sep,v in (r.partition('=') for r in web_layouts) if sep and k in ui_names}
            if len(set(chosen.values()))>1:raise nr.Error('UI handler compact layouts must agree')
            if chosen:
                layout=next(iter(chosen.values()))
                web_layouts=[*web_layouts,*(k+'='+layout for k in ui_names if k not in chosen)]
        else:slots=''
        for label,signature in zip(ui_names,(slots, 'ii'+slots)):
            f=byid[selected[label]]
            if f.test or tuple(f.args)!=tuple(signature) or f.ret!='i':
                fail(f,'UI handler '+label+' requires signature ('+signature+')i')
        if any(x.op=='print' for f in defined for x in nr.walk(f.body)):
            raise nr.Error('--web-ui v1 has no print import; write to a bound text control')
        ui_metadata=dict(zip(('init','event'),ui_names))
        if web_stage:
            frame_name=stage_frame or 'frame'
            if frame_name not in selected:raise nr.Error('Stage frame handler must be an exported function: '+frame_name)
            frame=byid[selected[frame_name]]
            if frame.test or tuple(frame.args)!=tuple('ddddddb') or frame.ret!='i':
                fail(frame,'stage frame requires signature (ddddddb)i')
            ui_metadata['frame']=frame_name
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
    batch_syms={}
    for f in fs:
        if f.id not in foreign:continue
        lib,symbol=key=foreign[f.id]
        if web_stage_batch and lib=='cicada.browser' and symbol in DRAW_OPS:
            batch_syms.setdefault(symbol,[]).append(f.id);continue
        if key not in browser_indices:
            browser_indices[key]=len(import_rows)
            import_rows.append(name(lib)+name(symbol)+b'\x00'+u(type_id(f.args,f.ret)))
        indices[f.id]=browser_indices[key]
    if web_stage_batch:
        flush=len(import_rows)
        import_rows.append(name('cicada.packet')+name('flush')+b'\x00'+u(type_id('b',None)))
    for i,f in enumerate(defined):indices[f.id]=len(import_rows)+i
    func_types=[u(type_id(f.args,f.ret)) for f in defined]
    rows=[name(label)+b'\x00'+u(indices[fid]) for label,fid in selected.items()]
    enabled=web_arrays and any(t in WEB_ARRAYS for f in defined for t in f.args)
    helpers={};writers=set();memory=b'';custom=b'';helper_bodies=[];fixed={};contracts={};layout_names={}
    if web_stage_batch:
        if 'cicada.draw-memory' in selected:raise nr.Error('Reserved batch memory export name')
        memory=section(5,vec([b'\x01\x01\x01']))  # private, fixed min/max = one Wasm page
        rows.append(name('cicada.draw-memory')+b'\x02\x00')
        discarded={id(x.a[0]) for f in defined for x in nr.walk(f.body) if x.op=='callstmt'}
        consumers={x.a[0] for f in defined for x in nr.walk(f.body) if x.op=='call' and id(x) not in discarded}
        ignored={x.a[0] for f in defined for x in nr.walk(f.body) if x.op=='call' and id(x) in discarded}
        for symbol,ids in batch_syms.items():
            args,res=BROWSER[symbol]
            if any(fid in ignored for fid in ids):
                k=len(import_rows)+len(defined)+len(helper_bodies)
                for fid in ids:helpers['batch-discard',fid]=k
                func_types.append(u(type_id(args,None)))
                helper_bodies.append(batch_writer(symbol,args,flush,True))
            if not any(fid in consumers for fid in ids):continue
            index=len(import_rows)+len(defined)+len(helper_bodies)
            for fid in ids:indices[fid]=index
            args,res=BROWSER[symbol];func_types.append(u(type_id(args,res)))
            helper_bodies.append(batch_writer(symbol,args,flush))
    if enabled:
        # One local non-shared linear memory per module instance. The JS side
        # owns allocation. 1 initial page, at most 4096 (256 MiB).
        memory=section(5,vec([b'\x01'+u(1)+u(4096)]))
        rows.append(name('cicada.memory')+b'\x02\x00')
        first=len(import_rows)+len(defined)
        for i,(key,spec) in enumerate((compact_helpers if web_compact else array_helpers)(first).items()):
            args,result,code,*locals_=spec
            helpers[key]=first+i;func_types.append(u(type_id(args,result)))
            body=vec(u(1)+raw(VT[t]) for t in locals_)+code+END
            helper_bodies.append(u(len(body))+body)
        writers=_writer_params(defined)
        byid={f.id:f for f in defined}
        if web_compact:fixed,contracts,layout_names=layout_contracts(defined,selected,web_layouts)
        abi=[[label,''.join(byid[fid].args),byid[fid].ret]+
             ([[layout_names[label].get(i) for i in range(len(byid[fid].args))]] if label in layout_names else [])
             for label,fid in selected.items()]
        custom=section(0,name(COMPACT_ABI if web_compact else WEB_ABI)+json.dumps(abi,separators=(',',':'),ensure_ascii=True).encode())
    if web_layouts and not enabled:raise nr.Error('--web-layout needs array parameters')
    public=set(selected.values())
    analysis=None
    if web_opt_ranges and enabled:
        from wasm_ranges import Analyzer
        analysis=Analyzer(defined,fixed)
    generators=[Function(f,indices,prints,helpers,writers,f.id in public,web_compact and enabled,fixed.get(f.id),contracts.get(f.id),
                         analysis.ranges.get(f.id) if analysis else None,analysis.plans.get(f.id) if analysis else None) for f in defined]
    for g in generators:g.compact_updates=web_opt_updates
    if web_cache_math:
        from wasm_stage_math import plan
        sites=plan(defined,foreign)
        if sites:
            if not memory:memory=section(5,vec([b'\x01\x01\x01']))
            for g in generators:g.math_sites=sites
    bodies=[g.body() for g in generators]+helper_bodies
    if analysis:
        counters={k:sum(g.counters[k] for g in generators) for k in ('loops','bounds','narrow','shifts','selects','casts32')}
        custom+=section(0,name('cicada.web-ranges.v1')+json.dumps(counters,separators=(',',':')).encode())
    if web_opt_updates and any(g.update_count for g in generators):
        custom+=section(0,name('cicada.web-updates.v1')+str(sum(g.update_count for g in generators)).encode())
    if ui_metadata is not None:custom+=section(0,name(STAGE_BATCH_ABI if web_stage_batch else STAGE_ABI if web_stage else UI_BUFFERS_ABI if web_compact else UI_ABI)+json.dumps(ui_metadata,separators=(',',':')).encode())
    return (b'\0asm\x01\0\0\0'+section(1,vec(types))
            +(section(2,vec(import_rows)) if import_rows else b'')
            +section(3,vec(func_types))+memory+section(7,vec(rows))+section(10,vec(bodies))+custom)


def lock_project(path):
    # Use the backend's own AST and Error types even under "python niral.py".
    # The lock only pins reviewed files. Actual builds still require explicit
    # flags for any browser imports and array types.
    from niral_project import Project
    project=Project(nr,path,refresh_lock=True)
    checked(project.linked(check=False),True,True,True,True)
    project.packages.write()
    return project.packages.lock_path.name,len(project.packages.pins)


def main(argv):
    p=argparse.ArgumentParser(prog='cicada wasm',description='Compile checked scalar source directly to standard WebAssembly')
    p.add_argument('file',type=Path)
    p.add_argument('-o','--output',type=Path,required=True)
    p.add_argument('--browser',action='store_true',help='permit the documented scalar cicada.browser imports')
    p.add_argument('--web-arrays',action='store_true',help='accept checked host-borrowed I/D/B array parameters in linear memory')
    p.add_argument('--web-compact',action='store_true',help='opt in to tagged compact borrowed-array storage (v2, enables --web-arrays)')
    p.add_argument('--web-layout',action='append',default=[],metavar='EXPORT=LAYOUT,...',help='check and specialize compact array storage at a named export')
    p.add_argument('--web-opt-updates',action='store_true',help='use checked single-address unsigned compact counter updates')
    p.add_argument('--web-opt-ranges',action='store_true',help='experimental guarded affine loops and proven scalar ranges on compact arrays')
    p.add_argument('--web-ui',action='store_true',help='permit documented scoped form and event imports (scalar handlers, or persistent buffer slots with --web-compact)')
    p.add_argument('--web-stage',action='store_true',help='scoped scalar UI + Canvas animation in one init/event/frame instance')
    p.add_argument('--web-stage-batch',action='store_true',help='opt in to bounded ordered Canvas packets from unchanged scalar stage source')
    p.add_argument('--web-cache-math',action='store_true',help='lazily reuse exact browser math on proven small counted-loop indices in a stage')
    p.add_argument('--stage-frame',metavar='EXPORT',help='stage frame handler export (default frame)')
    p.add_argument('--ui-prelude',action='store_true',help='inject reviewed UI aliases into standalone :names source; requires --web-ui')
    p.add_argument('--ui-init',metavar='EXPORT',help='UI init handler export (default init)')
    p.add_argument('--ui-event',metavar='EXPORT',help='UI event handler export (default event)')
    p.add_argument('--export',action='append',default=[],metavar='SYMBOL',help='export only selected alias or @ID; repeat (tests via &ID)')
    p.add_argument('--ownership',choices=('checked',),default='checked',help='Wasm always validates checked ownership')
    args=p.parse_args(argv)
    try:
        if args.file.resolve()==args.output.resolve():raise nr.Error('Wasm output must not overwrite input')
        if args.ui_prelude and not (args.web_ui or args.web_stage or args.web_stage_batch):raise nr.Error('--ui-prelude requires --web-ui')
        roots=None
        if args.file.suffix=='.nproj':
            from niral_project import Project
            if args.ui_prelude:raise nr.Error('Wasm projects use explicit UI declarations or :use ui; not --ui-prelude')
            project=Project(nr,args.file)
            if args.output.resolve() in {p.resolve() for p in project.paths}:raise nr.Error('Wasm output must not overwrite a project input')
            fs=project.linked(check=False)
            roots=next(set(unit.fs) for unit in project.units.values() if unit.ns==0)
        else:
            data=args.file.read_bytes()
            if args.ui_prelude:fs=ui_source(data)
            else:fs,_=nr.parse_bytes(data)
        code=compile_wasm(fs,browser=args.browser,exports=args.export,web_arrays=args.web_arrays,web_compact=args.web_compact,web_layouts=args.web_layout,web_opt_ranges=args.web_opt_ranges,web_ui=args.web_ui,ui_init=args.ui_init,ui_event=args.ui_event,project_roots=roots,web_stage=args.web_stage,stage_frame=args.stage_frame,web_stage_batch=args.web_stage_batch,web_cache_math=args.web_cache_math,web_opt_updates=args.web_opt_updates)
        nr.atomic(args.output,code)
    except (nr.Error,OSError,RecursionError,ValueError) as exc:
        print('error: '+str(exc),file=sys.stderr);return 2
    return 0
