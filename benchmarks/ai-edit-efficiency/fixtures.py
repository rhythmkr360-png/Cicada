"""Fixed, public instructions, authored solutions and independent hold-out data."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Case:
    key: str
    task: str
    paths: tuple
    allowed: tuple
    project: tuple
    known: tuple
    reference: tuple
    wrong: tuple


def row(file,id,definition):
    return dict(file=file,id=id,definition=definition)


DEMO='demo.nr'
MATH='lib/math.nr'
AIR='examples/air-monitor'
AIR_FILES=('report.nr','calibrate.nr','report.nproj','calibrate.nproj',
           'lib/levels.nr','lib/levels.nmod','lib/trends.nr','lib/trends.nmod',
           MATH,'lib/math.nmod')
CASES=(
    Case('known_fibonacci',
         'In the demo, rewrite @4 Fibonacci iteratively, with no direct or indirect recursion. Preserve the existing behavior for all signed i64 inputs, including negative inputs and wrapping integer results. Keep all existing tests and program output.',
         (DEMO,),((DEMO,4),),(),(4,),
         (row(DEMO,4,'@4(i)i{?$0<2{^$0;}$1:=0;$2:=1;$3:=$0-1;~$3>0{$4:=$1+$2;$1=$2;$2=$4;$3=$3-1;}^$2;}'),),
         (row(DEMO,4,'@4(i)i{?$0<2{^$0;}^144;}'),)),
    Case('cold_shared_clamp',
         'In the air-monitor projects, change the single shared numeric normalizer so that it clamps integers to [0,10]. Both report and calibrate must use it through their existing module imports. Preserve their old behavior when all normalized values already lie in [0,10], all existing embedded tests, all exported names/imports and every other local helper (some modules reuse the same numeric ID). Do not duplicate the clamp or edit either consumer.',
         AIR_FILES,((MATH,1),),('report.nproj','calibrate.nproj'),(),
         (row(MATH,1,'@1(i)i{?$0<0{^0;}?$0>10{^10;}^$0;}'),),
         (row(MATH,1,'@1(i)i{?$0<0{^0;}?$0>11{^11;}^$0;}'),)),
    Case('broad_negative_guards',
         'Give every one of demo @1 through @5 the same input-domain rule: if any argument is negative, return zero of the correct result type. For all nonnegative arguments preserve existing behavior (including wraparound integer results, Euclidean GCD, and binary64 multiplication). Keep the entry point and existing tests unchanged. Edit all five definitions, not the callers or tests.',
         (DEMO,),tuple((DEMO,i) for i in range(1,6)),(),tuple(range(1,6)),
         (row(DEMO,1,'@1(ii)i{?$0<0||$1<0{^0;}^$0+$1;}'),
          row(DEMO,2,'@2(i)i{$1:=0;~$0>0{$1=$1+$0;$0=$0-1;}^$1;}'),
          row(DEMO,3,'@3(ii)i{?$0<0||$1<0{^0;}~$1!=0{$2:=$0%$1;$0=$1;$1=$2;}^$0;}'),
          row(DEMO,4,'@4(i)i{?$0<0{^0;}?$0<2{^$0;}:{^@4($0-1)+@4($0-2);}}'),
          row(DEMO,5,'@5(dd)d{?$0<0.0||$1<0.0{^0.0;}^$0*$1;}')),
         (row(DEMO,1,'@1(ii)i{?$0<0||$1<0{^0;}^$0+$1;}'),)),
)

# Public task text does not include these generated test programs or the reference patches.
# A runner must not expose them before submission.
def i64(v):
    return (v+(1<<63))%(1<<64)-(1<<63)


def fib(n):
    if n<0:return n
    a,b=0,1
    for _ in range(n):a,b=b,i64(a+b)
    return a


def heldout(case):
    if case.key=='known_fibonacci':
        ns=[-9223372036854775808,-7,-1,0,1,2,3,8,13,21,40,60,92,93,94,100,150,200,1000]
        return {DEMO:'\n'.join(f'&{200+j}=@4({n})=={fib(n)}' for j,n in enumerate(ns))+'\n'}
    if case.key=='broad_negative_guards':
        import math
        cases=[]
        for a,b in [(-5,4),(5,-4),(-5,-9),(0,0),(3,4),(9223372036854775807,1),(0,6),(84,30)]:
            cases += [f'@1({a},{b})=={0 if min(a,b)<0 else i64(a+b)}']
        for a,b in [(-5,4),(5,-4),(-5,-9),(0,0),(0,6),(6,0),(84,30),(13,17),(14,21)]:
            cases += [f'@3({a},{b})=={0 if min(a,b)<0 else math.gcd(a,b)}']
        for a in [-6,-1,0,1,2,3,8,13,21]:
            cases += [f'@2({a})=={0 if a<0 else a*(a+1)//2}',f'@4({a})=={max(fib(a),0)}']
        for a,b in [(-2.0,3.5),(2.0,-3.5),(-2.0,-3.5),(0.0,1.5),(2.0,3.5),(1.25,4.0)]:
            cases += [f'@5({a},{b})=={0.0 if min(a,b)<0 else a*b}']
        return {DEMO:'\n'.join(f'&{200+j}={cond}' for j,cond in enumerate(cases))+'\n'}
    # Test real consumer imports (not only math in isolation) on signed extremes,
    # empty, singleton, duplicates and random-looking values with included clamps.
    vals=([],[4],[-5,2],[1,7,7,2,10],[-3,20,7,14,1],
          [20,15,3,100],[-20,-19,0,8],[6,8,9],
          [0,9223372036854775807,9223372036854775807])
    out={}
    for name in ('report','calibrate'):
        checks=[]
        for i,values in enumerate(vals):
            cleaned=[max(0,min(10,v)) for v in values]
            mean=sum(cleaned)//len(values) if values else 0
            # The existing trends helper clamps positive differences of raw adjacent
            # readings. The chosen fixtures avoid i64 subtraction overflow.
            rise=max([0]+[max(0,min(10,b-a)) for a,b in zip(values,values[1:])])
            alloc=f'$0:I=I({len(values)});'+''.join(f'$0[{j}]={v};' for j,v in enumerate(values))
            cond=f'@{10 if name=="report" else 8}($0)=={mean}'
            if name=='report':cond+=f'&&@11($0)=={rise}'
            checks.append(f'&{200+i}{{{alloc}$1:b={cond};f($0);^$1;}}')
        out[name+'.nr']='\n'.join(checks)+'\n'
    out[MATH]='\n'.join(f'&{300+j}=@1({v})=={max(0,min(10,v))}'
                        for j,v in enumerate([-9223372036854775808,-11,-1,0,1,7,9,10,11,999,9223372036854775807]))+'\n'
    return out
