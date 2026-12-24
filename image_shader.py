"""Checked portable two-dimensional image compute kernels for Vulkan 1.1.

Native i64 index arithmetic is lowered to signed 32-bit only after a
conservative proof of every integer intermediate. Scene length is an
explicit compile-time contract; every read is proved in bounds and both
descriptor lengths are guarded at dispatch. No native runtime is emitted.
"""
import math
import struct
from graphics_shader import Lower,PRECISIONS,literal
from optimizer import walk,writes
from gpu_kernel import build_spirv

MAX_DIM=16384
MAX_PIXELS=16777216
MAX_SCENE=1048576
MAX_LOOP=256
MAX_WORK=262144
MAX_PROOF=2097152
I_MIN=-(1<<31)
I_MAX=(1<<31)-1
ARGS='iiiiD'
RESULT='r(dddd)'


def join(a,b):return min(a[0],b[0]),max(a[1],b[1])


UNKNOWN_D=(-math.inf,math.inf)


def exits(x):
    """True only when every path through this statement returns."""
    if x.op=='return':return True
    if x.op=='block':return any(exits(y) for y in x.a[0])
    if x.op=='if':return exits(x.a[1]) and exits(x.a[2])
    return False


class ImageLower(Lower):
    def __init__(self,fs,entry,precision,scene_count,error):
        self.entry,self.precision,self.error=entry,precision,error
        self.result=RESULT
        if precision not in PRECISIONS:raise error('GPU image: unknown precision')
        if not isinstance(scene_count,int) or not 0<=scene_count<=MAX_SCENE:
            raise error(f'GPU image: scene count must be 0..{MAX_SCENE}')
        self.scene_count=scene_count
        self.fp=PRECISIONS[precision]
        self.types={'d':self.fp,'b':'bool','i':'int'}
        self.byid={f.id:f for f in fs}
        if len(self.byid)!=len(fs):raise error('GPU image: duplicate function ID')
        f=self.byid.get(entry)
        if f is None or entry==0 or f.test:raise error('GPU image: entry must be a non-test function other than @0')
        if tuple(f.args)!=tuple(ARGS) or f.ret!=RESULT:
            raise error(f'GPU image: entry must have signature ({ARGS}){RESULT}')
        self.order=[];self.active=set();self.cost={};self.depth={}
        self.visit(entry,1)
        # Topological order from the original finite graphics call graph.
        # This additionally accounts for each statically bounded iteration.
        self.work={}
        for f in self.order:
            self.in_entry=f.id==self.entry
            self.steps=0;self.proof_steps=0
            env={0:(0,MAX_DIM-1),1:(0,MAX_DIM-1),2:(1,MAX_DIM),3:(1,MAX_DIM)} if self.in_entry else {}
            env.update({(slot,'d'):UNKNOWN_D for slot,t in enumerate(f.args) if t=='d'})
            if f.body.op=='block':self.check_block(f.body,env)
            else:self.check_return(f.body,env)
            self.work[f.id]=self.steps

    def reject(self,reason):raise self.error('GPU image subset: '+reason)

    def visit(self,fid,depth):
        f=self.byid.get(fid)
        if f is not None and fid!=self.entry and (f.ret not in ('d','b') or any(t not in ('d','b') for t in f.args)):
            self.reject('helpers must use only scalar d/b arguments and results')
        super().visit(fid,depth)

    def step(self,cost=1):
        self.steps+=cost
        if self.steps>MAX_WORK:self.reject(f'expanded bounded-loop work exceeds {MAX_WORK} AST operations')

    def proof_step(self):
        # Refinement explores alternatives as well as executed expressions.
        # Bound compilation independently of the per-invocation work limit.
        self.proof_steps+=1
        if self.proof_steps>MAX_PROOF:self.reject(f'expanded guard proof exceeds {MAX_PROOF} operations')

    def bounded(self,lo,hi):
        if not I_MIN<=lo<=hi<=I_MAX:
            self.reject('integer operation is not proved within signed32 range')
        return lo,hi

    def scene(self,x):
        if not self.in_entry or x.op!='var' or x.typ!='D' or x.a[0]!=4:
            self.reject('only the read-only entry scene parameter may be read')

    def profile_float(self,v):
        # Round a bound exactly like the selected shader profile. In
        # particular 2147483647 rounds UP in f32, so treating that decimal
        # bound as an i32 maximum would admit an invalid GLSL conversion.
        v=float(v)
        return struct.unpack('<f',struct.pack('<f',v))[0] if self.precision=='f32' else v

    def fact(self,x,env):
        """Bounds for already-validated side-effect-free comparison operands.
        Deliberately no FP arithmetic estimates or correlations. Unknown d
        includes NaN; only a true ordered comparison can exclude it.
        """
        self.proof_step()
        op,a=x.op,x.a
        if x.typ=='d':
            if op=='float':v=self.profile_float(a[0]);return v,v
            if op=='var':return env.get((a[0],'d'),UNKNOWN_D)
            if op=='cast' and a[1].typ=='i':
                q=self.fact(a[1],env)
                if q is not None:return tuple(self.profile_float(v) for v in q)
            if op=='neg':
                q=self.fact(a[0],env)
                if q is not None:return -q[1],-q[0]
            return UNKNOWN_D
        if x.typ!='i':return None
        if op=='int':return a[0],a[0]
        if op=='var':return env.get(a[0])
        if op=='length':return self.scene_count,self.scene_count
        if op=='cast' and a[1].typ=='i':return self.fact(a[1],env)
        if op=='cast' and a[1].typ=='b':return 0,1
        if op=='neg':
            q=self.fact(a[0],env)
            if q is not None:return -q[1],-q[0]
        if op in ('+','-','*','/','%'):
            l,r=(self.fact(v,env) for v in a)
            if l is None or r is None:return None
            if op=='+':return l[0]+r[0],l[1]+r[1]
            if op=='-':return l[0]-r[1],l[1]-r[0]
            if op=='*':
                p=[a*b for a in l for b in r];return min(p),max(p)
            if l[0]>=0 and r[0]>0:
                if op=='/':return l[0]//r[1],l[1]//r[0]
                return 0,min(l[1],r[1]-1)
        return None

    def refine(self,x,env,truth):
        """Range facts on the selected branch; unsupported facts stay unknown.

        Both operands have already been checked. We intersect only locals'
        intervals and never infer a d lower/upper bound from a false ordered
        comparison (NaN may make that comparison false). Mutations replace
        the stored facts. Compound bools merge alternative paths.
        """
        self.proof_step()
        op,a=x.op,x.a
        if op=='not':return self.refine(a[0],env,not truth)
        if op in ('&&','||'):
            if (op=='&&')==truth:
                return self.refine(a[1],self.refine(a[0],env,truth),truth)
            # A=false OR (A=true and B=false) for a false conjunction,
            # and the dual for a true disjunction.
            l=self.refine(a[0],env,truth)
            r=self.refine(a[1],self.refine(a[0],env,not truth),truth)
            return {k:join(l[k],r[k]) for k in env}
        if op not in ('<','<=','>','>=','==','!=') or a[0].typ not in ('i','d'):
            return dict(env)
        typ=a[0].typ
        if not truth:
            if typ=='d':
                if op!='!=':return dict(env)
                op='=='
            else:op={'<':'>=','<=':'>','>':'<=','>=':'<','==':'!=','!=':'=='}[op]
        out=dict(env)
        for var,other,cmp in ((a[0],a[1],op),(a[1],a[0],{'<':'>','<=':'>=','>':'<','>=':'<=','==':'==','!=':'!='}[op])):
            if var.op!='var' or cmp=='!=':continue
            key=var.a[0] if typ=='i' else (var.a[0],'d')
            old=out.get(key);q=self.fact(other,out)
            if old is None or q is None:continue
            # Integer strict bounds differ by one. For d, step through
            # binary64 representables: every f32 value is also binary64,
            # so this is conservative even in the narrower profile.
            lower=q[0];upper=q[1]
            if cmp=='>':lower=lower+1 if typ=='i' else math.nextafter(lower,math.inf)
            if cmp=='<':upper=upper-1 if typ=='i' else math.nextafter(upper,-math.inf)
            lo=max(old[0],lower) if cmp in ('>','>=','==') else old[0]
            hi=min(old[1],upper) if cmp in ('<','<=','==') else old[1]
            # Do not rely on an unreachable branch to excuse unsafe code.
            if lo<=hi:out[key]=(lo,hi)
        return out

    def check_expr(self,x,env):
        self.step()
        op,a=x.op,x.a
        if x.typ not in self.types:
            self.reject('only scalar i/d/b expressions and checked scene reads are supported')
        if op=='int':return self.bounded(a[0],a[0])
        if op=='float':
            literal(a[0],self.precision,self.error)
            return None
        if op=='bool':return None
        if op=='var':
            if x.typ=='i':
                if a[0] not in env:self.reject('integer local has no proved signed32 range')
                return env[a[0]]
            return None
        if op=='length':
            self.scene(a[0]);return self.scene_count,self.scene_count
        if op=='element':
            self.scene(a[0]);q=self.check_expr(a[1],env)
            if q is None or not 0<=q[0]<=q[1]<self.scene_count:
                self.reject('scene index is not proved inside the fixed scene count')
            return None
        if op=='call':
            f=self.byid.get(a[0])
            if f is None or f.id==self.entry or f.id not in self.work:
                self.reject('invalid scalar helper call')
            for t in a[1]:self.check_expr(t,env)
            self.step(self.work[f.id])
            return None
        if op=='cast':
            t,y=a;q=self.check_expr(y,env)
            if t=='i':
                if y.typ=='b':return 0,1
                if y.typ=='i':return q
                if y.typ=='d' and y.op=='var':
                    bounds=env.get((y.a[0],'d'),UNKNOWN_D)
                    if all(math.isfinite(v) for v in bounds):
                        lo,hi=map(math.trunc,bounds)
                        if I_MIN<=lo<=hi<=I_MAX:return lo,hi
                self.reject('d-to-i casts need a finite signed32 truncation range proved by local guards (native cast traps)')
            if t in ('d','b') and y.typ in self.types:return None
            self.reject('unsupported scalar cast')
        if op in ('sqrt','not','neg'):
            q=self.check_expr(a[0],env)
            if x.typ=='i':
                if op!='neg' or q is None:self.reject('unsupported integer unary operation')
                return self.bounded(-q[1],-q[0])
            return None
        if op in ('+','-','*','/','%','<','<=','>','>=','==','!=','&&','||'):
            l=self.check_expr(a[0],env)
            # Short-circuit tests prove facts on their right-hand operand.
            rhs=self.refine(a[0],env,op=='&&') if op in ('&&','||') else env
            r=self.check_expr(a[1],rhs)
            if x.typ!='i':return None
            if l is None or r is None:self.reject('unproved integer operands')
            if op=='+':return self.bounded(l[0]+r[0],l[1]+r[1])
            if op=='-':return self.bounded(l[0]-r[1],l[1]-r[0])
            if op=='*':
                p=[a*b for a in l for b in r];return self.bounded(min(p),max(p))
            # Positive divisor and nonnegative dividend: no division trap,
            # no implementation-specific negative remainder, exact i64 math.
            if op in ('/','%') and l[0]>=0 and r[0]>0:
                if op=='/':return self.bounded(l[0]//r[1],l[1]//r[0])
                return self.bounded(0,min(l[1],r[1]-1))
            self.reject('integer division/remainder needs nonnegative dividend and positive divisor')
        self.reject('unsupported expression '+op)

    def check_return(self,x,env):
        if self.in_entry:
            if x.op!='record_new' or x.typ!=RESULT or x.a[0]!=RESULT:
                self.reject('entry must directly return its fixed RGBA record on every path')
            for v in x.a[1]:self.check_expr(v,env)
        else:self.check_expr(x,env)

    def check_block(self,block,outer):
        env=dict(outer)
        for x in block.a[0]:
            self.step()
            op,a=x.op,x.a
            if op in ('decl','set'):
                q=self.check_expr(a[-1],env)
                if a[-1].typ=='i':env[a[0]]=q
                elif a[-1].typ=='d':env[(a[0],'d')]=UNKNOWN_D
                elif a[-1].typ!='b':self.reject('only scalar locals may be assigned')
            elif op=='return':self.check_return(a[0],env)
            elif op=='block':env=self.check_block(x,env)
            elif op=='if':
                self.check_expr(a[0],env)
                y=self.check_block(a[1],self.refine(a[0],env,True))
                n=self.check_block(a[2],self.refine(a[0],env,False))
                if exits(a[1]) and not exits(a[2]):env=n
                elif exits(a[2]) and not exits(a[1]):env=y
                else:
                    for k in list(env):env[k]=join(y[k],n[k])
            elif op=='while':env=self.check_loop(x,env)
            else:self.reject('unsupported statement '+op)
        return {k:env[k] for k in outer}

    def check_loop(self,x,env):
        # Same +1, exclusive-high counted loop produced by the ordinary
        # for-in lowering. Certify each continuing header, body evaluation,
        # and final step. No mutable bounds, dynamic trip counts, nested
        # counter stores, or wrap. Abstract interpretation unrolls the
        # intervals, not the emitted program, and charges all work.
        cond,body=x.a
        if cond.op!='<' or cond.a[0].op!='var' or cond.a[0].typ!='i':
            self.reject('loop must have a fixed exclusive upper bound and unit positive counter')
        v,limit=cond.a;slot=v.a[0]
        if limit.op not in ('int','var') or limit.typ!='i' or slot not in env:
            self.reject('loop requires an initialized integer counter and stable integer bound')
        start=env[slot];end=self.check_expr(limit,env)
        if start[0]!=start[1] or end[0]!=end[1] or (limit.op=='var' and limit.a[0] in writes(body)):
            self.reject('loop start and stable bound must be compile-time singletons')
        stores=[s for s in body.a[0] if s.op=='set' and s.a[0]==slot]
        if len(stores)!=1 or sum(y.op in ('set','decl') and y.a[0]==slot for y in walk(body))!=1:
            self.reject('loop counter requires one unconditional direct update')
        value=stores[0].a[1]
        if value.op!='+' or not ((value.a[0].op=='var' and value.a[0].a[0]==slot and value.a[1].op=='int' and value.a[1].a[0]==1) or
                                   (value.a[1].op=='var' and value.a[1].a[0]==slot and value.a[0].op=='int' and value.a[0].a[0]==1)):
            self.reject('loop counter update must be +1')
        count=max(0,end[0]-start[0])
        if count>MAX_LOOP:self.reject(f'loop exceeds {MAX_LOOP} fixed iterations')
        if count==0:
            # Validate even a dead body rather than admit unsupported code.
            self.check_expr(cond,env);self.check_block(body,env)
            return env
        state=dict(env)
        for j in range(start[0],end[0]):
            if state[slot]!=(j,j):self.reject('loop counter is not preserved on all continuing paths')
            self.check_expr(cond,state)
            state=self.check_block(body,state)
            if state[slot]!=(j+1,j+1):self.reject('loop final update is not proved')
        self.check_expr(cond,state)
        return state

    def expr(self,x):
        op,a=x.op,x.a
        if x.typ=='i':
            if op=='int':
                return '(-2147483647-1)' if a[0]==I_MIN else str(a[0])
            if op=='var':return 'v'+str(a[0])
            if op=='length':return str(self.scene_count)
            if op=='cast':
                t,y=a;s=self.expr(y)
                if y.typ=='d':return f'int({s})'
                return f'({s}?1:0)' if y.typ=='b' else s
            if op=='neg':return '(-'+self.expr(a[0])+')'
            if op in ('+','-','*','/','%'):return '('+self.expr(a[0])+op+self.expr(a[1])+')'
            self.reject('unsupported proved integer expression '+op)
        if op=='element':return f'{self.fp}(scene_values[{self.expr(a[1])}])'
        if op=='cast' and a[1].typ=='i':
            t,y=a;v=self.expr(y)
            return f'{self.fp}({v})' if t=='d' else f'({v}!=0)'
        return super().expr(x)

    def stmt(self,x,entry,indent=0):
        if x.op=='while':
            return ['    '*indent+'while ('+self.expr(x.a[0])+')',*self.stmt(x.a[1],entry,indent)]
        return super().stmt(x,entry,indent)

    def glsl(self):
        fp=self.fp
        lines=['#version 450',
               'layout(local_size_x=64,local_size_y=1,local_size_z=1) in;',
               'layout(set=0,binding=0,std430) readonly buffer Scene { float scene_values[]; };',
               'layout(set=0,binding=1,std430) writeonly buffer Pixels { uint result_cells[]; };',
               'layout(push_constant) uniform Job { uint width; uint height; uint scene_count; uint base; } job;',
               'struct CicadaStageResult {']+['    '+fp+f' a{j};' for j in range(4)]+['};']
        for name,op in [('add','+'),('sub','-'),('mul','*'),('div','/')]:
            lines.append(f'{fp} cg_{name}({fp} a,{fp} b) {{precise {fp} v=a{op}b; return v;}}')
        for f in self.order:
            entry=f.id==self.entry
            ret='CicadaStageResult' if entry else self.types[f.ret]
            lines.append(f'{ret} f{f.id}('+','.join(f'{self.types[t]} v{i}' for i,t in enumerate(f.args) if t!='D')+')')
            lines.extend(self.stmt(f.body,entry) if f.body.op=='block' else ['{ return '+self.result_expr(f.body,entry)+'; }'])
        lines+=['uint channel(float x) {',
                '    if (isnan(x) || x<=0.0) return 0u;',
                '    if (x>=1.0) return 255u;',
                '    precise float scaled=x*255.0;',
                '    precise float rounded=scaled+0.5;',
                '    return uint(floor(rounded));',
                '}',
                'void main() {',
                f'    if (job.width==0u || job.height==0u || job.width>{MAX_DIM}u || job.height>{MAX_DIM}u) return;',
                '    uint total=job.width*job.height;',
                f'    if (total>{MAX_PIXELS}u || job.scene_count!={self.scene_count}u || job.base>=total) return;',
                '    if (job.scene_count>uint(scene_values.length()) || total>uint(result_cells.length())) return;',
                '    if (gl_GlobalInvocationID.x>=total-job.base) return;',
                '    uint pixel=job.base+gl_GlobalInvocationID.x;',
                '    int x=int(pixel%job.width); int y=int(pixel/job.width);',
                f'    CicadaStageResult outv=f{self.entry}(x,y,int(job.width),int(job.height));',
                '    result_cells[pixel]=channel(float(outv.a0))|(channel(float(outv.a1))<<8)|(channel(float(outv.a2))<<16)|(channel(float(outv.a3))<<24);',
                '}']
        return '\n'.join(lines)+'\n'


def compile_glsl(fs,entry,precision,scene_count,error):
    return ImageLower(fs,entry,precision,scene_count,error).glsl()


def inspect_spirv(data,precision,error):
    # Match the fixed resource ABI in addition to spirv-val. The host checks
    # scene count, byte bounds and dispatch limits independently.
    if len(data)<20 or len(data)%4:raise error('GPU image: malformed SPIR-V header')
    words=struct.unpack('<'+'I'*(len(data)//4),data)
    if words[0]!=0x07230203:raise error('GPU image: invalid SPIR-V magic')
    caps=set();entries=[];sizes=[];sets={};bindings={};variables={};ptrs={};structs={};arrays={};floats={};ints={};strides={};members={};i=5
    while i<len(words):
        n,op=words[i]>>16,words[i]&65535
        if not n or i+n>len(words):raise error('GPU image: malformed SPIR-V instruction')
        a=words[i+1:i+n]
        if op==17 and len(a)==1:caps.add(a[0])
        elif op==15 and len(a)>=3:entries.append((a[0],a[1]))
        elif op==16 and len(a)==5 and a[1]==17:sizes.append((a[0],a[2:]))
        elif op==71 and len(a)==3:
            field={6:strides,33:bindings,34:sets}.get(a[1])
            if field is not None:
                if a[0] in field:raise error('GPU image: duplicate interface decoration')
                field[a[0]]=a[2]
        elif op==72 and len(a)>=3:
            key=(a[0],a[1],a[2])
            if key in members:raise error('GPU image: duplicate member decoration')
            members[key]=a[3:]
        elif op==59 and len(a)>=3:variables[a[1]]=(a[0],a[2])
        elif op==32 and len(a)==3:ptrs[a[0]]=a[1:]
        elif op==30 and len(a)>=1:structs[a[0]]=a[1:]
        elif op==29 and len(a)==2:arrays[a[0]]=a[1]
        elif op==22 and len(a)==2:floats[a[0]]=a[1]
        elif op==21 and len(a)==3:ints[a[0]]=a[1:]
        elif 86<=op<=99:raise error('GPU image: unexpected sampled image instruction')
        i+=n
    if len(entries)!=1 or entries[0][0]!=5 or sizes!=[(entries[0][1],(64,1,1))]:
        raise error('GPU image: expected one compute entry and 64x1x1 local size')
    if 1 not in caps or caps-({1} if precision=='f32' else {1,10}):
        raise error('GPU image: unexpected optional SPIR-V capability')
    resources={v for v,(_,storage) in variables.items() if storage in (0,2,11,12,5349)}
    pushes={v for v,(_,storage) in variables.items() if storage==9}
    if len(resources)!=2 or len(pushes)!=1 or sets.keys()!=bindings.keys() or set(sets)!=resources:
        raise error('GPU image: expected two storage buffers and one push block')
    seen=set()
    for v in resources:
        typ,storage=variables[v];pointer=ptrs.get(typ)
        st=pointer[1] if pointer and pointer[0]==storage and storage in (2,12) else None
        fs=structs.get(st)
        if sets[v]!=0 or bindings[v] not in (0,1) or bindings[v] in seen or not fs or len(fs)!=1:
            raise error('GPU image: wrong storage binding')
        arr=fs[0];item=arrays.get(arr);binding=bindings[v];seen.add(binding)
        want=(floats.get(item)==32 and (st,0,24) in members and (st,0,25) not in members) if binding==0 else (ints.get(item)==(32,0) and (st,0,25) in members and (st,0,24) not in members)
        if not want or strides.get(arr)!=4 or members.get((st,0,35))!=(0,):
            raise error('GPU image: wrong read-only f32 or write-only uint32 storage buffer')
    v=next(iter(pushes));typ,storage=variables[v];pointer=ptrs.get(typ)
    st=pointer[1] if pointer and pointer[0]==9 else None;fs=structs.get(st,())
    if len(fs)!=4 or any(ints.get(t)!=(32,0) or members.get((st,j,35))!=(4*j,) for j,t in enumerate(fs)):
        raise error('GPU image: wrong width/height/scene-count/base push ABI')
    return words,10 in caps


def build_glsl_spirv(glsl,precision,error):
    data=build_spirv(glsl,error)
    inspect_spirv(data,precision,error)
    return data


def c_header(data,entry,precision,scene_count,error):
    words,fp64=inspect_spirv(data,precision,error)
    return (f'/* Generated by Cicada gpu-image @{entry}, {precision}, Vulkan 1.1. */\n'
            f'#define CICADA_IMAGE_SCENE_COUNT {scene_count}u\n#define CICADA_IMAGE_REQUIRES_FLOAT64 {int(fp64)}\n'
            'static const uint32_t cicada_image_spirv[]={\n'
            +'\n'.join(','.join(f'0x{w:08x}u' for w in words[i:i+8])+',' for i in range(0,len(words),8))
            +'\n};\n').encode('ascii')
