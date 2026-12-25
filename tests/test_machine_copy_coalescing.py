"""Actual physical SSE producer and copy coalescing across machine CFG."""
import ctypes,struct,unittest
import test_machine_spill_allocation as base
from machine_spills import allocate,record,sse_roles
from native_x64 import Machine,E

def fixture(kind,active):
    m=Machine();m.code('55 48 89 e5 48 83 ec 10');start=m.pos();m.spill_ops=[]
    s=lambda p,o,d,r:base.sse(m,p,o,d,r)
    if kind=='inplace':
        s('66',0x28,2,0);s('f2',0x58,2,1);s('66',0x28,0,2)
    elif kind=='join':
        other,join=m.new(),m.new();m.code('85 ff');m.branch(E,other)
        s('66',0x28,2,0);s('f2',0x58,2,1);m.jump(join)
        m.label(other);s('66',0x28,2,1);s('f2',0x59,2,1)
        m.label(join);s('66',0x28,0,2)
    elif kind=='side-exit':
        side=m.new();s('66',0x28,2,0);s('f2',0x58,2,1)
        m.code('85 ff');m.branch(E,side);s('66',0x28,0,2);m.code('c9 c3')
        m.label(side);s('66',0x28,0,2)
    elif kind=='rhs-dest':
        s('66',0x28,2,1);s('f2',0x5c,2,0);s('66',0x28,0,2)
    elif kind=='upper':
        # XMM0's upper lane becomes b and must survive the final scalar
        # copy. XMM2's memory load clears its upper lane, so retargeting it
        # directly into XMM0 would destroy the live b.
        s('66',0x14,0,1)
        base.fmem(m,0x11,1);base.fmem(m,0x10,2)
        s('f2',0x58,2,1);s('f2',0x10,0,2)
        s('66',0x15,0,0)
    elif kind=='rip':
        p=m.pos();m.rel('f2 0f 10 15','constant')
        record(m,p,*sse_roles('f2',0x10,2),kind='sse_rip',prefix='f2',opcode=0x10,reg=2)
        s('f2',0x58,2,1);s('66',0x28,0,2)
    else:raise AssertionError(kind)
    m.code('c9 c3');counts={}
    if active:allocate(m,start,m.pos(),2,counts)
    if kind=='rip':m.label('constant');m.raw(struct.pack('<d',3.25))
    return m,counts

@unittest.skipUnless(base.HOST,'Linux x64 direct machine')
class PhysicalCoalescing(unittest.TestCase):
    def test_actual_inplace_two_address_update(self):
        on,c=fixture('inplace',True);off,_=fixture('inplace',False)
        self.assertGreater(c.get('machine_spill_coalesced_physical_copies',0),0,c)
        self.assertEqual(len(off.buf)-len(on.buf),8)
        self.assertEqual(base.execute(on,1.25,-.5,0),.75)
    def test_all_reaching_join_producers(self):
        for n,want in ((0,.25),(1,.75)):
            on,c=fixture('join',True);off,_=fixture('join',False)
            self.assertGreater(c.get('machine_spill_coalesced_copy_edges',0),0,c)
            self.assertEqual(base.execute(on,1.25,-.5,n),want)
            self.assertEqual(base.execute(off,1.25,-.5,n),want)
    def test_side_exit_and_destination_operand_barriers(self):
        for kind in ('side-exit','rhs-dest'):
            on,c=fixture(kind,True);off,_=fixture(kind,False)
            self.assertEqual(on.buf,off.buf,c)
            self.assertEqual(base.execute(on,1.25,-.5,0),.75 if kind=='side-exit' else -1.75)
    def test_upper_lane_and_rip_relocation(self):
        for kind,want in (('upper',-.5),('rip',2.75)):
            on,c=fixture(kind,True);off,_=fixture(kind,False)
            if kind=='rip':self.assertGreater(c.get('machine_spill_coalesced_physical_copies',0),0,c)
            self.assertEqual(base.execute(on,1.25,-.5,0),want)
            self.assertEqual(base.execute(off,1.25,-.5,0),want)
    def test_changed_arithmetic_rounding_and_sticky_flags(self):
        try:lib=ctypes.CDLL('libm.so.6')
        except OSError:self.skipTest('glibc fenv fixture unavailable')
        env=ctypes.create_string_buffer(128);self.assertEqual(lib.fegetenv(env),0)
        try:
            for mode in (0,0x400,0x800,0xc00):
                self.assertEqual(lib.fesetround(mode),0)
                results=[]
                for enabled in (False,True):
                    m,c=fixture('inplace',enabled)
                    if enabled:self.assertGreater(c['machine_spill_coalesced_physical_copies'],0)
                    lib.feclearexcept(0x3d)
                    v=base.execute(m,1.,2.**-53,0)
                    results.append((struct.pack('<d',v),lib.fetestexcept(0x3d)))
                self.assertEqual(*results)
                self.assertTrue(results[0][1]&0x20)
        finally:lib.fesetenv(env)

if __name__=='__main__':unittest.main()
