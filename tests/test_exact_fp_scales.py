"""Strict scalar IEEE binary64 scaling in Niral's native x86-64 emitter."""
import json,math,os,platform,random,shutil,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import niral,native_x64
from typed_x64 import exact_scale_reciprocal_bits as inverse
SIGN=1<<63; FRAC=(1<<52)-1; INF=0x7ff<<52; QUIET=1<<51
def frombits(word):return struct.unpack('<d',struct.pack('<Q',word))[0]
def parse(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs
def cmd(*args,env=None):return subprocess.run(list(map(str,args)),capture_output=True,timeout=60,env=env)
def img(fs,enabled,**kw):
    stats={};b=native_x64.generate(fs,report=stats,exact_fp_scales=enabled,**kw);return b,stats

def nearest(word, divisor_exp, divisor_negative):
    """Integer-only round-to-nearest-even oracle, including tiny halfways."""
    e=(word>>52)&0x7ff; frac=word&FRAC
    sign=(word&SIGN)^(SIGN if divisor_negative else 0)
    if e==0x7ff:
        # Native SSE quiets a signalling numerator; divisor is never NaN.
        return word|QUIET if frac else sign|INF
    if not e and not frac:return sign
    mant=((1<<52)|frac) if e else frac
    power=(e-1023-52 if e else -1074)-divisor_exp
    top=power+mant.bit_length()-1
    if top>1023:return sign|INF
    if top>=-1022:return sign|((top+1023)<<52)|((mant<<(53-mant.bit_length()))&FRAC)
    shift=power+1074
    if shift>=0:units=mant<<shift
    else:
        den=1<<-shift;units,rem=divmod(mant,den)
        if 2*rem>den or (2*rem==den and units&1):units+=1
    return sign|units  # includes rounding largest subnormal up to min normal

class ExactScaleEligibility(unittest.TestCase):
    def test_every_normal_signed_exponent_and_neighbor(self):
        for sign in (0,SIGN):
            for e in range(1,2046):
                bits=sign|(e<<52);other=sign|((2046-e)<<52)
                self.assertEqual(inverse(frombits(bits)),other)
                self.assertEqual(inverse(frombits(other)),bits)
                self.assertIsNone(inverse(frombits(bits+1)))
                self.assertIsNone(inverse(frombits(bits|FRAC)))
    def test_specials_subnormals_and_largest_power_stay_divisions(self):
        for sign in (0,SIGN):
            for word in (0,1,(1<<51),FRAC,2046<<52,(2046<<52)|FRAC,INF,INF|1,INF|QUIET|1):
                self.assertIsNone(inverse(frombits(sign|word)))
        self.assertIsNone(inverse(3.0));self.assertNotEqual(5.0/3.0,5.0*(1.0/3.0))
    def test_levels_and_cross_target_preserve_abi(self):
        src='@0()i{$0:=0;$1:=1.0;~$0<3{$1=$1/2.0;$0=$0+1;}^i($1*8.0);}'
        for level in ('0','1','2','s'):
            self.assertEqual(img(parse(src),True,opt=level)[0],img(parse(src),False,opt=level)[0])
        for kwargs,magic in [({'target':'linux-x64'},b'\x7fELF'),({'target':'linux-x64','freestanding':True},b'\x7fELF'),({'target':'windows-x64'},b'MZ')]:
            new,st=img(parse(src),True,opt='3',**kwargs);old,_=img(parse(src),False,opt='3',**kwargs)
            self.assertTrue(new.startswith(magic));self.assertNotEqual(new,old)
            self.assertGreater(st['exact_binary64_scales'],0)
    def test_dynamic_divisor_and_rounded_inverse_not_optimized(self):
        for rhs in ('$1','3.0','0.0','-0.0','2.0000000000000004','8.98846567431158e307','5.0e-324'):
            src='@0()i{$0:=x5(x11(1));$1:=x16($0,8);!x16($0,0)/('+rhs+');^0;}'
            new,r=img(parse(src),True);old,_=img(parse(src),False)
            self.assertFalse(r.get('exact_binary64_scales'));self.assertEqual(new,old)

@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower()=='x86_64','native Linux x86-64 execution')
class ExactScaleExecution(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def exe(self,fs,on):
        b,r=img(fs,on);p=self.d/('new' if on else 'old');p.write_bytes(b);p.chmod(0o755);return p,r
    @staticmethod
    def program(divisors):
        # Explicitly apply several distinct literal scalar divisions to *one
        # dynamic value*. Read/write raw IEEE words, not decimal strings.
        lines=''.join('x17($1,($2*'+str(len(divisors))+'+'+str(j)+')*8,$3/('+repr(c)+'));' for j,c in enumerate(divisors))
        return '@0()i{$0:=x5(x11(1));$1:=x0(x1($0)*'+str(len(divisors))+');$2:=0;~$2<x1($0)/8{$3:=x16($0,$2*8);'+lines+'$2=$2+1;}x6(x11(2),$1);^0;}'
    def compare(self,divs,words,env=None):
        src=self.program(divs);buf=struct.pack('<%dQ'%len(words),*words);inp=self.d/'in';inp.write_bytes(buf);results=[]
        for on in (False,True):
            exe,r=self.exe(parse(src),on)
            self.assertEqual(r.get('exact_binary64_scales',0),sum(inverse(c) is not None for c in divs) if on else 0)
            out=self.d/('out'+str(on));p=cmd(exe,inp,out,env=env);self.assertEqual((p.returncode,p.stderr),(0,b''))
            results.append(out.read_bytes())
        self.assertEqual(results[0],results[1]);self.assertEqual(len(results[1]),8*len(words)*len(divs))
        return struct.unpack('<%dQ'%(len(words)*len(divs)),results[1])
    def test_integer_reference_all_numerator_exponents_and_ieee_edges(self):
        edge=[0,1,2,3,4,5,FRAC-1,FRAC,1<<52,(1<<52)+1,(1023<<52)-1,1023<<52,(1023<<52)+1,(2046<<52)|FRAC,INF,INF|QUIET|177,INF|119]
        rng=random.Random(9471)
        words=[sign|q for sign in (0,SIGN) for q in edge]
        words+= [(e<<52)|rng.getrandbits(52)|(SIGN if e%2 else 0) for e in range(2048)]
        exps=[(-1022,True),(-1022,False),(-513,False),(-50,True),(-1,True),(0,True),(0,False),(1,False),(1,True),(4,False),(511,True),(1022,False)]
        divs=[math.ldexp(-1.0 if neg else 1.0,e) for e,neg in exps]
        actual=self.compare(divs,words)
        expect=tuple(nearest(v,e,neg) for v in words for e,neg in exps)
        self.assertEqual(actual,expect)
    @unittest.skipUnless(shutil.which('cc'),'C compiler for MXCSR test fixture')
    def test_rounding_modes_and_denormal_modes_bit_identical(self):
        src=self.d/'mode.c';so=self.d/'mode.so'
        src.write_text(r"""
#include <stdlib.h>
#include <string.h>
#include <xmmintrin.h>
__attribute__((constructor)) static void mode(void) {
  const char *v = getenv("NIRAL_TEST_MXCSR");
  if (!v) return;
  /* DAZ is optional even with SSE2. Use only processor-supported bits. */
  unsigned char image[512] __attribute__((aligned(16)));
  unsigned mask;
  __asm__ volatile("fxsave %0" : "=m"(image));
  memcpy(&mask, image+28, sizeof mask);
  if (!mask) mask=0xffbf;
  unsigned desired=(unsigned)strtoul(v, 0, 0) & mask;
  _mm_setcsr((_mm_getcsr() & ~(0x6000u|0x8040u)) | desired);
}
""")
        p=cmd('cc','-O2','-msse2','-shared','-fPIC',src,'-o',so);self.assertEqual(p.returncode,0,p.stderr)
        divs=[2.0,-2.0,0.5,-0.5,math.ldexp(1.,1022),math.ldexp(1.,-1022)]
        words=[1,SIGN|1,3,SIGN|3,FRAC,FRAC+1,FRAC+2,INF-1,SIGN|(INF-1)]
        for mode in range(4):  # nearest, down, up, zero
            for denorm in (0,0x8040): # gradual; flush results and zero denorm inputs
                env={**os.environ,'LD_PRELOAD':str(so),'NIRAL_TEST_MXCSR':str((mode<<13)|denorm)}
                out=self.compare(divs,words,env)
                self.assertEqual(out[0],1 if mode==2 and not denorm else 0)
                self.assertEqual(out[len(divs)],SIGN|(1 if mode==1 and not denorm else 0))
    def test_numerator_runs_once_and_prior_traps_remain_first(self):
        src='@1(i)d{!$0;^d($0);}@0()i{!@1(5)/(-2.0);^0;}'
        for enabled in (False,True):
            exe,r=self.exe(parse(src),enabled);p=cmd(exe);self.assertEqual((p.returncode,p.stdout,p.stderr),(0,b'5\n-2.5\n',b''))
            self.assertEqual(bool(r.get('exact_binary64_scales')),enabled)
        src='@0()i{$0:=x0(0);!23;!x16($0,0)/8.0;^0;}'
        err=[]
        for enabled in (False,True):
            exe,r=self.exe(parse(src),enabled);p=cmd(exe);self.assertEqual((p.returncode,p.stdout),(70,b'23\n'));err.append(p.stderr)
        self.assertTrue(err[0]);self.assertEqual(err[0],err[1])
    def test_cli_source_packed_build_and_ablation(self):
        s=self.d/'scale.nr';s.write_text('@0()i{!d(x10())/(-8.0);^0;}');nb=self.d/'scale.nb';cli=[sys.executable,ROOT/'niral.py']
        self.assertEqual(cmd(*cli,'pack',s,'-o',nb).returncode,0)
        for flags in ([],['--no-exact-fp-scales']):
            bins=[]
            for j,p in enumerate((s,nb)):
                exe=self.d/str(j);build=cmd(*cli,'build',p,'-O','3',*flags,'-o',exe);self.assertEqual(build.returncode,0,build.stderr)
                run=cmd(exe);self.assertEqual((run.returncode,run.stdout),(0,b'-0.125\n'));bins.append(exe.read_bytes())
                r=cmd(*cli,'opt-report',p,'-O','3',*flags);self.assertEqual(json.loads(r.stdout)['counts'].get('exact_binary64_scales',0),0 if flags else 1)
            self.assertEqual(bins[0],bins[1])
        p=cmd(*cli,'build',s,'--backend','c','--no-exact-fp-scales','-o',self.d/'no')
        self.assertEqual(p.returncode,2);self.assertIn(b'direct native backend only',p.stderr)
