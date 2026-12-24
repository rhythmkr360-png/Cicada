"""Checked loop metadata: observable behavior, threshold, invalidation and ABI."""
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
CLI = ROOT / "niral.py"
OFF = "--no-eager-buffer-descriptors"
IMIN, IMAX = -(1 << 63), (1 << 63) - 1


def run(*args):
    p = subprocess.run(list(map(str, args)), capture_output=True, timeout=20)
    return p.returncode, p.stdout, p.stderr


def trapped(msg):
    return f"Niral trap: {msg}\n".encode()


# Payload uses op, byte offset, 64 raw data bits. The same target has length,
# byte and word uses. Its handle can be live, freed, unused or out of range.
OPS = """
@0()i{
 $0:=x5(x11(1));$1:=x7($0,0);$2:=x0($1);$3:=x7($0,8);
 ?$3==1{x4($2);} ?$3==2{$2=-1;} ?$3==3{$2=65537;}
 ?$3==4{$2=65536;} ?$3==5{$2=-9223372036854775808;}
 $4:=16;$5:=x1($0);
 ~$4<$5{
  $6:=x7($0,$4);$7:=x7($0,$4+8);$8:=x7($0,$4+16);!$6;
  ?$6==0{!x3($2,$7,$8);} ?$6==1{!x2($2,$7);}
  ?$6==2{!x8($2,$7,$8);} ?$6==3{!x7($2,$7);}
  ?$6==4{!x17($2,$7,x16($0,$4+16));!x7($2,$7);}
  ?$6==5{!x1($2);} $4=$4+24;
 }^0;
}"""


def reference(size, invalid, actions):
    mem = bytearray(size)
    lines, err = [], None
    for op, ix, val in actions:
        lines.append(op)
        width = 1 if op in (0, 1) else 8
        if invalid:
            err = 'invalid buffer handle'
        elif op == 5:
            lines.append(size)
            continue
        elif not 0 <= ix <= size - width:
            err = 'buffer access out of bounds'
        elif op == 0 and not 0 <= val <= 255:
            err = 'byte out of range'
        if err:
            break
        if op in (0, 2, 4):
            mem[ix:ix+width] = val.to_bytes(width, 'little', signed=width == 8)
        if op == 4:
            lines.append(0)
        lines.append(int.from_bytes(mem[ix:ix+width], 'little', signed=width == 8))
    return (70 if err else 0, ''.join(f'{x}\n' for x in lines).encode(),
            trapped(err) if err else b'')


@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine() in ('x86_64','amd64'),
                     'native checked Linux x86-64 programs')
class BufferDescriptors(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.p = self.d / 'program.nr'

    def compile(self, src, *, eager=True):
        self.p.write_text(src)
        self.exe = (self.d/'eager', self.d/'lazy', self.d/'baseline')
        for exe, flags in zip(self.exe, [('-O3',), ('-O3', OFF), ('-O0',)]):
            rc, _, err = run(sys.executable, CLI, 'build', self.p, '-o', exe, *flags)
            self.assertEqual(rc, 0, err)
        rr = [json.loads(run(sys.executable, CLI, 'opt-report', self.p, *flags)[1])['counts']
              for flags in ([], [OFF])]
        self.assertEqual(rr[0].get('eager_buffer_descriptors', 0)>0, eager, rr[0])
        self.assertEqual(rr[1].get('eager_buffer_descriptors', 0), 0)
        return rr[0]

    def check(self, args, want):
        for exe in self.exe:
            self.assertEqual(run(exe, *args), want, (exe, args))

    def test_independent_byte_word_reference_and_invalid_first_fault(self):
        stats = self.compile(OPS)
        self.assertGreater(stats['eager_descriptor_lengths'], 0)
        self.assertGreater(stats['eager_descriptor_accesses'], 0)
        cfg = self.d/'input'
        def one(n, mode, actions):
            cfg.write_bytes(struct.pack('<qq',n,mode)+b''.join(struct.pack('<qqq',*t) for t in actions))
            self.check([cfg], reference(n,mode,actions))
        for size in (*range(11), 17, 31):
            for offset in (IMIN,-1,0,1,size-8,size-7,size-1,size,IMAX):
                for op in (1,3):
                    one(size,0,[(5,0,0),(op,offset,-1)])
        for mode in range(1,6):
            # A probed invalid handle does not fault before the first access.
            one(8,mode,[])
            for op in range(6):
                one(8, mode, [(op,IMAX,-1)])
        rng=random.Random(4271)
        for _ in range(64):
            size=rng.randrange(8,65)
            good=[(rng.randrange(6),rng.randrange(size-7),rng.randrange(256)) for i in range(12)]
            # Raw signed zero, a NaN payload, and smallest subnormal through
            # unaligned floating and signed integer stores/loads of one buffer.
            good += [(4,0,IMIN),(3,0,0),(4,0,0x7ff800000000ca11),(3,0,0),(4,0,1)]
            one(size,0,good+[(rng.randrange(6),rng.choice([-1,0,size-1,IMAX]),rng.choice([IMIN,-1,255,256]))])

    def test_store_evaluation_and_error_precedence(self):
        src = """
@1(ii)i{!$0;^$1;}
@0()i{$0:=x0(1);$1:=x10();?$1==2{x4($0);}
 $2:=0;~$2<1{!10;
  ?$1==3{!x3($0,@1(11,0),@1(12,2)/($2+0));}
  !x3($0,@1(21,$1-2),@1(22,256));!x2($0,0);$2=$2+1;
 }^0;}"""
        self.compile(src)
        self.check([], (70,b'10\n21\n22\n',trapped('buffer access out of bounds')))
        self.check(['a'], (70,b'10\n21\n22\n',trapped('invalid buffer handle')))
        self.check(['a','b'], (70,b'10\n11\n12\n',trapped('division by zero')))

    def test_nested_store_effects_and_aliasing_data_not_cached(self):
        src = """@1(ii)i{!$0;^$1;}
@0()i{$0:=x0(8);$1:=$0;$2:=0;~$2<2{
 !x3($0,@1(11,0),@1(12,x3($1,0,20+$2))+x2($1,0));
 !x2($1,0);$2=$2+1;}^0;}"""
        self.compile(src)
        self.check([], (0,b'11\n12\n40\n40\n11\n12\n42\n42\n',b''))

    def test_short_circuit_and_zero_trip_invalid_handle(self):
        src = """@0()i{$0:=x10()-1;$1:=0;~$1<$0&&x2($0,0)==0{!x2($0,1);$1=$1+1;}
 $2:=0;~$2<3{!$2;?$2==7{!x2($0,0);!x2($0,1);}$2=$2+1;}!9;^0;}"""
        self.compile(src)
        self.check([], (0,b'0\n1\n2\n9\n',b''))
        self.check(['a'], (70,b'',trapped('invalid buffer handle')))

    def test_handle_local_rebound_each_outer_iteration(self):
        src = """@0()i{$0:=x0(2);$1:=x0(1);x3($0,0,17);x3($0,1,18);x3($1,0,23);
 $2:=0;~$2<2{$3:=$0;?$2>0{$3=$1;}$4:=0;~$4<2{
 !x2($3,0);!x2($3,$4);$4=$4+1;}$2=$2+1;}^0;}"""
        self.compile(src)
        self.check([], (70,b'17\n17\n17\n18\n23\n23\n23\n',trapped('buffer access out of bounds')))

    def test_no_hoist_across_reallocation_or_change_through_call(self):
        src = """@2(i)i{x13($0,3);x3($0,2,78);^0;}@1(i)i{@2($0);^0;}
@0()i{$0:=x0(1);$1:=$0;$2:=0;~$2<2{!x2($0,0);?$2==0{@1($1);}
 !x2($0,2);$2=$2+1;}^0;}"""
        self.compile(src,eager=False)
        self.check([], (0,b'0\n78\n0\n78\n',b''))
        src = """@0()i{$0:=2;$1:=0;~$1<2{$2:=x0(2);x3($2,1,17);
 ?$1==1{!x2($0,0);!x2($0,1);}$1=$1+1;}^0;}"""
        self.compile(src,eager=False)
        self.check([], (0,b'0\n17\n',b''))

    def test_transitive_free_in_condition(self):
        src="""@1(ii)b{?$1==1{x4($0);}^$1<2;}
@0()i{$0:=x0(2);$1:=0;~@1($0,$1){!x2($0,0);!x2($0,1);$1=$1+1;}^0;}"""
        self.compile(src,eager=False)
        self.check([], (70,b'0\n0\n',trapped('invalid buffer handle')))

    def test_parallel_map_hosts_keep_the_previous_emitter(self):
        for op in ('x21(1,$0,2,17,2)', 'x22(2,$0,$1,2,7,2)', 'x23(2,$0,$1,2,7,2)'):
            with self.subTest(op=op):
                source = ('@1(ii)i=$0+$1\n@2(iii)i=$1+$2\n'
                          '@0()i{$0:=x0(16);$1:=x0(16);?x10()>5{' + op + ';}'
                          '$2:=0;~$2<1{!x2($0,$2);!x2($0,$2+1);$2=$2+1;}^0;}')
                self.compile(source,eager=False)
                self.assertEqual(self.exe[0].read_bytes(), self.exe[1].read_bytes())
                self.check([], (0,b'0\n0\n',b''))

    def test_scope_and_public_cli(self):
        self.compile(OPS)
        for flags in (['-O0'],['-O1'],['-O2'],['-Os'],['--no-hoist-buffer-ranges'],['--no-inline-buffers']):
            cnt=json.loads(run(sys.executable,CLI,'opt-report',self.p,*flags)[1])['counts']
            self.assertFalse(cnt.get('eager_buffer_descriptors'))
        nb=self.d/'ops.nb'
        self.assertEqual(run(sys.executable,CLI,'pack',self.p,'-o',nb)[0],0)
        for i,flags in ((0,[]),(1,[OFF])):
            dst=self.d/'packed'
            rc,_,err=run(sys.executable,CLI,'build',nb,'-O3','-o',dst,*flags)
            self.assertEqual(rc,0,err)
            self.assertEqual(self.exe[i].read_bytes(),dst.read_bytes())
        rc,_,err=run(sys.executable,CLI,'build',self.p,'--backend','c',OFF,'-o',self.d/'c')
        self.assertNotEqual(rc,0)
        self.assertIn(b'direct native backend only',err)

if __name__=='__main__':
    unittest.main()
