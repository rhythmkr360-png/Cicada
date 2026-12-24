"""Differential tests of checked record vectorization; no machine SIMD oracle."""
import json
from pathlib import Path
import platform
import random
import struct
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'niral.py'
OFF = '--no-packed-bytes'
MIN, MAX = -(1 << 63), (1 << 63)-1


def signed(v):
    return ((v + (1 << 63)) & ((1 << 64)-1)) - (1 << 63)


def run(*args):
    p = subprocess.run(list(map(str,args)),capture_output=True,timeout=12)
    return p.returncode,p.stdout,p.stderr


WRAPPER = """
@0()i{
 $0:=x5(x11(1));$1:=x5(x11(2));
 $2:=@1($0,x7($1,0),x7($1,8),x7($1,16));
 !$2;x6(x11(3),$0);^0;
}"""


def program(step, body):
    return '@1(iiii)i{~$1<$2{'+body+f'$1=$1+{step};'+'}!$1;^$3;}'+WRAPPER


@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine() in ('x86_64','amd64'),
                     'Linux x64 native checked buffers')
class PackedBytes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name);self.src=self.d/'program.nr'
        self.input,self.cfg,self.out = (self.d/x for x in ('in','cfg','out'))
        self.exe = tuple(self.d/x for x in ('on','off','O0'))

    def cli(self,*args):
        rc,s,e=run(sys.executable,CLI,*args)
        self.assertEqual(rc,0,(args,e));return s

    def build(self,src,lanes):
        self.src.write_text(src)
        for exe,opt in zip(self.exe, [('-O3',),('-O3',OFF),('-O0',)]):
            self.cli('build',self.src,*opt,'-o',exe)
        c=json.loads(self.cli('opt-report',self.src))['counts']
        self.assertEqual(c.get('packed_byte_record_loops',0)>0, bool(lanes), c)
        if lanes:self.assertGreater(c.get(f'packed_record_lanes_{lanes}',0),0,c)
        self.assertNotIn('packed_byte_record_loops', json.loads(self.cli('opt-report',self.src,OFF))['counts'])

    def case(self,b,start,end,seed,want_mem,want_text,error=None):
        self.input.write_bytes(b);self.cfg.write_bytes(struct.pack('<qqq',start,end,seed))
        for exe in self.exe:
            self.out.unlink(missing_ok=True)
            rc,s,e=run(exe,self.input,self.cfg,self.out)
            self.assertEqual((rc,s,e),(70 if error else 0,want_text.encode(),
                     ('Niral trap: '+error+'\n').encode() if error else b''),(exe,start,end))
            self.assertEqual(self.out.read_bytes() if self.out.exists() else None,want_mem)

    def records(self,step,body,oracle,lanes, *, exhaustive=False):
        self.build(program(step,body),lanes)
        rng=random.Random(13565+step+lanes)
        cases = [(n,(3*n+1)%9) for n in range(2*lanes+4)]
        data = [bytes(rng.randrange(256) for _ in range(k+n*step+(n%5))) for n,k in cases]
        if exhaustive:
            if step==1: payload=bytes(range(256))*2
            elif step==2: payload=b''.join(struct.pack('<H',n) for n in range(65536))
            else: payload=bytes(rng.randrange(256) for _ in range(2200*step))
            cases.append((len(payload)//step,3));data.append(b'abc'+payload+b'!')
        for i,((n,k),b) in enumerate(zip(cases,data)):
            seed=(MAX-9,MIN+5,-57)[i%3]
            m=bytearray(b);v=seed
            for j in range(k,k+n*step,step):
                rec,x=oracle(bytes(m[j:j+step]));m[j:j+step]=rec;v=signed(v+x)
            self.case(b,k,k+n*step,seed,bytes(m),f'{k+n*step}\n{v}\n')

    def test_sixteen_byte_lanes_raw_mask_after_store_and_wrapping_seed(self):
        self.records(1,'$4:=255-x2($0,$1);x3($0,$1,$4);$3=$3+i(x2($0,$1)!=1);',
            lambda r:(bytes([255-r[0]]), int(255-r[0]!=1)),16,exhaustive=True)
        # This really used packed-byte subtraction, comparison and reduction.
        b=self.exe[0].read_bytes()
        for op in (b'\x66\x0f\xf8',b'\x66\x0f\x74',b'\x66\x0f\xf6'):
            self.assertIn(op,b)

    def test_eight_word_lanes_byte_square_and_scalar_tail(self):
        self.records(1,'$4:=x2($0,$1);$5:=($4*$4+128)/256;x3($0,$1,$5);$3=$3-$5;',
            lambda r:(bytes([(r[0]*r[0]+128)//256]),-((r[0]*r[0]+128)//256)),8,exhaustive=True)

    def test_four_dword_lanes_u32_intermediate_then_narrow(self):
        self.records(1,'$4:=x2($0,$1);$5:=($4*$4+65536)/512;x3($0,$1,$5);$3=$3+$5;',
            lambda r:(bytes([(r[0]*r[0]+65536)//512]),(r[0]*r[0]+65536)//512),4,exhaustive=True)

    def test_full_u16_domain_channels_and_same_record_store_forwarding(self):
        def oracle(r):
            a,b = r;v=(255-a+b)//2;w=(v+b)%256
            return bytes((v,w)), -int(w>v)
        self.records(2,'$4:=x2($0,$1+1);$5:=(255-x2($0,$1)+$4)/2;'
            'x3($0,$1,$5);$6:=(x2($0,$1)+$4)%256;x3($0,$1+1,$6);$3=$3-i($6>$5);',
            oracle,8,exhaustive=True)

    def test_u16_repack_preserves_unsigned_high_bit_and_unwritten_byte(self):
        def oracle(r):
            v=(r[0]*r[1]+65536)//512;return bytes((v,r[1])),v
        self.records(2,'$4:=(x2($0,$1)*x2($0,$1+1)+65536)/512;x3($0,$1,$4);$3=$3+$4;',
            oracle,4,exhaustive=True)

    def test_packed_dwords_preserve_two_channels_repeated_value(self):
        def oracle(r):
            a,b,c,d=r;y=(23*a+137*b+96*d+128)//256
            return bytes((y,b,255-y,d)),y
        self.records(4,'$4:=(23*x2($0,$1)+137*x2($0,$1+1)+96*x2($0,$1+3)+128)/256;'
            'x3($0,$1,$4);x3($0,$1+2,255-x2($0,$1));$3=$4+$3;',
            oracle,4,exhaustive=True)

    def test_separate_inclusive_counter_unaligned_offset_and_last_value(self):
        src='''@1(iiii)i{$4:=$1+1;~$1<=$2{$5:=x2($0,$4);$3=$3+i($5==0);
                  $4=$4+2;$1=$1+1;}!$4;!$1;^$3;}'''+WRAPPER
        self.build(src,8)
        for n in range(30):
            start=3;end=3+n-1;k=4;b=bytes((i*7)%17 for i in range(k+2*n))
            self.case(b,start,end,19,b,f'{k+2*n}\n{start+n}\n{19+sum(b[j]==0 for j in range(k,k+2*n,2))}\n')

    def test_full_span_slow_path_faults_or_succeeds_on_partial_records(self):
        self.build(program(4,'$4:=255-x2($0,$1);x3($0,$1,$4);$3=$3+$4;'),4)
        orig=bytes(range(11))
        for begin,end in ((3,10),(1,8),(9,11),(3,3),(11,4)):
            b=bytearray(orig);k=begin;s=0
            while k<end:
                b[k]=255-b[k];s+=b[k];k+=4
            self.case(orig,begin,end,0,bytes(b),f'{k}\n{s}\n')
        for begin,end in ((-1,3),(1,18),(MAX-1,MAX)):
            self.case(orig,begin,end,0,None,'','buffer access out of bounds')

    def test_invalid_handle_zero_trip_and_observable_scalar_errors(self):
        self.build(program(1,'$4:=x2($0,$1);$3=$3+i($4==1);').replace(
            '$2:=@1($0,','$2:=@1(x10()-5,'),16)
        self.case(b'hello',3,3,99,b'hello','3\n99\n')
        self.case(b'hello',3,4,99,None,'','invalid buffer handle')
        # Value may overflow a byte; even if overwritten by the next store,
        # the first store must still report the source trap.
        self.build(program(1,'x3($0,$1,x2($0,$1)+1);x3($0,$1,0);'),0)
        self.case(b'x'*18+b'\xff',0,19,0,None,'','byte out of range')

    def test_nonlocal_dependencies_calls_and_possible_errors_decline(self):
        sources=[
            'x3($0,$1,$3);',                                 # unknown byte range
            '$3=$3+(x2($0,$1)-19);',                         # negative before sum
            '$3=$3+x2($0,$1)/$3;',                           # possible zero
            '$3=$3+x2($0,$1)/3;',                            # unsupported divisor
            '$3=$3+x2($0,$1+1);',                            # cross-record
            'x3($0,$1,i(d(x2($0,$1))*0.5));',                # FP effects
            '$3=$3+i(x2($0,$1)==0);!$3;',                    # intermediate visible
            '$3=$3+i(x2($0,$1)==0);$3=$3+x2($0,$1);',         # extra carried update
            'x3($0,$1,x3($0,$1,x2($0,$1)));',                # nested write
            '$3=$3+i(x2($0,$1)==0);x3($0,$1,$3%256);',       # reads carried value
        ]
        for body in sources:
            self.src.write_text(program(1,body))
            self.assertNotIn('packed_byte_record_loops',json.loads(self.cli('opt-report',self.src))['counts'],body)
        self.build(program(1,'$3=$3+x2($0,$1)/$3;'),0)
        self.case(b'z'*40,0,40,0,None,'','division by zero')

    def test_register_pressure_refuses_cleanly(self):
        ds=''.join(f'${4+i}:=i(x2($0,$1)=={i});' for i in range(9))
        val='+'.join(f'${4+i}' for i in range(9))
        self.build(program(1,ds+'x3($0,$1,'+val+');'),0)
        data=bytes(range(64))
        self.case(data,0,64,11,bytes(int(v<9) for v in data),'64\n11\n')

    def test_ablation_packed_input_lower_levels_and_map_abi(self):
        self.src.write_text((ROOT/'benchmarks/real-world/grayscale.nr').read_text())
        nb=self.d/'program.nb';self.cli('pack',self.src,'-o',nb)
        for f in (self.src,nb):
            for i,flags in enumerate(([],[OFF],['-O0'],['-O1'],['-O2'],['-Os'])):
                c=json.loads(self.cli('opt-report',f,*flags))['counts']
                self.assertEqual(bool(c.get('packed_byte_record_loops')),not i)
        self.cli('build',self.src,'-o',self.exe[0]);self.cli('build',nb,'-o',self.exe[1])
        self.assertEqual(self.exe[0].read_bytes(),self.exe[1].read_bytes())
        for f in ('compact-input/image.nr','volume-rays/volume.nr'):
            src=ROOT/'benchmarks'/f
            for e,flags in zip(self.exe,([], [OFF])):
                self.cli('build',src,*flags,'-o',e)
            self.assertEqual(self.exe[0].read_bytes(),self.exe[1].read_bytes())
