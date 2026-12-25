"""Opt-in machine CFG physical register webs and precise fallback."""
import ctypes, json, mmap, platform, runpy, struct, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tests'))
import niral
from native_x64 import Machine,generate,E,NE
from machine_spills import allocate,fp_memory,record,sse_roles,_reg,_copy
import test_affine_streams as affine

HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
FLAG='--machine-spill-allocation'

def fmem(m,opcode,reg,slot=0):
    start=m.pos();m.raw(b'\xf2'+(b'\x44' if reg>=8 else b'')+bytes((0xf,opcode,0x45|((reg&7)<<3),256-8*(slot+1))))
    fp_memory(m,start,'f2',opcode,reg,slot)
def sse(m,prefix,opcode,dst,src):
    start=m.pos();m.raw(_reg(prefix,opcode,dst,src));record(m,start,*sse_roles(prefix,opcode,dst,src),kind='sse_reg',prefix=prefix,opcode=opcode,reg=dst,src=src)
def execute(m,a,b,n):
    code=m.finalize(0,{})
    # Actual emitted x86-64 instructions, no assembler or interpreter.
    # The fixture uses only local frame memory and SSE2 data moves/arithmetic.
    with mmap.mmap(-1,len(code),prot=mmap.PROT_READ|mmap.PROT_WRITE|mmap.PROT_EXEC) as buf:
        buf.write(code);addr=ctypes.addressof(ctypes.c_char.from_buffer(buf))
        f=ctypes.CFUNCTYPE(ctypes.c_double,ctypes.c_double,ctypes.c_double,ctypes.c_int)(addr)
        return f(a,b,n)
def fixture(kind,active):
    m=Machine();m.code('55 48 89 e5 48 83 ec 10');start=m.pos();m.spill_ops=[]
    if kind=='join':
        other,join=m.new(),m.new()
        m.code('85 ff');m.branch(E,other)
        fmem(m,0x11,0);m.jump(join)
        m.label(other);fmem(m,0x11,1)
        m.label(join);fmem(m,0x10,2);sse(m,'66',0x28,0,2)
    elif kind=='loop':
        head,end=m.new(),m.new()
        fmem(m,0x11,0)
        m.code('85 ff');m.branch(E,end)
        m.label(head);fmem(m,0x10,2);sse(m,'f2',0x58,2,1);fmem(m,0x11,2)
        m.code('ff cf');m.branch(NE,head)
        m.label(end);fmem(m,0x10,0)
    elif kind=='opaque':
        fmem(m,0x11,0)
        # An unannotated stack-address dereference; keep the canonical write.
        m.code('48 8d 45 f8 48 8b 00')
        fmem(m,0x10,0)
    else:raise AssertionError(kind)
    m.code('c9 c3');counts={}
    if active:allocate(m,start,m.pos(),2,counts)
    return m,counts

@unittest.skipUnless(HOST,'Linux x64 direct backend')
class MachineWebs(unittest.TestCase):
    def test_actual_join_and_backedge(self):
        for kind in ('join','loop'):
            for n in (0,1,4):
                on,counts=fixture(kind,True);off,_=fixture(kind,False)
                self.assertGreater(counts.get('machine_spill_cross_block_webs',0),0,counts)
                self.assertEqual(execute(on,1.25,-.5,n),execute(off,1.25,-.5,n))
                self.assertEqual(execute(fixture(kind,True)[0],1.25,-.5,n),
                                 (1.25 if n else -.5) if kind=='join' else 1.25-.5*n)
    def test_canonical_escape_and_lane_roles(self):
        on,counts=fixture('opaque',True);off,_=fixture('opaque',False)
        self.assertEqual(on.buf,off.buf);self.assertEqual(execute(on,3.,5.,0),3.)
        self.assertEqual(sse_roles('f2',0x58,2,1),(6,4))
        self.assertEqual(sse_roles('f2',0x10,2),(0,4|(4<<16)))
        self.assertEqual(_copy(7,2),bytes.fromhex('f2 0f 10 fa'))
        self.assertEqual(_copy(7,2,True),bytes.fromhex('f3 0f 7e fa'))
        # Execute both forms with a nonzero upper lane; MOVSD preserves it,
        # MOVQ reproduces a memory MOVSD's upper-lane zeroing.
        for zero in (False,True):
            m=Machine();m.code('55 48 89 e5')
            m.raw(_reg('66',0x28,2,0));m.raw(_reg('66',0x14,2,1))
            m.raw(_copy(2,0,zero));m.raw(_reg('66',0x15,2,2));m.raw(_reg('66',0x28,0,2))
            m.code('c9 c3');self.assertEqual(execute(m,1.,3.,0),0. if zero else 3.)
    def test_allocated_join_preserves_raw_words(self):
        words=(0,1<<63,1,(1<<63)|1,0x7ff0000000000049,0xfff8000000000092,
               0x3ff0000000000000,0x7fefffffffffffff)
        for a,b in zip(words,reversed(words)):
            def value(word):return struct.unpack('<d',struct.pack('<Q',word))[0]
            for n in (0,1):
                on,counts=fixture('join',True)
                self.assertGreater(counts['machine_spill_cross_block_webs'],0)
                self.assertEqual(struct.pack('<d',execute(on,value(a),value(b),n)),
                                 struct.pack('<Q',a if n else b))
    def test_backend_gates_and_actual_parallel(self):
        src=affine.ALIAS
        for kw in (dict(opt='0'),dict(opt='1'),dict(opt='2'),dict(opt='s')):
            self.assertEqual(generate(affine.parsed(src),machine_spill_allocation=True,**kw),
                             generate(affine.parsed(src),**kw))
        simple='@0()i{$0:=1.0;$1:=$0+2.0;^i($1);}'
        for kw in (dict(target='windows-x64'),dict(freestanding=True)):
            self.assertEqual(generate(affine.parsed(simple),machine_spill_allocation=True,**kw),
                             generate(affine.parsed(simple),**kw))
        serial=generate(affine.parsed(src),machine_spill_allocation=True)
        self.assertEqual(serial,generate(affine.parsed(src),machine_spill_allocation=True,batch_workers=4))
        driver=runpy.run_path(str(ROOT/'tests/test_parallel_records.py'))['sample']()
        counts={};active=generate(affine.parsed(driver),machine_spill_allocation=True,batch_workers=4,report=counts)
        self.assertGreater(counts['parallel_record_functions'],0)
        self.assertEqual(active,generate(affine.parsed(driver),batch_workers=4))
        self.assertFalse(any(k.startswith('machine_spill_') for k in counts))

@unittest.skipUnless(HOST,'Linux x64 direct backend')
class OptInExact(affine.AffineStreams):
    # Replay the established alias, raw payload, fenv, SIGFPE and trap-order
    # test cases with the machine allocator enabled versus the unchanged
    # default compiler and O0. The fixture need not allocate every input.
    def cli(self,*args):
        # The inherited packed-source check compares against the on binary.
        if args[0]=='build' and str(args[1]).endswith('.nb') and FLAG not in args:
            args=(*args,FLAG)
        return super().cli(*args)
    def build(self,src,rc=1):
        self.s.write_text(src);self.exes=[self.d/k for k in ('on','off','o0')]
        r=json.loads(self.cli('opt-report',self.s,'-O3',FLAG))['counts']
        self.assertEqual(r.get('affine_stream_loops',0),rc,r)
        for exe,fl in zip(self.exes,(('-O3',FLAG),('-O3',),('-O0',FLAG))):
            self.cli('build',self.s,*fl,'-o',exe)
        return r
    def test_compile_gates_and_unmodified_unsafe_loops(self):
        train=ROOT/'benchmarks/training-step/train.nr'
        counts=json.loads(self.cli('opt-report',train,FLAG))['counts']
        self.assertGreater(counts.get('machine_spill_allocated_webs',0),0)
        self.assertGreater(counts.get('machine_spill_cost_rejections',0),0)
        self.assertGreater(counts.get('machine_spill_natural_loops',0),0)
        default=self.d/'default';active=self.d/'active';packed=self.d/'t.nb';out=self.d/'packed'
        self.cli('build',train,'-o',default);self.cli('build',train,FLAG,'-o',active)
        self.assertNotEqual(default.read_bytes(),active.read_bytes())
        self.cli('pack',train,'-o',packed);self.cli('build',packed,FLAG,'-o',out)
        self.assertEqual(out.read_bytes(),active.read_bytes())
        self.s.write_text(affine.ALIAS)
        p=affine.run([sys.executable,ROOT/'cicada.py','build',self.s,'--backend','c',FLAG,'-o',self.d/'c'])
        self.assertNotEqual(p.returncode,0);self.assertIn(b'direct native backend only',p.stderr)

if __name__=='__main__':unittest.main()
