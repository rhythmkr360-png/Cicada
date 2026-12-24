"""Opt-in x23 -> Vulkan compute kernel. The ordinary CPU pipeline is unchanged.

The input is the checked, original Niral AST (not GLSL user text). Integer SSA
values are represented as unsigned 64-bit bit patterns to make wrapping and
INT64_MIN negation defined. Signed comparisons and division remain Niral's.
"""
from pathlib import Path
import shutil,subprocess,tempfile
from optimizer import walk
from parallel_jobs import PAR_U32,callee_id,validate_jobs

HEADER='''#version 450
#extension GL_EXT_shader_explicit_arithmetic_types_int64 : require
layout(local_size_x=64,local_size_y=1,local_size_z=1) in;
layout(set=0,binding=0,std430) readonly buffer Source { uint source_cells[]; };
layout(set=0,binding=1,std430) writeonly buffer Destination { uint result_cells[]; };
layout(push_constant) uniform Job { uint count; uint seed_lo; uint seed_hi; uint base; } job;
const uint64_t SIGNBIT=0x8000000000000000ul;
uint64_t ordered(uint64_t x) {return x ^ SIGNBIT;}
uint64_t quotient(uint64_t x,uint64_t d) {
    return (x & SIGNBIT)!=0ul ? 0ul-((0ul-x)/d) : x/d;
}
uint64_t remainder_bits(uint64_t x,uint64_t d) {
    return (x & SIGNBIT)!=0ul ? 0ul-((0ul-x)%d) : x%d;
}
'''
# Use precise temporaries in isolated scalar operations. GLSLang decorates each
# FAdd/FSub/FMul with NoContraction, including expressions only used in tests.
FLOAT_HELPERS="""double nr_add(double a,double b) {precise double v=a+b; return v;}
double nr_sub(double a,double b) {precise double v=a-b; return v;}
double nr_mul(double a,double b) {precise double v=a*b; return v;}
"""
TYPE={'i':'uint64_t','b':'bool','d':'double'}
def gl_double(v):
    # Round-trippable double token; no intermediate single-precision literal.
    return repr(float(v))+'lf'
def compile_glsl(fs,kernel,error):
    # Also validate a direct programmatic call. Caller must hand us typed AST.
    validate_jobs(fs,walk,error)
    if kernel not in {callee_id(n) for f in fs for n in walk(f.body) if n.op=='sys' and n.a[0]==PAR_U32}:
        raise error(f'@{kernel} is not a literal x23 kernel in this program')
    byid={f.id:f for f in fs};order=[];cost={};depth={}
    def visit(fid,level):
        if level>32:raise error('GPU subset: call depth exceeds 32')
        if fid in cost:return
        f=byid[fid];nodes=list(walk(f.body))
        if len(nodes)>4096:raise error('GPU subset: function exceeds 4096 AST nodes')
        calls=[n.a[0] for n in nodes if n.op=='call']
        for c in calls:visit(c,level+1)
        depth[fid]=1+max((depth[c] for c in calls),default=0)
        if depth[fid]>32:raise error('GPU subset: call depth exceeds 32')
        cost[fid]=len(nodes)+sum(cost[c] for c in calls)
        if len(cost)>64 or cost[fid]>8192:raise error('GPU subset: expanded shader exceeds bounded compilation budget')
        order.append(f)
    visit(kernel,1)
    floating=any(f.ret=='d' or 'd' in f.args or any(n.typ=='d' for n in walk(f.body)) for f in order)
    if not floating and any(n.op=='while' for f in order for n in walk(f.body)):
        # Floating x23 jobs have already passed the same proof in validate_jobs.
        from kernel_ranges import prove_x23
        prove_x23(byid,kernel,walk,error)
    def expr(x):
        op,a=x.op,x.a
        if op=='int':return f'0x{a[0]&((1<<64)-1):x}ul'
        if op=='float':return gl_double(a[0])
        if op=='bool':return 'true' if a[0] else 'false'
        if op=='var':return f'v{a[0]}'
        if op=='call':return 'f'+str(a[0])+'('+','.join(map(expr,a[1]))+')'
        if op=='cast':
            t,y=a;s=expr(y)
            if t==y.typ:return s
            if t=='i' and y.typ=='b':return f'({s}?1ul:0ul)'
            if t=='b' and y.typ=='i':return f'({s}!=0ul)'
            if t=='d':return f'double(int64_t({s}))' if y.typ=='i' else f'({s}?1.0lf:0.0lf)'
            if t=='i' and y.typ=='d':return f'uint64_t(int64_t({s}))'
            if t=='b' and y.typ=='d':return f'({s}!=0.0lf)'
        if op=='neg' and x.typ=='d':return '(-'+expr(a[0])+')'
        if op in ('+','-','*','/') and x.typ=='d':
            helper={'+':'nr_add','-':'nr_sub','*':'nr_mul','/':'nr_mul'}[op]
            rhs=gl_double(1.0/a[1].a[0]) if op=='/' else expr(a[1])
            return f'{helper}({expr(a[0])},{rhs})'
        if op in ('<','<=','>','>=') and a[0].typ=='d':return f'({expr(a[0])}{op}{expr(a[1])})'
        if op=='neg':return '(0ul-'+expr(a[0])+')'
        if op=='not':return '(!'+expr(a[0])+')'
        if op in ('<','<=','>','>='):return f'(ordered({expr(a[0])}){op}ordered({expr(a[1])}))'
        if op in ('/','%'):return ('quotient' if op=='/' else 'remainder_bits')+'('+expr(a[0])+','+expr(a[1])+')'
        if op in ('+','-','*','==','!=','&&','||'):return '('+expr(a[0])+op+expr(a[1])+')'
        raise error(f'GPU subset: unsupported expression {op}')
    def stmt(x,indent):
        op,a=x.op,x.a;pad='    '*indent
        if op=='block':return [pad+'{',*[l for s in a[0] for l in stmt(s,indent+1)],pad+'}']
        if op=='while':return [pad+'while ('+expr(a[0])+')',*stmt(a[1],indent)]
        if op=='if':return [pad+'if ('+expr(a[0])+')',*stmt(a[1],indent),pad+'else',*stmt(a[2],indent)]
        if op=='decl':return [pad+TYPE[x.typ]+f' v{a[0]}='+expr(a[-1])+';']
        if op=='set':return [pad+f'v{a[0]}='+expr(a[1])+';']
        if op=='return':return [pad+'return '+expr(a[0])+';']
        if op=='callstmt':return [pad+expr(a[0])+';']
        raise error(f'GPU subset: unsupported statement {op}')
    lines=[HEADER]+([FLOAT_HELPERS] if floating else [])
    for f in order:
        lines.append(f'{TYPE[f.ret]} f{f.id}('+','.join(f'{TYPE[t]} v{i}' for i,t in enumerate(f.args))+')')
        lines.extend(stmt(f.body,0) if f.body.op=='block' else ['{ return '+expr(f.body)+'; }'])
    lines+=['void main() {',
            '    uint i=job.base+gl_GlobalInvocationID.x;',
            '    if (i>=job.count) return;',
            '    uint64_t seed=(uint64_t(job.seed_hi)<<32)|uint64_t(job.seed_lo);',
            f'    result_cells[i]=uint(f{kernel}(uint64_t(i),uint64_t(source_cells[i]),seed));',
            '}']
    return '\n'.join(lines)+'\n'

def build_spirv(glsl,error,*,stage='comp'):
    if stage not in ('comp','vert','frag'):raise error('unsupported SPIR-V stage')
    with tempfile.TemporaryDirectory(prefix='niral-gpu-') as t:
        src=Path(t)/('kernel.'+stage);out=Path(t)/'kernel.spv';src.write_text(glsl,encoding='utf-8')
        for tool,args in [('glslangValidator',['-V','--target-env','vulkan1.1','-S',stage,src,'-o',out]),('spirv-val',['--target-env','vulkan1.1',out])]:
            cmd=shutil.which(tool)
            if not cmd:raise error(f'{tool} is required to emit validated SPIR-V; --format glsl needs neither external tool')
            try:p=subprocess.run([cmd,*map(str,args)],capture_output=True,text=True,timeout=45)
            except subprocess.TimeoutExpired:raise error(f'{tool} timed out') from None
            if p.returncode:raise error(f'{tool} failed: '+(p.stderr or p.stdout).strip()[:4000])
        return out.read_bytes()

def c_header(spirv,kernel):
    """Embed validated code at build time; the runner does not load external shaders."""
    import struct
    words=struct.unpack('<'+'I'*(len(spirv)//4),spirv)
    # SPIR-V OpCapability=17, Float64 capability=10. Inspect the already
    # validated module instead of inferring optional features from host code.
    fp64=False;i=5
    while i<len(words):
        w=words[i];count=w>>16
        if not count or i+count>len(words):raise ValueError('malformed SPIR-V instruction')
        if (w&0xffff)==17 and count==2 and words[i+1]==10:fp64=True
        i+=count
    return (f'/* Generated by niral gpu-kernel; x23 kernel @{kernel}, Vulkan 1.1. */\n'
            f'#define NIRAL_KERNEL_ID {kernel}\n#define NIRAL_REQUIRES_FLOAT64 {int(fp64)}\nstatic const uint32_t niral_spirv[]={{\n'
            +'\n'.join(','.join(f'0x{w:08x}u' for w in words[i:i+8])+',' for i in range(0,len(words),8))
            +'\n};\n').encode('ascii')
