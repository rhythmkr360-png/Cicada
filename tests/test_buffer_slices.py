"""Native Linux checked-buffer loop caching, with exact checked fallback tests."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'niral.py'
CACHE_LOOPS = 'buffer_slice_cache_loops'
CACHED_ACCESSES = 'buffer_slice_cached_accesses'
SPAN_LOOPS = 'proved_buffer_range_loops'
SPAN_ACCESSES = 'proved_buffer_range_accesses'
NATIVE = (sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64', 'amd64'))

BUFFER_CASE = """
@1(i)i{
 $1:=0;$2:=1;
 ~$1<2{
  !x1($0);
  !x17($0,$2,-0.0);
  !x7($0,$2);
  !1.0/x16($0,$2);
  !x3($0,$2+7,255);
  !x2($0,$2+7);
  !x8($0,$2,(-9223372036854775808));
  $1=$1+1;$2=$2+8;
 }
 ^0;
}
@0()i{$0:=x0(17);@1($0);!x7($0,9);x4($0);^0;}
"""
BUFFER_EXPECTED = (b'17\n0\n-9223372036854775808\n-inf\n255\n255\n'
                   b'-9223372036854775808\n') * 2 + b'-9223372036854775808\n'

DORMANT = """
@0()i{
 $0:=x10()-1;$1:=0;
 ~$1<$0{!x7($0,$1);$1=$1+1;}
 ~$1<3{!$1;?$1==$0+7{!x7($0,$1);}$1=$1+1;}
 !42;^0;
}
"""

PARTIAL = """
@0()i{
 $0:=x0(16);$1:=0;
 ~$1<9223372036854775807{
  !100+$1;!x7($0,$1);x8($0,$1,99);$1=$1+8;
 }
 ^0;
}
"""

AFTER_WIDE = """
@0()i{
 $0:=x0(8);$1:=0;
 ~$1<1{
  !x1($0);!x8($0,0,42);!x1($0);!x2($0,7);
  !x7($0,1);
  $1=$1+1;
 }
 ^0;
}
"""

DEFER_ARGS = """
@1(ii)i{!$0;^$1;}
@0()i{
 $0:=x10()-1;$1:=0;
 ~$1<x10(){!10;!x3($0,@1(20,-1),@1(30,256));$1=$1+1;}
 ^0;
}
"""

MAKE_VALID_LATE = """
@0()i{
 $0:=x10()+1;$1:=0;
 ~$1<2{
  $2:=x0(1);x3($2,0,70+$1);
  ?$1>0{!x2($0,0);}
  $1=$1+1;
 }
 ^0;
}
"""

NESTED = """
@0()i{
 $0:=x0(16);$1:=x0(16);
 x8($0,0,11);x8($0,8,12);x8($1,0,21);x8($1,8,22);
 $2:=0;
 ~$2<2{
  $3:=$0;?$2==1{$3=$1;}
  $4:=0;~$4<16{!x7($3,$4);$4=$4+8;}
  $2=$2+1;
 }
 ^0;
}
"""

RESIZE = """
@2(i)i{x13($0,16);x8($0,8,87);^0;}
@1(i)i{@2($0);^0;}
@0()i{
 $0:=x0(8);$1:=$0;$2:=0;
 x8($0,0,43);
 ~$2<16{
  !x7($0,$2);
  ?$2==0{@1($1);}
  $2=$2+8;
 }
 ^0;
}
"""

FREE_IN_GUARD = """
@1(ii)b{?$1>0{x4($0);}^$1<2;}
@0()i{
 $0:=x0(16);$1:=$0;$2:=0;
 ~@1($1,$2){!$2;!x7($0,$2*8);$2=$2+1;}
 ^0;
}
"""

HANDLE_CHANGE = """
@0()i{
 $0:=x0(8);x8($0,0,61);
 $1:=x0(8);x8($1,0,71);$2:=0;
 ~$2<2{!x7($0,0);$0=$1;$2=$2+1;}
 ^0;
}
"""

WRAP = """
@0()i{
 $0:=x0(8);$1:=9223372036854775807;$2:=0;
 ~$2<2{!$2;!x7($0,$1+1);$2=$2+1;}
 ^0;
}
"""


SPAN_VALID = """
@0()i{
 $0:=x0(17);x3($0,0,99);x8($0,1,3);x8($0,9,-5);
 $1:=1;
 ~$1<17{
  !x8($0,$1,x7($0,$1)+5);
  $1=$1+8;
 }
 !x2($0,0);!x7($0,1);!x7($0,9);^0;
}
"""

SPAN_PARTIAL_WORD = """
@0()i{
 $0:=x0(15);$1:=0;
 ~$1<15{!100+$1;!x7($0,$1);$1=$1+8;}
 ^0;
}
"""

SPAN_UNEVEN_BUT_VALID = """
@0()i{
 $0:=x0(16);x8($0,0,17);x8($0,8,29);$1:=0;
 ~$1<15{!x7($0,$1);$1=$1+8;}
 ^0;
}
"""

SPAN_BYTE_RANGE = """
@0()i{
 $0:=x0(2);$1:=0;
 ~$1<2{!x3($0,$1,$1+255);$1=$1+1;}
 ^0;
}
"""

SPAN_INVALID_HANDLE = """
@0()i{
 $0:=x10()-1;$3:=x10()-1;$4:=x10()+8;$1:=0;
 ~$1<$3{!x7($0,$1);$1=$1+8;}
 ~$1<16{!$1;?$1==$4{!x7($0,$1);}$1=$1+8;}
 !42;^0;
}
"""


def counted_word_row(size, first, bound, *, offset=1, inclusive=True, reverse=False):
    """Same control shape as the terrain row: logical column and byte offset advance separately."""
    compare = '<=' if inclusive else '<'
    moves = '$3=$3+8;$1=$1+1;' if reverse else '$1=$1+1;$3=$3+8;'
    return f"""
@0()i{{
 $0:=x0({size});$1:={first};$2:={bound};$3:={offset};
 ~$1{compare}$2{{
  !$1;!x8($0,$3,$1);{moves}
 }}
 ^0;
}}
"""


@unittest.skipUnless(NATIVE, 'requires native Linux x86-64 checked buffers')
class BufferSlices(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.src = self.d / 'probe.nr'

    def command(self, *args):
        return subprocess.run([sys.executable, '-B', str(CLI), *map(str, args)],
                              capture_output=True, timeout=20)

    def source(self, text):
        self.src.write_text(text, encoding='utf-8')

    def report(self, *flags):
        p = self.command('opt-report', self.src, '-O', '3', *flags)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)['counts']

    def run_probe(self, opt, *flags):
        p = self.command('run', self.src, '-O', opt, *flags)
        return p.returncode, p.stdout, p.stderr

    def assert_modes(self, want):
        self.assertEqual(self.run_probe('3'), want)
        self.assertEqual(self.run_probe('0'), want)
        self.assertEqual(self.run_probe('3', '--no-hoist-buffer-ranges'), want)

    def assert_cache(self, on):
        counts = self.report()
        if on:
            self.assertGreater(counts.get(CACHE_LOOPS, 0), 0, counts)
            self.assertGreater(counts.get(CACHED_ACCESSES, 0), 0, counts)
        else:
            self.assertEqual(counts.get(CACHE_LOOPS, 0), 0, counts)
            self.assertEqual(counts.get(CACHED_ACCESSES, 0), 0, counts)

    def test_cache_warms_for_checked_mixed_unaligned_loads_and_stores(self):
        self.source(BUFFER_CASE)
        self.assert_cache(True)
        self.assert_modes((0, BUFFER_EXPECTED, b''))
        counts = self.report('--no-hoist-buffer-ranges')
        self.assertEqual(counts.get(CACHE_LOOPS, 0), 0, counts)
        self.assertEqual(counts.get(CACHED_ACCESSES, 0), 0, counts)
        counts = self.report('--no-inline-buffers')
        self.assertEqual(counts.get(CACHED_ACCESSES, 0), 0, counts)
        self.assertEqual(counts.get(SPAN_ACCESSES, 0), 0, counts)
        self.assertEqual(self.run_probe('3', '--no-inline-buffers'), (0, BUFFER_EXPECTED, b''))

    def test_lazy_cache_preserves_empty_loop_and_false_access_on_invalid_handle(self):
        self.source(DORMANT)
        self.assert_cache(True)
        self.assert_modes((0, b'0\n1\n2\n42\n', b''))

    def test_cache_waits_for_first_access_even_if_handle_becomes_valid_later(self):
        self.source(MAKE_VALID_LATE)
        self.assert_cache(False)  # The compiler deliberately leaves allocating loops alone.
        self.assert_modes((0, b'71\n', b''))

    def test_store_validation_follows_all_argument_effects(self):
        self.source(DEFER_ARGS)
        self.assert_modes((70, b'10\n20\n30\n', b'Niral trap: invalid buffer handle\n'))

    def test_cached_handle_still_checks_every_offset_and_width(self):
        for text, stdout in ((AFTER_WIDE, b'8\n42\n8\n0\n'),
                             (WRAP, b'0\n')):
            with self.subTest(text=text):
                self.source(text)
                self.assert_cache(True)
                self.assert_modes((70, stdout, b'Niral trap: buffer access out of bounds\n'))

    def test_nested_row_reentry_uses_current_handle(self):
        self.source(NESTED)
        self.assert_cache(True)
        self.assert_modes((0, b'11\n12\n21\n22\n', b''))

    def test_transitive_alias_resize_uses_checked_path(self):
        self.source(RESIZE)
        self.assert_cache(False)
        self.assert_modes((0, b'43\n87\n', b''))

    def test_loop_condition_can_free_cached_buffer(self):
        self.source(FREE_IN_GUARD)
        self.assert_cache(False)
        self.assert_modes((70, b'0\n0\n1\n', b'Niral trap: invalid buffer handle\n'))

    def test_reassignment_cannot_use_original_handle(self):
        self.source(HANDLE_CHANGE)
        self.assert_cache(False)
        self.assert_modes((0, b'61\n71\n', b''))


    def assert_span(self):
        counts = self.report()
        self.assertGreater(counts.get(SPAN_LOOPS, 0), 0, counts)
        self.assertGreater(counts.get(SPAN_ACCESSES, 0), 0, counts)

    def test_proved_span_load_store_nested_same_cell(self):
        self.source(SPAN_VALID)
        self.assert_span()
        for flag in ('--no-hoist-buffer-ranges', '--no-inline-buffers'):
            counts = self.report(flag)
            self.assertEqual(counts.get(SPAN_LOOPS, 0), 0, counts)
            self.assertEqual(counts.get(SPAN_ACCESSES, 0), 0, counts)
        self.assert_modes((0, b'8\n0\n99\n8\n0\n', b''))

    def test_span_failure_preserves_prefix_and_noncongruent_end(self):
        for text, expected in (
            (PARTIAL, (70, b'100\n0\n108\n0\n116\n', b'Niral trap: buffer access out of bounds\n')),
            (SPAN_PARTIAL_WORD, (70, b'100\n0\n108\n', b'Niral trap: buffer access out of bounds\n')),
            (SPAN_UNEVEN_BUT_VALID, (0, b'17\n29\n', b'')),
        ):
            with self.subTest(text=text):
                self.source(text)
                self.assert_span()
                self.assert_modes(expected)

    def test_span_byte_stores_keep_value_check(self):
        self.source(SPAN_BYTE_RANGE)
        self.assert_span()
        self.assert_modes((70, b'255\n', b'Niral trap: byte out of range\n'))

    def test_span_probe_is_nontrapping_and_no_access_before_first_iteration(self):
        self.source(SPAN_INVALID_HANDLE)
        self.assert_span()
        self.assert_modes((0, b'0\n8\n42\n', b''))


    def test_paired_counter_exclusive_inclusive_and_reversed_increments(self):
        for inclusive, bound, reverse in ((True, 9, False), (False, 10, True)):
            with self.subTest(inclusive=inclusive, reverse=reverse):
                self.source(counted_word_row(25, 7, bound, inclusive=inclusive, reverse=reverse))
                self.assert_span()
                self.assert_modes((0, b'7\n7\n8\n8\n9\n9\n', b''))

    def test_paired_counter_prefix_overflow_and_negative_fallback(self):
        error = b'Niral trap: buffer access out of bounds\n'
        for size, first, bound, offset, expected in (
            (24, 7, 9, 1, (70, b'7\n7\n8\n8\n9\n', error)),
            (24, -2, 0, 0, (0, b'-2\n-2\n-1\n-1\n0\n0\n', b'')),
            (8, (1 << 63) - 2, (1 << 63) - 1, 0,
             (70, b'9223372036854775806\n9223372036854775806\n9223372036854775807\n', error)),
            (8, 0, 1, (1 << 63) - 1, (70, b'0\n', error)),
        ):
            with self.subTest(size=size, first=first, bound=bound, offset=offset):
                self.source(counted_word_row(size, first, bound, offset=offset))
                self.assert_span()
                self.assert_modes(expected)


if __name__ == '__main__':
    unittest.main()
