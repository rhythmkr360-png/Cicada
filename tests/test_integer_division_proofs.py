"""Dynamic i64 division must be exactly as checked as the reference backend."""
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import niral
from native_x64 import generate

MIN = -(1 << 63)
MAX = (1 << 63) - 1
U32 = (1 << 32) - 1


@unittest.skipUnless(sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64', 'amd64'),
                     'Linux x64 runtime required')
class DynamicDivisionTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = Path(td.name)

    def check(self, source, stdout, trap=None):
        path = self.d / 'main.nr'
        path.write_text(source)
        expected = (70 if trap else 0, stdout, 'Niral trap: ' + trap + '\n' if trap else '')
        reports = {}
        for label,level,enabled in (('0','0',False),('2','2',True),('3','3',True),('default3','3',False)):
            # Reparse each time so no optimizer metadata can leak across builds.
            fs, _ = niral.load(path)
            report = {}
            code = generate(fs, target='linux-x64', opt=level, report=report,prove_division_ranges=enabled)
            exe = self.d / ('main-' + label)
            exe.write_bytes(code)
            exe.chmod(0o755)
            run = subprocess.run([str(exe)], text=True, capture_output=True, timeout=5)
            self.assertEqual((run.returncode, run.stdout, run.stderr), expected, level)
            reports[label] = report
            if not enabled:
                self.assertFalse(any(k.startswith('proved_div') or k in ('proved_u16_divisions', 'proved_u32_divisions') for k in report))
        return reports

    def test_flag_is_explicit_and_rejects_unsupported_build_modes(self):
        path = self.d / "main.nr"
        path.write_text("@0()i=42")
        for flags in (("-O", "0"), ("--target", "windows-x64"), ("--freestanding",)):
            result = subprocess.run([sys.executable, str(ROOT/"niral.py"), "build", str(path),
                                     "-o", str(self.d/"out"), "--prove-division-ranges", *flags],
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertIn("requires normal Linux x64 with -O2 or -O3", result.stderr)
            self.assertFalse((self.d/"out").exists())

    def test_wrapping_absolute_value_hole_survives_loop_and_swap(self):
        source = """@1(ii)i{
 ?$1==0{^73;}
 ?$1<0{$1=-$1;}
 $2:=0;~$2<2{!$0/$1;!$0%$1;$2=$2+1;}^0;}
@0()i{$0:=x10()-1;@1(-9223372036854775808+$0,-9223372036854775808+$0);
 @1(-11+$0,-3+$0);@1(-11+$0,3+$0);!@1(7+$0,$0);^0;}"""
        for level, report in self.check(source, '1\n0\n'*2+'-3\n-2\n'*4+'73\n').items():
            if level in ('2','3'):
                self.assertGreaterEqual(report.get('proved_divisor_nonzero', 0), 2)
                self.assertGreaterEqual(report.get('proved_division_no_overflow', 0), 2)
                self.assertNotIn('proved_u32_divisions', report)

    def test_unsigned_32_requires_both_whole_values_and_zero_is_checked(self):
        source = """@1(ii)i{
 ?0>$0||$0>4294967295||$1<0||4294967295<$1{^99;}
 !$0/$1; !$0%$1; ^0;}
@0()i{$0:=x10()-1;!@1(4294967295+$0,1+$0);!@1(4294967295+$0,2147483648+$0);
 !@1(4294967296+$0,1+$0);!@1(9+$0,4294967296+$0);!@1(3+$0,-1+$0);^0;}"""
        reports = self.check(source, '4294967295\n0\n0\n1\n2147483647\n0\n99\n99\n99\n')
        for level in ('2', '3'):
            self.assertGreaterEqual(reports[level].get('proved_u32_divisions', 0), 2)
        # Proving width alone does not prove the denominator nonzero.
        bad = source[:source.index('@0')] + '@0()i{$0:=x10()-1;!@1(77+$0,$0);^0;}'
        self.check(bad, '', 'division by zero')

    def test_unsigned_16_proves_both_operands_and_zero_paths(self):
        cases = ((65535, 1, 65535, 0), (65535, 256, 255, 255),
                 (65534, 65535, 0, 65534), (65536, 1, 99, None), (1, 65536, 99, None))
        root = ("@1(ii)i{?$0<0||$0>65535||$1<0||$1>65535{^99;}!$0/$1;!$0%$1;^0;}"
                "@0()i{$0:=x10()-1;")
        source = root + ''.join(f'!@1({a}+$0,{b}+$0);' for a,b,_,_ in cases) + '^0;}'
        expected = ''.join(f'{q}\n{r}\n0\n' if r is not None else f'{q}\n' for _,_,q,r in cases)
        reports = self.check(source, expected)
        for level in ('2', '3'):
            self.assertGreaterEqual(reports[level].get('proved_u16_divisions', 0), 2)
            self.assertNotIn('proved_u32_divisions', reports[level])
        self.check(root+'!@1(77+$0,$0);^0;}', '', 'division by zero')
        rem = root.replace('!$0/$1;', '') + '!@1(77+$0,$0);^0;}'
        self.check(rem, '', 'remainder by zero')

    def test_signed_traps_side_effect_order_and_non_trapping_remainder(self):
        root = '@1(i)i{!$0;^$0;}@2(ii)i{?$1==0{^9;}^$0'
        bad = root + '/$1;}@0()i{$0:=x10()-1;!@2(@1(-9223372036854775808+$0),@1(-1+$0));^0;}'
        self.check(bad, f'{MIN}\n-1\n', 'division overflow')
        self.check(bad.replace('^$0/$1', '^$0%$1'), f'{MIN}\n-1\n0\n')
        self.check('@1(ii)i{?$0==-9223372036854775808{^0;}^$0%$1;}'
                   '@0()i{$0:=x10()-1;!@1(7+$0,$0);^0;}', '', 'remainder by zero')
        large = '@1(ii)i{?$1<=0{^0;}!$0/$1;!$0%$1;^0;}@0()i{$0:=x10()-1;'
        self.check(large+'@1(9223372036854775807+$0,4294967296+$0);'
                   '@1(-9223372036854775808+$0,1+$0);^0;}',
                   '2147483647\n4294967295\n'+str(MIN)+'\n0\n')

    def test_branch_mutation_and_backedge_forget_old_nonzero(self):
        src = '@1(ii)i{?$1==0{^7;}~$0>0{!$0/$1;$1=$1-1;$0=$0-1;}^0;}'
        self.check(src+'@0()i{$0:=x10();!@1($0+1,$0);^0;}', '2\n', 'division by zero')
        src = '@1(ii)i{?$1==0{^7;}?$0>0{$1=$0-1;}^$0%$1;}'
        self.check(src+'@0()i{$0:=x10();!@1($0,$0);^0;}', '', 'remainder by zero')
        # The else path after && is not evidence both predicates were false;
        # mutating a denominator after an inline return must not leak facts.
        src = '@1(ii)i{?$1==0&&$0==0{^7;}^$0/$1;}'
        self.check(src+'@0()i{$0:=x10();!@1($0,$0-1);^0;}', '', 'division by zero')

    def test_checked_byte_loads_prove_narrow_without_removing_buffer_traps(self):
        code = """@1(ii)i{$2:=x2($0,$1);?$2==0{^0;}
 ^(x2($0,1)*255+$2/2)/$2;}
 @0()i{$0:=x0(3);x3($0,0,3);x3($0,1,2);!@1($0,0);!@1($0,2);x4($0);^0;}"""
        reports = self.check(code, '170\n0\n')
        for level in ('2','3'):
            self.assertGreaterEqual(reports[level].get('proved_u16_divisions',0),1)
        # A narrow result is a postcondition of a successful checked load.
        # The original bounds trap must still occur before any division.
        self.check(code.replace('!@1($0,2);', '!@1($0,3);'), '170\n', 'buffer access out of bounds')

    def test_loop_reuses_quotients_only_until_write_or_branch(self):
        source = """@1(ii)i{
 $2:=0;
 ~$2<$1{
  !$0/2;!1+$0/2;!2+$0/2;
  $0=$0+3;
  !$0/2;!1+$0/2;!2+$0/2;
  ?$2==0{$0=-$0;!$0/2;!1+$0/2;!2+$0/2;}
  !$0/2;
  $2=$2+1;
 }
 ^0;}
@0()i{$0:=x10()-1;@1(-5+$0,2+$0);^0;}"""
        output = "-2\n-1\n0\n-1\n0\n1\n1\n2\n3\n1\n1\n2\n3\n2\n3\n4\n2\n"
        reports = self.check(source, output)
        self.assertEqual(reports['3']['cached_integer_quotients'], 3)
        self.assertEqual(reports['3']['reused_integer_quotients'], 6)
        self.assertNotIn('cached_integer_quotients', reports['2'])
        self.assertNotIn('cached_integer_quotients', reports['default3'])

    def test_contextual_constant_division_respects_sign_and_trap_order(self):
        source = """@1(ii)i{
 ~$1>0{
  ?$0>=0{!$0/2;!$0/2;!$0/2;}:{
   !$0%8;!$0%8;!$0%8;
  }
  $1=$1-1;
 }
 ^0;}
@0()i{$0:=x10()-1;@1(9+$0,1+$0);@1(-11+$0,1+$0);
 @1(-9223372036854775808+$0,1+$0);^0;}"""
        reports = self.check(source, '4\n'*3+'-3\n'*3+'0\n'*3)
        self.assertGreaterEqual(reports['3'].get('proved_constant_dividends', 0), 1)
        trap = """@1(ii)i{~$1>0{!77;!x2(0,0)+$0/2;!$0/2;!$0/2;$1=$1-1;}^0;}
@0()i{$0:=x10();@1($0,$0);^0;}"""
        self.check(trap, '77\n', 'invalid buffer handle')

    def test_wide_unsigned_and_signed_input_grids(self):
        # Unknown args never qualify for narrow division. Exercise extremes
        # of both limbs and every sign case, including large remainders.
        values = [MIN,MIN+1,-(1<<32)-1,-(1<<31),-1,0,1,2,(1<<31)-1,1<<31,U32,1<<32,MAX]
        source = '@1(ii)i{!$0/$1;!$0%$1;^0;}@0()i{$0:=x10()-1;'
        expected = []
        for a in values:
            for b in values:
                if b == 0 or a == MIN and b == -1: continue
                source += f'@1({a}+$0,{b}+$0);'
                q = (abs(a)//abs(b)) * (-1 if (a < 0) != (b < 0) else 1)
                expected += [str(q), str(a-q*b)]
        reports = self.check(source+'^0;}','\n'.join(expected)+'\n')
        self.assertNotIn('proved_u32_divisions', reports['2'])
        self.assertNotIn('proved_u32_divisions', reports['3'])


if __name__ == '__main__':
    unittest.main()
