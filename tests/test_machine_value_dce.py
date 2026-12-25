"""CFG must-equality and dead moves: execute exact machine branches/loops."""
import ctypes,json,runpy,struct,sys,unittest
from pathlib import Path
import test_machine_spill_allocation as base
import test_affine_streams as affine
from native_x64 import Machine,E,NE,generate
from machine_spills import allocate,record,gpr_frame,sse_roles

ROOT=Path(__file__).resolve().parents[1]
FLAG='--machine-value-dce';SPILL='--machine-spill-allocation'

def fbits(m,x,g):
    start=m.pos();m.code('66');m.raw(bytes((0x48|(4 if x>=8 else 0)|(1 if g>=8 else 0),0xf,0x7e,0xc0|((x&7)<<3)|(g&7))))
    record(m,start,use=1<<x,kind='fbits',reg=x,gdst=g,gdefs=1<<g)
def gtofp(m,g,x):
    start=m.pos();m.code('66');m.raw(bytes((0x48|(4 if x>=8 else 0)|(1 if g>=8 else 0),0xf,0x6e,0xc0|((x&7)<<3)|(g&7))))
    record(m,start,defs=(1<<x)|(1<<(x+16)),kind='gtofp',reg=x,gsrc=g)

def fixture(kind,active=True,spill=False):
    m=Machine();m.code('55 48 89 e5 48 83 ec 10');start=m.pos();m.spill_ops=[]
    load=lambda r:base.fmem(m,0x10,r)
    store=lambda r:base.fmem(m,0x11,r)
    s=lambda p,o,d,r:base.sse(m,p,o,d,r)
    if kind in ('join','bad-join'):
        other,end=m.new(),m.new();m.code('85 ff');m.branch(E,other)
        store(0);s('66',0x28,2,1 if kind=='bad-join' else 0);m.jump(end)
        m.label(other);store(1);s('66',0x28,2,1)
        m.label(end);load(2);s('66',0x28,0,2)
    elif kind=='loop':
        head,end=m.new(),m.new();store(0);m.code('85 ff');m.branch(E,end)
        m.label(head);load(0);s('f2',0x58,0,1);store(0)
        m.code('ff cf');m.branch(NE,head);m.label(end);load(0)
    elif kind=='alias':
        store(0);fbits(m,1,2)
        m.code('48 8d 45 f8 48 89 10') # pointer alias modifies frame word
        load(0)
    elif kind=='partial':
        # GPR must-equality from a full copy must not survive a partial write.
        m.code('48 89 f8 b0 00');gtofp(m,0,0)
    elif kind=='rmw':
        fbits(m,0,0);m.code('48 89 45 f8 48 ff 45 f8') # add one to raw word
        load(0)
    elif kind=='byte-rmw':
        fbits(m,0,0);m.code('48 89 45 f8 b0 01 08 45 f8') # OR one byte of private frame word
        load(0)
    elif kind=='gp-fold':
        m.code('48 89 7d f8 48 8b 7d f8 48 3b 7d f8')
        bad=m.new();end=m.new();m.branch(NE,bad);m.jump(end)
        m.label(bad);s('66',0x28,0,1);m.label(end)
    elif kind=='rip':
        for _ in range(2):
            p=m.pos();m.rel('f2 0f 10 05','constant')
            record(m,p,*sse_roles('f2',0x10,0),kind='sse_rip',prefix='f2',opcode=0x10,reg=0,literal=struct.unpack('<Q',struct.pack('<d',3.25))[0])
    elif kind=='dead-exception':
        s('66',0x28,2,0);s('f2',0x5e,2,1) # dead result, live FP flags
        s('66',0x57,0,0)
    elif kind=='upper':
        s('66',0x14,0,1);store(0);load(0)
        s('66',0x15,0,0) # observes memory MOVSD's exact upper zero
    else:raise AssertionError(kind)
    m.code('c9 c3');counts={}
    if active:allocate(m,start,m.pos(),2,counts,spill=spill,values=True)
    if kind=='rip':m.label('constant');m.raw(struct.pack('<d',3.25))
    return m,counts

@unittest.skipUnless(base.HOST,'Linux x64 direct machine')
class MachineValues(unittest.TestCase):
    def check(self,kind,a,b,n,want):
        for on,spill in ((False,False),(True,False),(True,True)):
            m,r=fixture(kind,on,spill);got=base.execute(m,a,b,n)
            self.assertEqual(struct.pack('<d',got),struct.pack('<d',want),(kind,r))
    def test_join_uses_relational_equality_not_definition_identity(self):
        for n,want in ((0,-.5),(1,1.25)):
            self.check('join',1.25,-.5,n,want)
            self.check('bad-join',1.25,-.5,n,want)
        m,r=fixture('join');self.assertGreater(r.get('machine_value_forwarded_loads',0)+r.get('machine_value_identity_loads',0),0,r)
        for a,b in ((0x7ff0000000000049,1<<63),(1,0xfff8000000000092)):
            as_double=lambda word:struct.unpack('<d',struct.pack('<Q',word))[0]
            for n in (0,1):self.check('join',as_double(a),as_double(b),n,as_double(a if n else b))
    def test_loop_backedge_and_dead_frame_chain(self):
        for n in (0,1,5):self.check('loop',1.25,-.5,n,1.25-.5*n)
        m,r=fixture('loop')
        self.assertGreater(r.get('machine_value_dead_frame_stores',0),0,r)
        self.assertGreater(r.get('machine_value_natural_loops',0),0,r)
    def test_alias_and_partial_integer_kills(self):
        self.check('alias',1.25,-.5,0,-.5)
        self.check('partial',0.,0.,257,struct.unpack('<d',struct.pack('<Q',256))[0])
        self.check('rmw',0.,0.,0,struct.unpack('<d',struct.pack('<Q',1))[0])
        self.check('byte-rmw',0.,0.,0,struct.unpack('<d',struct.pack('<Q',1))[0])
    def test_gp_operand_fold_flags_and_rip_relocation(self):
        self.check('gp-fold',1.25,-.5,17,1.25)
        _,r=fixture('gp-fold');self.assertGreater(r.get('machine_value_gp_folded_memory_operands',0),0,r)
        self.check('rip',0.,0.,0,3.25)
        m,r=fixture('rip');self.assertGreater(r.get('machine_value_identity_loads',0),0,r);self.assertEqual(len(m.fix),1)
    def test_upper_lane_and_dead_arithmetic_exception(self):
        self.check('upper',1.25,-.5,0,0.)
        try:lib=ctypes.CDLL('libm.so.6')
        except OSError:self.skipTest('glibc fenv fixture unavailable')
        original=ctypes.create_string_buffer(128);self.assertEqual(lib.fegetenv(original),0)
        try:
            for mode in (0,0x400,0x800,0xc00):
                self.assertEqual(lib.fesetround(mode),0)
                for enabled in (False,True):
                    m,r=fixture('dead-exception',enabled)
                    lib.feclearexcept(0x3d)
                    self.assertEqual(base.execute(m,1.,0.,0),0.)
                    self.assertTrue(lib.fetestexcept(0x3d)&4)
        finally:lib.fesetenv(original)
    def test_native_only_and_actual_parallel_gates(self):
        src=affine.ALIAS
        for kw in (dict(opt='0'),dict(opt='1'),dict(opt='2'),dict(opt='s')):
            self.assertEqual(generate(affine.parsed(src),machine_value_dce=True,**kw),
                             generate(affine.parsed(src),**kw))
        simple='@0()i{$0:=1.0;$1:=$0+2.0;^i($1);}'
        for kw in (dict(target='windows-x64'),dict(freestanding=True)):
            self.assertEqual(generate(affine.parsed(simple),machine_value_dce=True,**kw),generate(affine.parsed(simple),**kw))
        self.assertEqual(generate(affine.parsed(src),machine_value_dce=True),
                         generate(affine.parsed(src),machine_value_dce=True,batch_workers=4))
        driver=runpy.run_path(str(ROOT/'tests/test_parallel_records.py'))['sample']()
        counts={};active=generate(affine.parsed(driver),machine_value_dce=True,batch_workers=4,report=counts)
        self.assertGreater(counts['parallel_record_functions'],0)
        self.assertEqual(active,generate(affine.parsed(driver),batch_workers=4))
        self.assertFalse(any(k.startswith('machine_value_') for k in counts))

@unittest.skipUnless(base.HOST,'Linux x64 direct backend')
class ValueExact(affine.AffineStreams):
    # Retain the established raw payload, alias and fenv/SIGFPE first-fault
    # oracle with this flag by itself (and O0 fallback).
    def cli(self,*args):
        if args[0]=='build' and str(args[1]).endswith('.nb') and FLAG not in args:args=(*args,FLAG)
        return super().cli(*args)
    def build(self,src,rc=1):
        self.s.write_text(src);self.exes=[self.d/k for k in ('on','off','o0')]
        r=json.loads(self.cli('opt-report',self.s,'-O3',FLAG))['counts']
        self.assertEqual(r.get('affine_stream_loops',0),rc,r)
        for exe,fl in zip(self.exes,(('-O3',FLAG),('-O3',),('-O0',FLAG))):self.cli('build',self.s,*fl,'-o',exe)
        return r
    def test_compile_gates_and_unmodified_unsafe_loops(self):
        train=ROOT/'benchmarks/training-step/train.nr'
        counts=json.loads(self.cli('opt-report',train,FLAG))['counts']
        self.assertGreater(counts.get('machine_value_changed_instructions',0),0)
        on=self.d/'on';packed=self.d/'train.nb';out=self.d/'packed'
        self.cli('build',train,FLAG,SPILL,'-o',on)
        self.cli('pack',train,'-o',packed);self.cli('build',packed,FLAG,SPILL,'-o',out)
        self.assertEqual(out.read_bytes(),on.read_bytes())
        self.s.write_text(affine.ALIAS)
        p=affine.run([sys.executable,ROOT/'cicada.py','build',self.s,'--backend','c',FLAG,'-o',self.d/'c'])
        self.assertNotEqual(p.returncode,0);self.assertIn(b'direct native backend only',p.stderr)

if __name__=='__main__':unittest.main()
