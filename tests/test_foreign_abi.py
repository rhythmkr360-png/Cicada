"""Black-box scalar ABI, loader, effects, target and opt-in boundary tests."""
import json
import os
import platform
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

import foreign_abi
import niral as nr
import native_x64

ROOT = Path(__file__).resolve().parents[1]
HOST = sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64')
LEVELS = ('0','1','2','3','s')
MATH = 'libm.so.6:hypot(dd)d'
TEST_LIB = 'libniral_abi_test.so.1'


def checked(text, ownership='manual'):
    fs = nr.Parser(text).program()
    nr.Checker(fs).check(ownership)
    return fs


def decl(fid, args='i', ret='i', sym='tick', lib=TEST_LIB):
    return '@%d(%s)%s=extern(%s,%s)' % (fid,args,ret,json.dumps(lib),json.dumps(sym))


def permits(fs):
    return sorted(foreign_abi.declarations(fs, nr.Error))


def needed(data):
    """Read DT_NEEDED directly through program headers (these ELFs use no sections)."""
    phoff, = struct.unpack_from('<Q',data,32)
    size, count = struct.unpack_from('<HH',data,54)
    segments=[struct.unpack_from('<IIQQQQQQ',data,phoff+i*size) for i in range(count)]
    dynamic=next(s for s in segments if s[0]==2)
    tags=list(struct.iter_unpack('<qQ',data[dynamic[2]:dynamic[2]+dynamic[5]]))
    strtab=next(v for t,v in tags if t==5)
    load=next(s for s in segments if s[0]==1 and s[3]<=strtab<s[3]+s[5])
    start=load[2]+strtab-load[3]
    return [data[start+v:data.index(b'\0',start+v)].decode() for t,v in tags if t==1]


class ForeignFrontend(unittest.TestCase):
    def test_text_packed_and_inspection_roundtrip(self):
        fs=checked((ROOT/'examples/foreign-hypot.nr').read_text())
        blob=nr.pack(fs);binary,src=nr.parse_bytes(blob)
        self.assertIsNone(src)
        nr.Checker(binary).check()
        self.assertEqual(nr.pack(binary),blob)
        self.assertEqual(nr.pack(checked('\n'.join(map(nr.fmtfn,binary)))),blob)
        idx=nr.make_index(binary)
        self.assertEqual(idx[10]['foreign_import'],MATH)
        self.assertTrue(idx[1]['may_use_runtime'])
        self.assertTrue(idx[0]['may_print'])

    def test_wrong_decl_shapes_and_arity(self):
        cases=[(decl(0,''),'entry'),('&1=extern("libm.so.6","x")','test'),
               (decl(1,'I'),'only i'),(decl(1,'r(id)'),'only i'),(decl(1,'b'),'only i'),
               (decl(1,ret='D'),'only i'),(decl(1,ret='b'),'only i'),
               (decl(1,'i'*65),'at most 64'),('@1()i=extern(1,"x")','quoted foreign'),
               ('@1()i=extern("libm.so.6")','expected'),('@1()i=extern("libm.so.6","x",1)','expected'),
               ('@0()i{^extern("libm.so.6","x");}','expected expression')]
        for source,why in cases:
            with self.subTest(source=source),self.assertRaisesRegex(nr.Error,why):checked(source)
        self.assertEqual(len(checked(decl(1,'i'*64))[0].args),64)

    def test_bad_names_rejected_and_no_searchpath_injection(self):
        for lib in ('/tmp/liba.so','../liba.so','./liba.so','liba.so:$ORIGIN','liba.so\0.1',
                    'liba\n.so','liba.so.','liba..so','liba.dll','libä.so','lib'+('a'*124)+'.so'):
            with self.subTest(lib=lib),self.assertRaisesRegex(nr.Error,'SONAME'):checked(decl(1,lib=lib))
        for sym in ('','bad-name','9abc','x@VER','x\0','x + e','é','a'*128):
            with self.subTest(sym=sym),self.assertRaisesRegex(nr.Error,'symbol'):checked(decl(1,sym=sym))

    def test_conflicting_symbol_and_typed_calls(self):
        for alt in (decl(2,'d'),decl(2,ret='d'),decl(2,lib='libother.so')):
            with self.assertRaisesRegex(nr.Error,'conflicting'):checked(decl(1)+alt)
        checked(decl(1)+decl(2))  # identical prototype through two local IDs
        with self.assertRaisesRegex(nr.Error,'type mismatch'):checked(decl(1)+'@0()i=@1(2.0)')
        with self.assertRaisesRegex(nr.Error,'argument'):checked(decl(1)+'@0()i=@1()')
        with self.assertRaisesRegex(nr.Error,'type mismatch'):checked(decl(1)+'@0()i=@1(I(2))')

    def test_bad_packed_names_and_non_declaration_node(self):
        fs=checked(decl(1));blob=nr.pack(fs)
        for raw in (blob[:-1],blob.replace(TEST_LIB.encode(),b'\xff'+TEST_LIB.encode()[1:]),
                    blob.replace(TEST_LIB.encode(),b'/'+TEST_LIB.encode()[1:])):
            with self.assertRaises(nr.Error):nr.Checker(nr.parse_bytes(raw)[0]).check()
        fs=checked('@0()i=42')
        fs[0].body=nr.n('+',nr.n('foreign',TEST_LIB,'tick'),nr.n('int',1))
        with self.assertRaises(nr.Error):nr.Checker(nr.parse_bytes(nr.pack(fs))[0]).check()

    def test_extern_unavailable_in_checked_or_parallel_workers(self):
        with self.assertRaisesRegex(nr.Error,'manual ownership'):checked(decl(7)+'@0()i=0','checked')
        for src in ('@1(ii)i=@7($0) @0()i=x21(1,1,1,1,1)',
                    '@1(iii)i=@7($0) @0()i=x23(1,1,2,0,1,1)'):
            with self.assertRaisesRegex(nr.Error,'effect.*foreign'):checked(decl(7)+src)
        with self.assertRaisesRegex(nr.Error,'direct native Linux'):nr.Generator(checked(decl(7)))

    def test_exact_permission_and_target_are_required_even_for_dead_import(self):
        fs=checked(decl(7)+'@0()i=0')
        for allowed in ([],[TEST_LIB],[TEST_LIB+':tick'],[TEST_LIB+':tick(d)i']):
            with self.assertRaisesRegex(native_x64.NativeError,'unapproved foreign'):
                native_x64.generate(fs,'linux-x64',allow_ffi=allowed)
        correct=permits(fs)
        with self.assertRaisesRegex(native_x64.NativeError,'unused or malformed'):
            native_x64.generate(fs,'linux-x64',allow_ffi=correct+['extra'])
        for target,free in [('windows-x64',False),('linux-x64',True)]:
            with self.assertRaisesRegex(native_x64.NativeError,'hosted native Linux'):
                native_x64.generate(fs,target,freestanding=free,allow_ffi=correct)

    def test_cli_does_not_overwrite_previous_file_on_missing_permit(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst=Path(tmp)/'out';dst.write_bytes(b'keep')
            r=subprocess.run([sys.executable,ROOT/'niral.py','build',ROOT/'examples/foreign-hypot.nr',
                              '--target','linux-x64','-o',dst],capture_output=True)
            self.assertEqual(r.returncode,2);self.assertIn(MATH.encode(),r.stderr)
            self.assertEqual(dst.read_bytes(),b'keep')


@unittest.skipUnless(HOST,'native Linux x86-64')
class SystemMath(unittest.TestCase):
    def test_text_packed_and_embedded_tests_with_real_libm(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);src=ROOT/'examples/foreign-hypot.nr';out=p/'a';nb=p/'s.nb'
            fs,_=nr.load(src);nb.write_bytes(nr.pack(fs))
            for opt in LEVELS:
                images=[]
                for f in (src,nb):
                    r=subprocess.run([sys.executable,ROOT/'niral.py','build',f,'-O'+opt,
                                      '--allow-ffi',MATH,'-o',out],capture_output=True)
                    self.assertEqual(r.returncode,0,r.stderr)
                    images.append(out.read_bytes())
                    self.assertEqual(subprocess.check_output([out]),b'5\n13\n18\n')
                self.assertEqual(images[0],images[1]);self.assertEqual(needed(images[0]),['libc.so.6','libm.so.6'])
            r=subprocess.run([sys.executable,ROOT/'niral.py','test',nb,'--allow-ffi',MATH],capture_output=True)
            self.assertEqual(r.returncode,0,r.stderr);self.assertIn(b'2/2 passed',r.stdout)

    def test_missing_library_and_symbol_fail_in_loader_before_main(self):
        with tempfile.TemporaryDirectory() as t:
            for library,symbol in (('libniral_missing_abi_4f081.so.1','absent'),('libm.so.6','niral_symbol_missing_ba11')):
                fs=checked(decl(1,'',sym=symbol,lib=library)+'@0()i{!7;^@1();}')
                out=Path(t)/'a';nr.compile_native(fs,out,allow_ffi=permits(fs))
                r=subprocess.run([out],capture_output=True)
                self.assertNotEqual(r.returncode,0);self.assertEqual(r.stdout,b'')
                self.assertIn((symbol if library=='libm.so.6' else library).encode(),r.stderr)


@unittest.skipUnless(HOST and shutil.which('cc'),'independent Linux x86-64 C ABI oracle')
class CAbiOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup)
        cls.d=Path(cls.tmp.name)
        # More than six i64s AND more than eight doubles in interleaved
        # order; distinct weights detect swaps, truncation or lost stack slots.
        cls.mix='id'*9+'ddi'
        params=','.join(('double ' if k=='d' else 'int64_t ')+'v'+str(i) for i,k in enumerate(cls.mix))
        expr='+'.join(f'{i+1}*v{i}' for i in range(len(cls.mix)))
        cls.i64s=','.join(f'int64_t q{i}' for i in range(64))
        source='#include <stdint.h>\n#include <string.h>\n'
        source+=f'double mixed({params}){{return {expr};}}\n'
        source+=f'int64_t large({cls.i64s}){{return '+ '+'.join(f'{i+1}*q{i}' for i in range(64)) +';}\n'
        source+='''
static int64_t trace;
int64_t tick(int64_t x) { trace=trace*10+x; return trace; }
int64_t seen(void) { return trace; }
int64_t triple(int64_t a,int64_t b,int64_t c) { return 10000*a+100*b+c; }
int64_t bits(double x) { int64_t v; memcpy(&v,&x,8); return v; }
double asdouble(int64_t x) { double v; memcpy(&v,&x,8); return v; }
int64_t take64(int64_t x) { return x; }
'''
        # A real ABI-compliant outside callee can erase ALL 16 XMM regs.
        clear=';'.join(f'pxor %%xmm{i},%%xmm{i}' for i in range(16))
        clobbers=','.join(f'"xmm{i}"' for i in range(16))
        clear+=';xor %%ecx,%%ecx;xor %%edx,%%edx;xor %%esi,%%esi;xor %%edi,%%edi;xor %%r8d,%%r8d;xor %%r9d,%%r9d;xor %%r10d,%%r10d;xor %%r11d,%%r11d'
        clobbers+=',"cc","rcx","rdx","rsi","rdi","r8","r9","r10","r11"'
        source+=f'int64_t wipe(void){{ __asm__ volatile("{clear}":::{clobbers});return 0;}}\n'
        # Read (entry RSP + 8) modulo 16 before any C prologue. The psABI
        # requires zero for every incoming call, including odd spills.
        source+='__asm__(".text\\n.globl stackmod\\n.type stackmod,@function\\nstackmod:\\n leaq 8(%rsp),%rax\\n andl $15,%eax\\n ret\\n");\n'
        src=cls.d/'abi.c';src.write_text(source)
        subprocess.run(['cc','-std=gnu11','-O2','-fPIC','-shared',src,
                        '-Wl,-soname,'+TEST_LIB,'-o',cls.d/TEST_LIB],check=True,capture_output=True)
        cls.env={**os.environ,'LD_LIBRARY_PATH':os.pathsep.join(filter(None,(str(cls.d),os.environ.get('LD_LIBRARY_PATH'))))}

    def exact(self,text,want):
        fs=checked(text);out=self.d/'out'
        for opt in LEVELS:
            with self.subTest(optimization=opt):
                nr.compile_native(fs,out,opt=opt,allow_ffi=permits(fs))
                r=subprocess.run([out],capture_output=True,env=self.env)
                self.assertEqual((r.returncode,r.stdout,r.stderr),(0,want,b''))

    def test_mixed_register_classes_and_interleaved_stack_arguments(self):
        vals=[(i-10)*0.5 if t=='d' else -4000000000+i for i,t in enumerate(self.mix)]
        args=','.join(map(str,vals));expected=sum((i+1)*v for i,v in enumerate(vals))
        bits=struct.unpack('<q',struct.pack('<d',expected))[0]
        src=decl(1,self.mix,'d','mixed')+decl(2,'d','i','bits')
        self.exact(src+f'@0()i{{!@2(@1({args}));^0;}}',f'{bits}\n'.encode())

    def test_maximum_arity_and_signed_result(self):
        vals=[-i-1 for i in range(64)]
        self.exact(decl(1,'i'*64,'i','large')+'@0()i{!@1('+','.join(map(str,vals))+');^0;}',
                   f'{sum((i+1)*v for i,v in enumerate(vals))}\n'.encode())

    def test_c_abi_stack_alignment(self):
        for argspec in ('','i'*7,'d'*9,'id'*13):
            args=','.join('1' if c=='i' else '1.5' for c in argspec)
            self.exact(decl(8,argspec,'i','stackmod')+f'@0()i{{!@8({args});^0;}}',b'0\n')

    def test_i64_width_and_binary64_payloads_cross_exactly(self):
        src=decl(1,'i','d','asdouble')+decl(2,'d','i','bits')+decl(3,'i','i','take64')
        bits=[-2**63,0,1,0x7ff8000000001057,0x7ff0000000000000,-0x10000000000000]
        def lit(x): return '(-9223372036854775807-1)' if x==-2**63 else str(x)
        body=''.join('!@2(@1('+lit(v)+'));' for v in bits)+'!@3(-9223372036854775807);'
        self.exact(src+'@0()i{'+body+'^0;}',(''.join(f'{v}\n' for v in bits+[-9223372036854775807])).encode())

    def test_native_call_preserves_all_live_private_float_locals(self):
        ds='d'*8
        src=decl(1,'','i','wipe')+decl(2,'i','d','asdouble')
        # Each argument is live across a destructive, ordered C call.
        src+='@10('+ds+')d{@1();^' + '+'.join(f'${i}*{i+1}.0' for i in range(8))+';}'
        src+='@0()i{!i(@10('+','.join('@2('+str(struct.unpack('<q',struct.pack('<d',i+0.5))[0])+')' for i in range(8))+'));^0;}'
        fs=checked(src);report={}
        native_x64.generate(fs,'linux-x64',opt='2',allow_ffi=permits(fs),report=report)
        self.assertGreaterEqual(report.get('floating_register_slots',0),8)
        self.exact(src,f'{int(sum((i+0.5)*(i+1) for i in range(8)))}\n'.encode())

    def test_nested_calls_have_effects_once_in_source_order(self):
        src=decl(1,'i','i','tick')+decl(2,'','i','seen')+decl(3,'iii','i','triple')
        src+='@0()i{!@3(@1(1),@1(2),@1(3));$0:=@1(4)*0;?F&&@1(9)>0{!0;}!@2();^0;}'
        self.exact(src,b'11323\n1234\n')


if __name__=='__main__':
    unittest.main()
