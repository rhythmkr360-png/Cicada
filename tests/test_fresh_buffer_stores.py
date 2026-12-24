"""Actual source/packed native tests for proved consecutive fresh stores."""
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
TRAP=b'Niral trap: '

@unittest.skipUnless(HOST,'hosted Linux x86-64')
class FreshBufferStores(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def cli(self,*args):
        return subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,check=True,timeout=30).stdout
    def run_modes(self,source,want,*,rc=0,stderr=b'',args=(),grouped=True,ownership='manual',c=True,packed=False,cap=None):
        src=self.d/'p.cicada';src.write_text(source)
        modes=[('-O3',),('-O3','--no-inline-buffers'),('-O0',),('-O2',)]
        if c and shutil.which('cc'):modes.append(('--backend','c','-O3'))
        for flags in modes:
            with self.subTest(flags=flags):
                opt=self.cli('opt-report',src,'--ownership',ownership,*flags) if '--backend' not in flags else None
                if opt:
                    count=json.loads(opt)['counts'].get('fresh_buffer_store_groups',0)
                    self.assertEqual(bool(count),grouped and flags==('-O3',))
                exe=self.d/'exe'
                self.cli('build',src,'--ownership',ownership,*flags,'-o',exe)
                r=subprocess.run([exe,*args],capture_output=True,timeout=8,preexec_fn=cap)
                self.assertEqual((r.returncode,r.stdout,r.stderr),(rc,want,stderr))
                if packed and flags==('-O3',):
                    wire=self.d/'p.nb';self.cli('pack',src,'--ownership',ownership,'-o',wire)
                    other=self.d/'wire';self.cli('build',wire,'--ownership',ownership,*flags,'-o',other)
                    self.assertEqual(exe.read_bytes(),other.read_bytes())

    def test_mixed_unaligned_overlapping_and_large_offsets(self):
        # Repeated raw writes must keep their original order; the untouched
        # bytes remain calloc-zero. Also test a raw handle stored as data.
        src='''@0()i{
 $0:=x0(264);
 x8($0,1,-1);x3($0,1,13);x8($0,128,12345678901);
 x17($0,251,-0.0);x3($0,258,0);x8($0,232,$0);
 !$0;!x2($0,0);!x2($0,1);!x7($0,1);!x7($0,128);
 !x7($0,251);!x7($0,232);!x2($0,263);
 x4($0);$0=x0(16);x8($0,0,5);x8($0,8,6);!$0;!x7($0,8);x4($0);^0;
}'''
        self.run_modes(src,b'1\n0\n13\n-243\n12345678901\n0\n1\n0\n2\n6\n',packed=True)

    def test_float_bits_and_many_fields(self):
        # Exact signatures include a signaling NaN payload, quiet NaN, both
        # zeros, +/-infinity, subnormal and ordinary numbers. No FP op is
        # permitted in the stores; check the actual bytes as signed i64.
        values=[0x7ff0000000000123,0x7ff8000000004567,0,0x8000000000000000,
                0x7ff0000000000000,0xfff0000000000000,1,0x8000000000000001,
                0x3ff0000000000000,0xbff0000000000000,0x3fe0000000000000,
                0x4000000000000000,0x4008000000000000,0x4010000000000000,
                0x4014000000000000,0x4018000000000000,0x401c000000000000,
                0x4020000000000000]
        values=[v-(1<<64) if v>=1<<63 else v for v in values]
        size=len(values)*8; dst=len(values)+1
        src='@0()i{$0:=x0(%d);'%size
        src+=''.join(f'x8($0,{j*8},{v});' for j,v in enumerate(values))
        src+=''.join(f'${j+1}:=x16($0,{j*8});' for j in range(len(values)))
        src+=f'${dst}:=x0({size});'
        src+=''.join(f'x17(${dst},{j*8},${j+1});' for j in range(len(values)))
        src+=''.join(f'!x7(${dst},{j*8});' for j in range(len(values)))
        src+=f'x4($0);x4(${dst});^0;}}'
        self.run_modes(src,''.join(f'{v}\n' for v in values).encode(),packed=True)

    def test_typed_record_alias_and_effect_order(self):
        self.run_modes('''@1(idb)r(idb){^r(idb)($0,$1,$2);}
@2(i)i{!$0;^$0;}
@0()i{
 $0:=@1(@2(7),d(@2(4))*0.5,b(@2(3)));$1:=$0;
 !l($0);!$0[0];!$1[1];!$1[2];$1[0]=99;!$0[0];
 f($1);^0;
}''',b'7\n4\n3\n3\n7\n2\ntrue\n99\n',packed=True)
        self.run_modes('''using rec:=r(idb)(6,2.25,T);!rec[0],rec[1],rec[2];''',
                       b'6\n2.25\ntrue\n',ownership='checked',packed=True)

    def test_later_traps_preserve_evaluation_and_valid_prefix(self):
        common='@1(i)i{!$0;^$0;} @0()i{$0:=x0(16);x8($0,0,11);x8($0,8,22);'
        for body,error,want in (
            ('!x7($0,8);x8($0,9,@1(19));',b'buffer access out of bounds',b'22\n19\n'),
            ('!x7($0,0);x3($0,1,@1(256));',b'byte out of range',b'11\n256\n'),
            ('$1:=$0;x4($1);!x7($0,0);',b'invalid buffer handle',b''),
            ('x8($0,-1,@1(7));',b'buffer access out of bounds',b'7\n'),
        ):
            with self.subTest(body=body):
                self.run_modes(common+body+'^0;}',want,rc=70,stderr=TRAP+error+b'\n')

    def test_unproved_sizes_offsets_and_values_use_checked_path(self):
        cases=(
            ('@0()i{$0:=x0(x10()*8);x8($0,0,1);x8($0,8,2);!x7($0,8);^0;}',b'2\n',('a',)),
            ('@0()i{$0:=x0(24);x8($0,x10(),1);x8($0,8,2);!x7($0,8);^0;}',b'2\n',()),
            ('@0()i{$0:=x0(16);x3($0,0,x10());x3($0,1,1);!x2($0,0);^0;}',b'1\n',()),
            ('@0()i{$0:=x0(16);x8($0,0,1);!x7($0,0);x8($0,8,2);!x7($0,8);^0;}',b'1\n2\n',()),
        )
        for source,want,args in cases:self.run_modes(source,want,args=args,grouped=False)
        self.run_modes('@0()i{$0:=x0(8);x8($0,1,1);x8($0,0,2);^0;}',b'',
                       rc=70,stderr=TRAP+b'buffer access out of bounds\n',grouped=False)

    def test_parallel_map_gate_and_ineligible_batch_fallback(self):
        src='@7(ii)i=$0+$1 @0()i{$0:=x0(16);x8($0,0,7);x8($0,8,8);!x21(7,$0,2,5,2);!x7($0,0);!x7($0,8);x4($0);^0;}'
        self.run_modes(src,b'2\n5\n6\n',grouped=False,c=False)
        p=self.d/'fallback.cicada';p.write_text('using rec:=r(ii)(3,7);!rec[0],rec[1];')
        base=self.d/'base';worker=self.d/'worker'
        self.cli('build',p,'--ownership','checked','-O3','-o',base)
        self.cli('build',p,'--ownership','checked','-O3','--batch-workers','4','-o',worker)
        self.assertEqual(base.read_bytes(),worker.read_bytes())
        self.assertEqual(subprocess.check_output([worker],timeout=5),b'3\n7\n')

    def test_real_allocator_failure_and_handle_limit_retained(self):
        import resource
        def cap():
            lim=32*1024*1024;resource.setrlimit(resource.RLIMIT_AS,(lim,lim))
        self.run_modes('@0()i{!77;$0:=x0(67108864);x8($0,0,11);x8($0,8,22);!99;^0;}',b'77\n',
                       rc=70,stderr=TRAP+b'allocation failed\n',cap=cap,c=False)
        self.run_modes('''for j in 65537{using rec:=r(ii)(j,j);?j==65535{!rec[0];}}!99;''',
                       b'65535\n',rc=70,stderr=TRAP+b'buffer handle limit\n',ownership='checked',c=False)

if __name__=='__main__':unittest.main()
