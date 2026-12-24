"""Correctness gates for the CPU ray-tracing benchmark; no timing thresholds."""
import importlib.util
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'benchmarks' / '3d' / 'bench_scene.py'
spec = importlib.util.spec_from_file_location('niral_bench_scene', SCRIPT)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def renderer_output(pixels):
    """Build the on-wire RGB24 values plus *signed* rolling checksum."""
    h = 0
    for pixel in pixels:
        h = (h * 31 + pixel) % (1 << 64)
    if h >= 1 << 63:
        h -= 1 << 64
    return '\n'.join(map(str, [*pixels, h])) + '\n'


def have_tool(env, default):
    cmd = shlex.split(os.environ.get(env, default))
    return bool(cmd and shutil.which(cmd[0]))


NATIVE = (sys.platform.startswith('linux')
          and platform.machine().lower() in ('x86_64', 'amd64')
          and have_tool('CC', 'gcc'))


class PixelValidation(unittest.TestCase):
    def test_decodes_rgb_order_and_signed_checksum(self):
        pix = [0x123456] + [0xFFFFFF] * 10
        wire = renderer_output(pix)
        expected = int(wire.splitlines()[-1])
        self.assertLess(expected, 0, 'fixture must exercise signed wrapping')
        self.assertEqual(bench.decode(wire, 11, 1),
                         (bytes.fromhex('123456') + b'\xff' * 30, expected))

    def test_rejects_bad_render_streams(self):
        for text in ('1\n', '16777216\n16777216\n', '-1\n-1\n',
                     '1\n0\n', 'no pixel\n0\n', '1\n1\n77\n'):
            with self.subTest(text=text):
                with self.assertRaises((ValueError, RuntimeError)):
                    bench.decode(text, 1, 1)

    def test_different_rgb_with_equal_rolling_checksum_rejected(self):
        a = renderer_output([1, 32])
        b = renderer_output([2, 1])
        rgb, checksum = bench.decode(a, 2, 1)
        self.assertEqual(checksum, bench.decode(b, 2, 1)[1])
        with self.assertRaises((ValueError, RuntimeError)):
            bench.validate_render(b, 2, 1, expected_rgb=rgb)


class MeasurementProtocol(unittest.TestCase):
    def test_interleaves_implementations_without_dropping_a_round(self):
        names = ['Niral_O3', 'Rust_O3', 'C_O3']
        rows = list(bench.round_orders(names, 6))
        self.assertEqual(len(rows), 6)
        for row in rows:
            self.assertCountEqual(row, names)
        # All three occupy the first, middle and last spots in a full cycle.
        for column in zip(*rows):
            self.assertCountEqual(column, names * 2)

    def test_warmups_excluded_and_each_timed_round_has_every_measurement(self):
        names = ['N', 'R', 'C']
        cmds = {k: [k] for k in names}
        calls = []

        def run(cmd):
            calls.append(cmd[0])
            return '17\n'

        rows = bench.measure(cmds, 17, 4, 1, run=run)
        self.assertEqual(len(rows), 4)
        self.assertEqual(len(calls), 5 * len(names))
        self.assertEqual(calls[len(names):], [k for row in rows for k in row['order']])
        for row in rows:
            self.assertCountEqual(row['order'], names)
            self.assertCountEqual(row['ms'], names)
            self.assertTrue(all(ms >= 0 for ms in row['ms'].values()))

    def test_checksum_verified_on_every_timed_run(self):
        it = iter(['3\n', '4\n', '3\n'])
        with self.assertRaises((ValueError, RuntimeError)):
            bench.measure({'N': ['executable']}, 3, 3, 0, run=lambda _: next(it))


@unittest.skipUnless(NATIVE, 'requires native Linux x86-64 and gcc/clang')
class RayTracerCLI(unittest.TestCase):
    def test_missing_rustc_does_not_silently_publish_two_language_results(self):
        with tempfile.TemporaryDirectory() as td:
            cmd = [sys.executable, str(SCRIPT), '--width', '2', '--height', '1',
                   '--runs', '3', '--output', td]
            env = dict(os.environ, RUSTC=str(Path(td) / 'definitely-no-rustc'))
            run = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=30)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('rust', run.stderr.lower())
            self.assertFalse((Path(td) / 'benchmark-results.json').exists())

    def test_equal_checksum_pixel_mismatch_aborts_before_measurement(self):
        # Stand in for just the Rust compiler. Emit an executable which disagrees
        # with *two* real C/Niral reference pixels, but preserves their checksum.
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            rustc = work / 'rustc'
            fake_output = renderer_output([5267571 + 1, 7965855 - 31])
            self.assertEqual(fake_output.splitlines()[-1], '171260556')
            exe_text = ('#!' + sys.executable + '\n'
                        + 'import sys\n'
                        + f'print({fake_output!r}, end="") if "pixels" in sys.argv '
                          'else print(171260556)\n')
            rustc.write_text(
                '#!' + sys.executable + '\nimport pathlib,sys\n'
                'if "-o" in sys.argv:\n'
                '    out=pathlib.Path(sys.argv[sys.argv.index("-o")+1])\n'
                f'    out.write_text({exe_text!r})\n'
                '    out.chmod(0o700)\n'
                'else:\n    print("rustc synthetic version (benchmark negative test)")\n',
                encoding='utf-8')
            rustc.chmod(0o700)
            out = work / 'result'
            out.mkdir()
            old_report = b'{"previous_success": true}\n'
            (out / 'benchmark-results.json').write_bytes(old_report)
            argv = [str(SCRIPT), '--width', '2', '--height', '1', '--runs', '3',
                    '--skip-o0', '--warmups', '0', '--output', str(out)]
            with mock.patch.dict(os.environ, RUSTC=str(rustc)), \
                 mock.patch.object(sys, 'argv', argv), \
                 mock.patch.object(bench, 'measure') as timing:
                with self.assertRaisesRegex((RuntimeError, ValueError), '(?i)pixel|rgb'):
                    bench.main()
                timing.assert_not_called()
            self.assertEqual((out / 'benchmark-results.json').read_bytes(), old_report)
            self.assertFalse((out / 'Niral-3D-Render.png').exists())

    @unittest.skipUnless(have_tool('RUSTC', 'rustc'), 'requires rustc')
    def test_real_niral_rust_and_c_identical_render_and_raw_samples(self):
        # Deliberately odd, non-square resolution. Golden RGB digest is from
        # the original v0.7 C scene, not from the Rust port or timing report.
        golden = 'f72c4c2c432a566ac317ea8e99e74853ca78f6a36e5d0cfe09ee80a0ccf9b6b4'
        for hardware in (False, True):
            with self.subTest(hardware=hardware), tempfile.TemporaryDirectory() as td:
                out = Path(td)
                args = [sys.executable, str(SCRIPT), '--width', '13', '--height', '7',
                        '--runs', '3', '--warmups', '0', '--output', td]
                if hardware:
                    args.extend(['--hardware-sqrt', '--skip-o0'])
                cp = subprocess.run(args, capture_output=True, text=True, timeout=90)
                self.assertEqual(cp.returncode, 0, cp.stderr)
                report = json.loads((out / 'benchmark-results.json').read_text())
                self.assertIs(report['exact_pixel_match'], True)
                self.assertEqual(report['pixels_compared'], 91)
                self.assertEqual(report['rgb24_sha256'], golden)
                self.assertEqual(report['checksum_signed_i64'], 903585995735789004)
                labels = {'Niral_O3', 'Rust_O3', 'C_O3'}
                if not hardware:
                    labels.add('Niral_O0')
                times, rounds = report['measurements_ms'], report['rounds']
                self.assertEqual(set(times), labels)
                self.assertEqual(set(report['verified_configurations']), labels)
                self.assertEqual(len(rounds), 3)
                for k in labels:
                    self.assertEqual(times[k], [row['ms'][k] for row in rounds])
                    self.assertEqual(report['median_ms'][k], statistics.median(times[k]))
                self.assertAlmostEqual(report['niral_to_rust_elapsed_ratio'],
                        statistics.median(times['Niral_O3']) / statistics.median(times['Rust_O3']))
                self.assertEqual(report['sqrt_algorithm'], 'hardware' if hardware else 'scaled Newton')
                flags = report['compiler_flags']
                self.assertEqual('nr_hw_sqrt' in flags['Rust_O3'], hardware)
                self.assertEqual('-DNR_HW_SQRT' in flags['C_O3'], hardware)
                self.assertTrue((out / 'Niral-3D-Render.png').is_file())


if __name__ == '__main__':
    unittest.main()
