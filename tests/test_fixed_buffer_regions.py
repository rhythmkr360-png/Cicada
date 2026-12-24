"""Whole-region span guards preserve lazy errors, aliasing and exact values."""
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
class FixedBufferRegions(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def cli(self,*args):
        return subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,check=True,timeout=30).stdout
    def check(self,src,cases,*,grouped=True,c=True,packed=False,ownership='manual'):
        p=self.d/'p.cicada';p.write_text(src)
        modes=[('-O3',),('-O3','--no-inline-buffers'),('-O3','--no-hoist-buffer-ranges'),('-O0',),('-O2',)]
        if c and shutil.which('cc'):modes.append(('--backend','c','-O3'))
        for flags in modes:
            with self.subTest(flags=flags):
                if '--backend' not in flags:
                    stats=json.loads(self.cli('opt-report',p,'--ownership',ownership,*flags))['counts']
                    self.assertEqual(bool(stats.get('fixed_buffer_regions',0)),grouped and flags==('-O3',),stats)
                exe=self.d/'exe';self.cli('build',p,'--ownership',ownership,*flags,'-o',exe)
                for args,expected in cases:
                    q=subprocess.run([exe,*args],capture_output=True,timeout=5)
                    self.assertEqual((q.returncode,q.stdout,q.stderr),expected,(flags,args))
                if packed and flags==('-O3',):
                    wire=self.d/'p.nb';other=self.d/'wire';self.cli('pack',p,'--ownership',ownership,'-o',wire)
                    self.cli('build',wire,'--ownership',ownership,*flags,'-o',other)
                    self.assertEqual(exe.read_bytes(),other.read_bytes())

    def test_branch_and_short_circuit_short_buffer(self):
        main='@0()i{$0:=x0(8);x8($0,0,5);!77;!@1($0,x10()-1);x4($0);^0;}'
        for body in (
            '$2:=x7($0,0)+x7($0,0);?$1>0{$2=$2+x7($0,16);}^$2+x2($0,0);',
            '$2:=x7($0,0)+x7($0,0);$3:=$1>0&&x7($0,16)>0;^$2+i($3)+x2($0,0);',
        ):
            src='@1(ii)i{'+body+'}'+main
            self.check(src,[((),(0,b'77\n15\n',b'')),(('a',),(70,b'77\n',TRAP+b'buffer access out of bounds\n'))],packed=True)

    def test_nested_write_value_and_first_trap(self):
        # The prospective target is invalid, but the value expression
        # traps on a different valid short buffer before the target check.
        src='''@1(ii)i{
 $2:=x8($0,0,x7($1,99));
 ^$2+x7($0,0)+x2($0,0);
}
@0()i{$0:=x0(16);$1:=x0(8);?x10()==1{x4($0);}!77;!@1($0,$1);^0;}'''
        trap=70,b'77\n',TRAP+b'buffer access out of bounds\n'
        self.check(src,[((),trap),(('a',),trap)],packed=True)
        # A successful span probe does not eliminate the byte-value check.
        src='''@1(ii)i{
 $2:=x3($0,0,x7($1,0));
 ^$2+x7($0,0)+x2($0,0);
}
@0()i{$0:=x0(8);$1:=x0(8);x8($1,0,256);?x10()==1{x4($0);}!77;!@1($0,$1);^0;}'''
        self.check(src,[((),(70,b'77\n',TRAP+b'invalid buffer handle\n')),
                        (('a',),(70,b'77\n',TRAP+b'byte out of range\n'))])

    def test_alias_mutation_dynamic_offset_and_real_values(self):
        src='''@1(iii)i{
 $3:=x7($0,0)+1;
 x8($1,0,17);
 $4:=x7($0,0)+x2($0,0);
 $5:=x7($0,$2);
 ^$3+$4+$5;
}
@0()i{$0:=x0(16);x8($0,0,5);x8($0,8,2);!@1($0,$0,(x10()-1)*16);x4($0);^0;}'''
        self.check(src,[((),(0,b'57\n',b'')),(('a',),(70,b'',TRAP+b'buffer access out of bounds\n'))],packed=True)
        # Resize/free/reassign can never be crossed, even through an alias.
        for stmt,answer in (
            ('x4($1);',(70,b'',TRAP+b'invalid buffer handle\n')),
            ('x13($1,0);',(70,b'',TRAP+b'buffer access out of bounds\n')),
            ('$0=x0(8);',(0,b'10\n',b'')),
        ):
            src='@1(ii)i{$2:=x7($0,0)+x2($0,0);'+stmt+'^$2+x7($0,0)+x2($0,0);}'+'@0()i{$0:=x0(8);x8($0,0,5);!@1($0,$0);^0;}'
            self.check(src,[((),answer)],grouped=False)
        # A residual call may perform an indirect release; never cross it.
        src='''@2(ii)i{?x10()<$1{^@2($0,$1-1);}x4($0);^0;}
@1(i)i{$1:=x7($0,0)+x2($0,0);@2($0,3);^$1+x7($0,0)+x2($0,0);}
@0()i{$0:=x0(8);x8($0,0,5);!@1($0);^0;}'''
        self.check(src,[((),(70,b'',TRAP+b'invalid buffer handle\n'))],grouped=False)

    def test_bitwise_f64_mixed_records_and_unaligned_stores(self):
        # All data is raw. Three unaligned word loads and two stores into
        # an existing buffer use exact move instructions, even for sNaN.
        src='''@1(i)i{
 $1:=x16($0,1);$2:=x16($0,9);$3:=x16($0,17);
 x17($0,25,$1);x17($0,33,$2);x17($0,41,$3);
 ^x7($0,25)+x7($0,33)+x7($0,41);
}
@0()i{$0:=x0(64);x8($0,1,9218868437227405603);x8($0,9,-9223372036854775808);x8($0,17,1);
 @1($0);!x7($0,25);!x7($0,33);!x7($0,41);x4($0);^0;}'''
        self.check(src,[((),(0,b'9218868437227405603\n-9223372036854775808\n1\n',b''))],packed=True)
        # Mixed fields after transferred ownership; exact normal type rules.
        typed=''':names
@1(n:i)r(idb){^r(idb)(n,2.25,T);}
using sample:=@1(7);
x:=sample[0]+i(sample[1])+i(sample[2]);!x;'''
        self.check(typed,[((),(0,b'10\n',b''))],ownership='checked',packed=True)

    def test_parallel_map_gate_and_ineligible_batch_fallback(self):
        src='@7(ii)i=$0+$1 @0()i{$0:=x0(16);x21(7,$0,2,5,2);$1:=x7($0,0)+x7($0,8)+x2($0,0);!$1;x4($0);^0;}'
        self.check(src,[((),(0,b'16\n',b''))],grouped=False,c=False)
        p=self.d/'p.cicada';p.write_text('@0()i{$0:=x0(16);x8($0,0,5);x8($0,8,6);$1:=x7($0,0)+x7($0,8)+x2($0,0);!$1;x4($0);^0;}')
        old=self.d/'old';new=self.d/'new'
        self.cli('build',p,'-O3','-o',old)
        self.cli('build',p,'-O3','--batch-workers','4','-o',new)
        self.assertEqual(old.read_bytes(),new.read_bytes())
        self.assertEqual(subprocess.check_output([new]),b'16\n')

if __name__=='__main__':unittest.main()
