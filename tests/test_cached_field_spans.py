"""Checked stable-handle field runs: outputs, exact traps, and conservative gates."""
import json
import platform
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral
from native_x64 import generate,NativeError
from optimizer import wrap

HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
OFF='--no-cached-field-spans'
TRAP=b'Niral trap: '
MIXED=''' :names
@0()i{
 h:=x5(x11(1));arg:=x5(x11(2));base:=x7(arg,0);out:=x0(8);
 for j in 2{!j;
  first:=x7(h,base+8);byte1:=x2(h,base-1);fp:=x16(h,base);last:=x2(h,7+base);
  x17(out,0,fp);!first,byte1,x7(out,0),last;
 }
 x4(h);x4(out);x4(arg);^0;
}
'''
WORD=''' :names
@0()i{
 h:=x5(x11(1));args:=x5(x11(2));base:=x7(args,0);
 for j in 2{!j; a:=x7(h,base+8);b:=x7(h,base);c:=x7(h,base+16);!a,b,c;}
 x4(h);x4(args);^0;
}
'''

def run(*args):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=40)

def parsed(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs

@unittest.skipUnless(HOST,'hosted Linux x64')
class CachedFieldSpans(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.data=self.d/'raw';self.arg=self.d/'arg'
    def cli(self,*args):
        p=run(sys.executable,ROOT/'cicada.py',*args);self.assertEqual(p.returncode,0,p.stderr);return p.stdout
    def build(self,src,min_spans=1,packed=False):
        path=self.d/'case.cicada';path.write_text(src)
        stats=json.loads(self.cli('opt-report',path,'-O3'))['counts']
        if min_spans:self.assertGreaterEqual(stats.get('cached_field_spans',0),min_spans,stats)
        else:self.assertNotIn('cached_field_spans',stats)
        self.exes=[]
        for n,flags in [('on',()),('off',(OFF,)),('o0',('-O0',))]:
            exe=self.d/n;self.cli('build',path,'-O3',*flags,'-o',exe);self.exes.append(exe)
        if packed:
            p,e=self.d/'packed.nb',self.d/'packed'
            self.cli('pack',path,'-o',p);self.cli('build',p,'-O3','-o',e)
            self.assertEqual(e.read_bytes(),self.exes[0].read_bytes())
        return stats
    def check(self,expected,error=None,extra=()):
        want=(70 if error else 0,b''.join(f'{i}\n'.encode() for i in expected),TRAP+error+b'\n' if error else b'')
        for exe in self.exes:
            p=run(exe,self.data,self.arg,*extra)
            self.assertEqual((p.returncode,p.stdout,p.stderr),want,(exe,expected))
    def test_mixed_width_unaligned_signed_edges_traps_and_fp_bits(self):
        self.build(MIXED,packed=True)
        rng=random.Random(326);raw=bytes(rng.randrange(256) for _ in range(40))
        # Exhaustive tight sizes plus wrapping/sign boundary starts. The first
        # field is high, the second low; the earliest fault is not always the
        # field that supplies the union's low or high endpoint.
        for size in [0,1,7,8,9,15,16,17,18,23,32]:
            self.data.write_bytes(raw[:size])
            for idx in [-2,-1,0,1,2,9,(1<<63)-1,-(1<<63)]:
                self.arg.write_bytes(struct.pack('<q',idx))
                fields=[(wrap(idx+d),w) for d,w in [(8,8),(-1,1),(0,8),(7,1)]]
                if not all(0<=p<=size-w for p,w in fields):
                    self.check([0],b'buffer access out of bounds');continue
                vals=[int.from_bytes(raw[p:p+w],'little',signed=w==8) for p,w in fields]
                self.check([0,*vals,1,*vals])
        # No arithmetic or conversion when an f64 is loaded: negative zero,
        # subnormal, infinities, quiet and signalling payloads survive.
        self.arg.write_bytes(struct.pack('<q',1))
        for bits in [0,1,0x8000000000000000,0x7ff0000000000000,0x7ff8000021000042,0x7ff0000000000001]:
            v=b'\x42'+struct.pack('<Qq',bits,-71);self.data.write_bytes(v)
            vals=[-71,66,wrap(bits),v[8]];self.check([0,*vals,1,*vals])
    def test_lazy_and_eager_word_limits_and_stale_handle_priority(self):
        self.data.write_bytes(bytes(range(48)));self.arg.write_bytes(struct.pack('<q',1))
        for setup in [WORD,WORD.replace('for j in 2{!j;', 'for j in 2{!j;!x2(args,0),x2(args,1);')]:
            stats=self.build(setup);eager='eager_buffer_descriptors' in stats
            self.assertEqual(eager,setup!=WORD)
            vals=[int.from_bytes(bytes(range(p,p+8)),'little') for p in (9,1,17)]
            prefix=[1,0] if eager else []
            self.check([0,*prefix,*vals,1,*prefix,*vals])
            self.data.write_bytes(bytes(range(24)));self.check([0,*prefix],b'buffer access out of bounds')
            self.data.write_bytes(bytes(range(48)))
            dead=setup.replace('for j','x4(h); for j').replace(' x4(h);x4(args);',' x4(args);')
            self.build(dead);self.arg.write_bytes(struct.pack('<q',-1));self.check([0,*([255,255] if eager else [])],b'invalid buffer handle')
            self.arg.write_bytes(struct.pack('<q',1))
    def test_conditional_zero_trip_and_last_read_fault_with_prior_output(self):
        # Keep a checked, caller-observable write before the field group.
        src=WORD.replace('for j in 2{!j;', 'alias:=h;for j in base{!j;x3(alias,0,77);!x2(alias,0);')
        self.build(src);self.data.write_bytes(bytes(16))
        self.arg.write_bytes(struct.pack('<q',0));self.check([])
        self.arg.write_bytes(struct.pack('<q',1));self.check([0,77],b'buffer access out of bounds')
        self.build(WORD.replace('for j in 2{!j;', 'x4(h);for j in 2{!j;?base>0{').replace('!a,b,c;}','!a,b,c;}}').replace(' x4(h);x4(args);',' x4(args);'))
        self.arg.write_bytes(struct.pack('<q',-1));self.check([0,1])
    def test_store_and_trapping_expression_are_barriers(self):
        # An aliasing write between groups must be observed. Neither group
        # may read past the store or suppress a prior division/value fault.
        src=WORD.replace('for j in', 'alias:=h;for j in').replace('!a,b,c;',
            '!a,b,c;x8(alias,base,j+40);d:=x7(h,base);e:=x7(h,base+16);k:=x7(h,base+8);!d,e,k;')
        self.build(src,min_spans=2);self.data.write_bytes(bytes(24));self.arg.write_bytes(struct.pack('<q',0))
        self.check([0,0,0,0,40,0,0,1,0,40,0,41,0,0])
        src=WORD.replace('!j; a:=','!j; !37/base; a:=')
        self.build(src);self.data.write_bytes(bytes(1))
        self.check([0],b'division by zero')
    def test_literal_offsets_and_earlier_traps_when_group_cannot_form(self):
        self.data.write_bytes(bytes(range(32)));self.arg.write_bytes(struct.pack('<q',0))
        literal=WORD.replace('base+8','9').replace('base+16','17').replace('x7(h,base)','x7(h,1)')
        self.build(literal);v=[int.from_bytes(bytes(range(p,p+8)),'little') for p in (9,1,17)]
        self.check([0,*v,1,*v])
        # Offset reassignment, an effect in an offset, handle mutation, or a
        # resize inside a loop cannot be swallowed by the span emitter.
        for src in (WORD.replace('a:=x7(h,base+8);','a:=x7(h,base+8);base+=1;'),
                    WORD.replace('b:=x7(h,base);','b:=x7(h,base/(j+1));'),
                    WORD.replace('b:=x7(h,base);','b:=x7(h,base);?base>0{h=args;}'),
                    WORD.replace('!j;','!j;x13(h,32);')):
            self.build(src,min_spans=0)
    def test_negative_base_can_wrap_into_valid_range_and_release_is_barrier(self):
        shifted=WORD.replace('base+16','base+28').replace('base+8','base+20').replace('x7(h,base)','x7(h,base+12)')
        self.build(shifted);self.arg.write_bytes(struct.pack('<q',-12));self.data.write_bytes(bytes(range(24)))
        vals=[int.from_bytes(bytes(range(p,p+8)),'little') for p in (8,0,16)]
        self.check([0,*vals,1,*vals])
        # Reallocating under a different handle doesn't make the old one
        # valid; the in-loop release prevents any descriptor proof for h.
        src=WORD.replace('!a,b,c;', '!a,b,c;?j==0{x4(h);temp:=x0(32);x4(temp);}')
        self.build(src,min_spans=0);self.arg.write_bytes(struct.pack('<q',0))
        self.check([0,*vals,1],b'invalid buffer handle')

    def test_original_target_and_switch_parity(self):
        for kw in [dict(opt='0'),dict(opt='1'),dict(opt='2'),dict(opt='s'),
                   dict(batch_workers=2),dict(hoist_buffer_ranges=False),dict(inline_buffers=False)]:
            a=generate(parsed(WORD),cached_field_spans=False,**kw);stats={}
            b=generate(parsed(WORD),report=stats,**kw);self.assertEqual(a,b);self.assertNotIn('cached_field_spans',stats)
        for kw in [dict(target='windows-x64'),dict(freestanding=True)]:
            # These hosts don't implement the memory/file runtime; the flag
            # must not silently turn that pre-existing rejection into support.
            for mode in (True,False):
                with self.assertRaisesRegex(NativeError,'memory/file runtime'):
                    generate(parsed(WORD),cached_field_spans=mode,**kw)
            pure='@0()i{^1;}'
            self.assertEqual(generate(parsed(pure),**kw),generate(parsed(pure),cached_field_spans=False,**kw))
        path=self.d/'ref.cicada';path.write_text(WORD)
        p=run(sys.executable,ROOT/'cicada.py','build',path,'--backend','c',OFF,'-o',self.d/'c')
        self.assertNotEqual(p.returncode,0);self.assertIn(b'direct native backend only',p.stderr)

if __name__=='__main__':unittest.main()
