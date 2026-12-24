"""Checked scalar Cicada functions -> Vulkan 1.1 vertex/fragment stages.

The graphics ABI has f32 inputs/outputs, with an explicit f32 or f64
arithmetic profile. No native heap, runtime, recursion or loops are lowered.
The entry's directly returned structural record becomes a GLSL value struct,
not an allocation. Existing native and compute shader paths are unchanged.
"""
import math
import re
import struct
from optimizer import walk
from gpu_kernel import build_spirv

STAGES={
    'vertex':('dddddd','r(ddddddd)','vert',0),
    'fragment':('ddd','r(dddd)','frag',4),
}
PRECISIONS={'f32':'float','f64':'double'}


def select_entry(fs,selector,error):
    if re.fullmatch(r'@?[0-9]+',selector):
        return int(selector.lstrip('@'))
    matches=[f.id for f in fs if not f.test and f.named and f.named[0] and
             selector==f.named[0]+('.'+f.named[1] if f.named[1] else '')]
    if len(matches)!=1:raise error('GPU graphics: entry must be one unambiguous source alias or numeric @ID')
    return matches[0]


def literal(v,precision,error):
    if not math.isfinite(v):raise error('GPU graphics: nonfinite literal')
    if precision=='f64':return repr(float(v))+'lf'
    try:w=struct.unpack('<f',struct.pack('<f',v))[0]
    except OverflowError:raise error('GPU graphics: literal is outside finite f32 range') from None
    if not math.isfinite(w):raise error('GPU graphics: literal is outside finite f32 range')
    if v!=0.0 and w==0.0:raise error('GPU graphics: nonzero literal underflows f32 to zero')
    # Explicit shader profile rounds the original binary64 literal once to
    # binary32; the round-trip decimal token represents exactly that value.
    return repr(float(w))+'f'


class Lower:
    def __init__(self,fs,entry,stage,precision,error):
        if stage not in STAGES or precision not in PRECISIONS:raise error('GPU graphics: unknown stage or precision')
        self.entry,self.stage,self.precision,self.error=entry,stage,precision,error
        self.args,self.result,_,_=STAGES[stage]
        self.fp=PRECISIONS[precision]
        self.types={'d':self.fp,'b':'bool'}
        self.byid={f.id:f for f in fs}
        if len(self.byid)!=len(fs):raise error('GPU graphics: duplicate function ID')
        if entry not in self.byid or entry==0 or self.byid[entry].test:raise error('GPU graphics: entry must be a non-test function other than @0')
        f=self.byid[entry]
        if tuple(f.args)!=tuple(self.args) or f.ret!=self.result:
            raise error(f'GPU graphics: {stage} entry must have signature ({self.args}){self.result}')
        self.order=[];self.active=set();self.cost={};self.depth={}
        self.visit(entry,1)

    def reject(self,reason):
        raise self.error('GPU graphics subset: '+reason)

    def visit(self,fid,depth):
        if depth>32:self.reject('call depth exceeds 32')
        if fid in self.active:self.reject('recursive calls are not supported')
        if fid in self.cost:return
        f=self.byid.get(fid)
        if f is None or f.test or fid==0:self.reject('invalid callable function')
        if fid!=self.entry and (f.ret not in self.types or any(t not in self.types for t in f.args)):
            self.reject('helpers must use only scalar d/b arguments and results')
        self.active.add(fid)
        nodes=list(walk(f.body))
        if len(nodes)>4096:self.reject('function exceeds 4096 AST nodes')
        calls=[n.a[0] for n in nodes if n.op=='call']
        for c in calls:self.visit(c,depth+1)
        self.depth[fid]=1+max((self.depth[c] for c in calls),default=0)
        self.cost[fid]=len(nodes)+sum(self.cost[c] for c in calls)
        if len(self.cost)>64 or self.cost[fid]>8192 or self.depth[fid]>32:
            self.reject('expanded shader exceeds bounded compilation budget')
        self.active.remove(fid)
        self.order.append(f)

    def expr(self,x):
        op,a=x.op,x.a
        if x.typ not in self.types:self.reject(f'unsupported expression type {x.typ or "untyped"} ({op}); use scalar d/b only')
        if op=='float':return literal(a[0],self.precision,self.error)
        if op=='bool':return 'true' if a[0] else 'false'
        if op=='var':return 'v'+str(a[0])
        if op=='call':
            target=self.byid.get(a[0])
            if target is None or target.id==self.entry:self.reject('only scalar helper calls are supported')
            return 'f'+str(a[0])+'('+','.join(self.expr(v) for v in a[1])+')'
        if op=='cast':
            t,y=a
            if y.typ not in self.types:self.reject('only d/b casts are supported')
            s=self.expr(y)
            if t==y.typ:return s
            if t=='d' and y.typ=='b':return f'({s}?{literal(1.,self.precision,self.error)}:{literal(0.,self.precision,self.error)})'
            if t=='b' and y.typ=='d':return f'({s}!={literal(0.,self.precision,self.error)})'
            self.reject('unsupported scalar cast')
        if op=='sqrt':return 'sqrt('+self.expr(a[0])+')'
        if op=='neg':return '(-'+self.expr(a[0])+')'
        if op=='not':return '(!'+self.expr(a[0])+')'
        if op in ('+','-','*','/'):
            h={'+':'add','-':'sub','*':'mul','/':'div'}[op]
            return f'cg_{h}({self.expr(a[0])},{self.expr(a[1])})'
        if op in ('<','<=','>','>=','==','!=','&&','||'):
            return '('+self.expr(a[0])+op+self.expr(a[1])+')'
        self.reject('unsupported expression '+op)

    def result_expr(self,x,entry):
        if not entry:return self.expr(x)
        if x.op!='record_new' or x.typ!=self.result or x.a[0]!=self.result:
            self.reject('entry must return a direct fixed record constructor on every path')
        return 'CicadaStageResult('+','.join(self.expr(v) for v in x.a[1])+')'

    def stmt(self,x,entry,indent=0):
        op,a=x.op,x.a;pad='    '*indent
        if op=='block':return [pad+'{',*[line for s in a[0] for line in self.stmt(s,entry,indent+1)],pad+'}']
        if op=='if':
            return [pad+'if ('+self.expr(a[0])+')',*self.stmt(a[1],entry,indent),pad+'else',*self.stmt(a[2],entry,indent)]
        if op=='decl':
            if x.typ not in self.types:self.reject('only scalar d/b local declarations are supported')
            return [pad+self.types[x.typ]+f' v{a[0]}='+self.expr(a[-1])+';']
        if op=='set':return [pad+f'v{a[0]}='+self.expr(a[1])+';']
        if op=='return':return [pad+'return '+self.result_expr(a[0],entry)+';']
        if op=='while':self.reject('loops are not supported in v1 graphics stages')
        self.reject('unsupported statement '+op)

    def glsl(self):
        fp=self.fp
        if self.stage=='vertex':
            lines=['#version 450',
                   'layout(location=0) in vec3 cicada_position;',
                   'layout(location=1) in vec3 cicada_input_color;',
                   'layout(location=0) smooth out vec3 cicada_varying;']
            input_lanes=['cicada_position.'+k for k in 'xyz']+['cicada_input_color.'+k for k in 'rgb']
        else:
            lines=['#version 450',
                   'layout(location=0) smooth in vec3 cicada_varying;',
                   'layout(location=0) out vec4 cicada_color;']
            input_lanes=['cicada_varying.'+k for k in 'rgb']
        count=len(self.result)-3
        lines+=['struct CicadaStageResult {']+['    '+fp+f' a{j};' for j in range(count)]+['};']
        # Isolate each arithmetic primitive and request NoContraction
        # through precise, rather than permitting fused multiply-add.
        for name,op in [('add','+'),('sub','-'),('mul','*'),('div','/')]:
            lines.append(f'{fp} cg_{name}({fp} a,{fp} b) {{precise {fp} v=a{op}b; return v;}}')
        for f in self.order:
            entry=f.id==self.entry
            ret='CicadaStageResult' if entry else self.types[f.ret]
            lines.append(f'{ret} f{f.id}('+','.join(f'{self.types[t]} v{i}' for i,t in enumerate(f.args))+')')
            lines.extend(self.stmt(f.body,entry) if f.body.op=='block' else ['{ return '+self.result_expr(f.body,entry)+'; }'])
        lines+=['void main() {','    CicadaStageResult outv=f'+str(self.entry)+'('+','.join(f'{fp}({v})' for v in input_lanes)+');']
        fields=lambda n,m:','.join(f'float(outv.a{j})' for j in range(n,m))
        if self.stage=='vertex':
            lines+=['    gl_Position=vec4('+fields(0,4)+');',
                    '    cicada_varying=vec3('+fields(4,7)+');']
        else:lines+=['    cicada_color=vec4('+fields(0,4)+');']
        lines.append('}')
        return '\n'.join(lines)+'\n'


def compile_glsl(fs,entry,stage,precision,error):
    """Lower a checked AST, with stage-specific type/operation validation."""
    return Lower(fs,entry,stage,precision,error).glsl()


def inspect_spirv(data,stage,precision,error):
    # These checks complement (not replace) spirv-val.
    if len(data)<20 or len(data)%4:raise error('GPU graphics: malformed SPIR-V header')
    words=struct.unpack('<'+'I'*(len(data)//4),data)
    if words[0]!=0x07230203:raise error('GPU graphics: invalid SPIR-V magic')
    caps=set();entries=[];i=5
    while i<len(words):
        count,op=words[i]>>16,words[i]&0xffff
        if not count or i+count>len(words):raise error('GPU graphics: malformed SPIR-V instruction')
        if op==17 and count==2:caps.add(words[i+1]) # OpCapability
        if op==15 and count>=4:entries.append(words[i+1]) # OpEntryPoint execution model
        i+=count
    if entries!=[STAGES[stage][3]] or 1 not in caps:
        raise error('GPU graphics: wrong shader execution model')
    if 11 in caps or precision=='f32' and 10 in caps:
        raise error('GPU graphics: unexpected Int64/Float64 capability')
    return words,10 in caps


def build_glsl_spirv(glsl,stage,precision,error):
    data=build_spirv(glsl,error,stage=STAGES[stage][2])
    inspect_spirv(data,stage,precision,error)
    return data


def c_header(data,entry,stage,precision,error):
    words,fp64=inspect_spirv(data,stage,precision,error)
    upper=stage.upper()
    return (f'/* Generated by Cicada gpu-shader, {stage} @{entry}, {precision}, Vulkan 1.1. */\n'
            f'#define CICADA_{upper}_REQUIRES_FLOAT64 {int(fp64)}\n'
            f'static const uint32_t cicada_{stage}_spirv[]={{\n'
            +'\n'.join(','.join(f'0x{w:08x}u' for w in words[i:i+8])+',' for i in range(0,len(words),8))
            +'\n};\n').encode('ascii')
