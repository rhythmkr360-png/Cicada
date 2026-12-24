"""Raw IEEE-bit differential tests through Niral's public source and packed CLI."""
import json,math,os,platform,random,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];CLI=ROOT/'niral.py'
OFF='--no-packed-doubles'
def cmd(*args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=15,env=env)
def doubles(*values):
    return struct.pack('<'+'d'*len(values),*values)
def words(*values):
    return struct.pack('<'+'Q'*len(values),*values)
def program(step,body,ret='$3',end=''):
    # Slots $0: buffer handle, $1/$2: byte cursor/bound, $3/$4: runtime doubles.
    # Store final cursor and scalar result as raw bits instead of printing a float.
    return '@1(iiidd)d{~$1<$2{'+body+f'$1=$1+{step};'+'}'+end+'!$1;^'+ret+';}'+'''
    @0()i{$0:=x5(x11(1));$1:=x5(x11(2));
    $2:=@1($0,x7($1,0),x7($1,8),x16($1,16),x16($1,24));
    x17($1,0,$2);x6(x11(3),$0);x6(x11(4),$1);^0;}'''

@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine() in ('x86_64','amd64'),
                     'Linux x86-64 native backend')
class PackedDoubles(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.d=Path(temp.name)
        self.src=self.d/'p.nr';self.exe=[self.d/k for k in ('on','off','O0')]
        self.files=[self.d/k for k in ('in','cfg','out','ret')]

    def cli(self,*args):
        rr=cmd(sys.executable,CLI,*args);self.assertEqual(rr.returncode,0,(args,rr.stderr));return rr.stdout

    def build(self,source,yes=True,fold=False,extra=()):
        self.src.write_text(source)
        for exe,opts in zip(self.exe,[('-O3',*extra),('-O3',OFF,*extra),('-O0',)]):
            self.cli('build',self.src,*opts,'-o',exe)
        c=json.loads(self.cli('opt-report',self.src,*extra))['counts']
        self.assertEqual(bool(c.get('packed_f64_record_loops')),yes,c)
        self.assertEqual(bool(c.get('packed_f64_ordered_folds')),fold,c)

    def case(self,data,start,stop,seed=0.0,scale=1.0,*,want=None,result=None,pos=None,error=None,env=None,variants=None):
        inp,cfg,out,ret=self.files;inp.write_bytes(data)
        cfg.write_bytes(struct.pack('<qqdd',start,stop,seed,scale))
        results=[]
        for exe in (self.exe if variants is None else variants):
            out.unlink(missing_ok=True);ret.unlink(missing_ok=True)
            r=cmd(exe,*self.files,env=env)
            results.append((r.returncode,r.stdout,r.stderr,out.read_bytes() if out.exists() else None,ret.read_bytes()[:8] if ret.exists() else None))
        for row in results[1:]:self.assertEqual(row,results[0])
        rc,s,e,b,v=results[0]
        if error is not None:
            self.assertEqual((rc,s,e,b,v),(70,b'',('Niral trap: '+error+'\n').encode(),None,None))
        else:
            self.assertEqual((rc,e),(0,b''))
            if pos is not None:self.assertEqual(s,str(pos).encode()+b'\n')
            if want is not None:self.assertEqual(b,want)
            if result is not None:self.assertEqual(v,result)
        return results[0]

    def test_dyn_coefficients_finite_arithmetic_unaligned_odd_and_even(self):
        self.build(program(8,'$5:=x16($0,$1);x17($0,$1,($5-$3)*$4+0.125);'))
        for n in range(34):
            a=(n+3)%13;v=[(k*13-29)/7 for k in range(n)]
            data=b'A'*a+doubles(*v)+b'guard'
            want=b'A'*a+doubles(*[(x+0.25)*(-1.75)+0.125 for x in v])+b'guard'
            self.case(data,a,a+n*8,-.25,-1.75,want=want,result=doubles(-.25),pos=a+n*8)
        self.assertIn(b'\x66\x0f\x59',self.exe[0].read_bytes())

    def test_interleaved_in_place_transform_preserves_source_fields_and_padding(self):
        body='$5:=x16($0,$1+8);x17($0,$1+8,-x16($0,$1)*0.5);x17($0,$1,x16($0,$1+8)+$5);'
        self.build(program(16,body))
        for n in range(1,17):
            a=n%8;uv=[(k+.5,3*k-.125) for k in range(n)];raw=doubles(*(x for pair in uv for x in pair))
            want=doubles(*(q for u,v in uv for q in (-u*.5+v,-u*.5)))
            self.case(b'q'*a+raw+b'z',a,a+n*16,want=b'q'*a+want+b'z',pos=a+n*16)

    def test_one_member_untouched_and_capture_repeated_across_rounds(self):
        self.build(program(16,'$5:=x16($0,$1);$5=$5/$4;x17($0,$1,$5+$4);'))
        raw=b''.join(doubles(i/5)+words(0x7ff0000000000001+i) for i in range(77))
        want=b''.join(doubles((i/5)/3.25+3.25)+words(0x7ff0000000000001+i) for i in range(77))
        self.case(raw,0,len(raw),scale=3.25,want=want)

    def test_strict_ordered_reduction_must_not_be_a_horizontal_sum(self):
        self.build(program(8,'$5:=x16($0,$1)*$4;$3=$3+$5;'),fold=True)
        for v in ([1e16,1.,-1e16,1.]*9,[0.0,-0.0],[1e16,1.,2.,-1e16,-1.],[]):
            total=-0.
            for x in v:total+=x*1.
            b=doubles(*v);self.case(b,0,len(b),seed=-0.,scale=1.,result=doubles(total),want=b)
        self.assertIn(b'\xf2\x0f\x58',self.exe[0].read_bytes())

    def test_shared_result_store_and_ordered_subtraction(self):
        self.build(program(8,'$5:=s(x16($0,$1));x17($0,$1,$5);$3=$3-$5;'),fold=True)
        for n in (1,2,3,22,57):
            v=[abs(k*0.375-4.0) for k in range(n)];total=1.0
            for x in v:total-=math.sqrt(x)
            b=doubles(*v);self.case(b,0,len(b),seed=1.,want=doubles(*(math.sqrt(x) for x in v)),result=doubles(total))

    def test_raw_ieee_words_and_two_nan_operands(self):
        S=1<<63;I=0x7ff0000000000000;Q=1<<51
        edge=[0,1,2,(1<<52)-1,1<<52,0x3ff0000000000000,I-1,I,I|Q|151,I|83]
        vals=[s^v for s in (0,S) for v in edge]
        rng=random.Random(21007)
        pairs=[(u,v) for u in vals for v in vals]+[(rng.getrandbits(64),rng.getrandbits(64)) for _ in range(402)]
        b=words(*(v for pair in pairs for v in pair))
        # Niral emitter order, not Python's choice of NaN payload.
        for op in ('+','-','*','/'):
            self.build(program(16,'x17($0,$1,x16($0,$1)'+op+'x16($0,$1+8));'))
            self.case(b,0,len(b))
        self.build(program(8,'x17($0,$1,-x16($0,$1));'))
        self.case(words(*vals),0,8*len(vals),want=words(*(v^S for v in vals)))

    def test_empty_invalid_handle_and_original_guard_failure(self):
        self.build(program(16,'x17($0,$1,x16($0,$1)+0.5);'))
        b=doubles(1.,2.,3.) # not a multiple of the stride; only field 0 accessed
        self.case(b,0,24,want=doubles(1.5,2.,3.5),pos=32)
        self.case(b,0,40,error='buffer access out of bounds')
        self.case(b,-1,16,error='buffer access out of bounds')
        self.build(program(8,'x17($0,$1,x16($0,$1)+$4);').replace('@1($0,x7','@1(i(x16($1,16)),x7'))
        self.case(b,9,5,seed=-4.,want=b,pos=9)
        self.case(b,0,8,seed=-4.,error='invalid buffer handle')

    def test_controls_fail_closed_and_preserve_errors(self):
        bad=[
            'x17($0,$1,x16($0,$1+$3)+1.0);'.replace('$1+$3','$1+i($3)'), # unproved address
            'x17($0,$1,x16($0,$1+1)+1.0);',  # wide overlapping/partial field
            'x17($0,$1,d(x7($0,$1))+1.0);',
            'x17($0,$1,x16($0,$1)+$3);$3=$3*$4;',  # loop-carried product
            '$3=x16($0,$1)+$3;',                    # no FP operand reassociation
            'x17($0,$1,x16($0,$1)+$4);!$3;',        # visible output
            '?$4>0.0{x17($0,$1,x16($0,$1)+$4);}',
            'x17($0,$1,x16($0,$1));',               # no useful arithmetic
            '$3=$3+1.0/x16($0,$1);x17($0,$1,$3);', # output depends on carried acc
        ]
        for body in bad:
            self.src.write_text(program(16,body));self.assertFalse(json.loads(self.cli('opt-report',self.src))['counts'].get('packed_f64_record_loops'),body)
        body='x17($0,$1,x16($0,$1)+d(1/i($4)));'
        self.build(program(8,body),False)
        self.case(doubles(1.,2.),0,16,scale=0.,error='division by zero')

    def test_separate_inclusive_induction_preserves_both_final_cursors(self):
        f=program(8,'x17($0,$1,x16($0,$1)+$4);')
        f=f.replace('~$1<$2{','$5:=$1;~$5<=$2{').replace('$1=$1+8;}!$1;','$1=$1+8;$5=$5+1;}!$5;!$1;')
        self.build(f)
        for n in range(12):
            start=5;limit=start+n-1;raw=b'abcde'+doubles(*(i-.5 for i in range(n)))
            result=self.case(raw,start,limit,scale=1.5,want=b'abcde'+doubles(*(i+1. for i in range(n))))
            self.assertEqual(result[1],f'{start+n}\n{start+8*n}\n'.encode())

    def test_cli_ablation_packed_encoding_budget_and_levels(self):
        self.src.write_text((ROOT/'benchmarks/packed-doubles/uv.nr').read_text())
        nb=self.d/'file.nb';self.cli('pack',self.src,'-o',nb)
        for flags in ([],[OFF]):
            for f,e in zip((self.src,nb),self.exe):self.cli('build',f,*flags,'-o',e)
            self.assertEqual(self.exe[0].read_bytes(),self.exe[1].read_bytes())
        for flags in (['-O0'],['-O1'],['-O2'],['-Os'],[OFF],['--no-hoist-buffer-ranges'],['--no-inline-buffers']):
            self.assertFalse(json.loads(self.cli('opt-report',self.src,*flags))['counts'].get('packed_f64_record_loops'))
        code=''.join(f'${5+i}:=s(x16($0,$1)+{i+1}.0);' for i in range(12))
        self.build(program(8,code+'x17($0,$1,'+'+'.join(f'${5+i}' for i in range(12))+');'),False)
        for path in ['compact-input/image.nr','volume-rays/volume.nr']:
            p=ROOT/'benchmarks'/path
            for e,flags in zip(self.exe,([], [OFF])):self.cli('build',p,*flags,'-o',e)
            self.assertEqual(self.exe[0].read_bytes(),self.exe[1].read_bytes())

    @unittest.skipUnless(shutil.which('cc'),'requires C compiler for external FP control fixture')
    def test_rounding_modes_denormals_and_first_unmasked_exception(self):
        c=self.d/'setup.c';so=self.d/'setup.so'
        c.write_text(r'''
#define _GNU_SOURCE
#include <stdlib.h>
#include <signal.h>
#include <string.h>
#include <unistd.h>
#include <xmmintrin.h>
static void fault(int sig,siginfo_t *i,void *ctx){
    if(i->si_code==FPE_FLTDIV)write(2,"divide\n",7);else write(2,"other\n",6);
    _exit(83);
}
__attribute__((constructor)) static void mode(void){
    unsigned char fx[512] __attribute__((aligned(16)));unsigned mask;
    __asm__ volatile("fxsave %0":"=m"(fx));memcpy(&mask,fx+28,4);if(!mask)mask=0xffbf;
    const char *s=getenv("NR_FP");if(!s)return;
    if(strcmp(s,"trap")==0){
        struct sigaction sa={0};sa.sa_sigaction=fault;sa.sa_flags=SA_SIGINFO;sigaction(SIGFPE,&sa,0);
        _mm_setcsr((_mm_getcsr() & ~0x3fu) & ~((1u<<7)|(1u<<9)));return;
    }
    _mm_setcsr((_mm_getcsr() & ~0xe040u) | ((unsigned)strtoul(s,0,0)&mask));
}
''')
        r=cmd('cc','-O2','-msse2','-fPIC','-shared',c,'-o',so);self.assertEqual(r.returncode,0,r.stderr)
        self.build(program(8,'x17($0,$1,(x16($0,$1)*$3+$4)/2.0);'))
        u=[1,2,3,(1<<52)-1,1<<52,(1<<52)+1,0x3ff0000000000001,0x7fefffffffffffff]
        data=words(*(s|v for v in u for s in (0,1<<63)))
        for mode in range(4):
            for denorm in (0,0x8040):
                self.case(data,0,len(data),seed=1.,scale=0.,env={**os.environ,'LD_PRELOAD':str(so),'NR_FP':str((mode<<13)|denorm)})
        # Scalar record 0 divides by zero. Record 1 would sqrt a negative;
        # that invalid fault would preempt the former if packed speculatively.
        self.build(program(16,'x17($0,$1,s(x16($0,$1))+1.0/x16($0,$1+8));'))
        self.files[0].write_bytes(doubles(4.,0.,-1.,1.))
        self.files[1].write_bytes(struct.pack('<qqdd',0,32,0.,0.))
        for e in self.exe:
            r=cmd(e,*self.files,env={**os.environ,'LD_PRELOAD':str(so),'NR_FP':'trap'})
            self.assertEqual((r.returncode,r.stderr),(83,b'divide\n'))

if __name__=='__main__':unittest.main()
