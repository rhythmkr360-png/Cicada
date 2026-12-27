"""Functional compatibility of repeated styles, draw validation and budgets."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


@unittest.skipUnless(NODE, 'Node required')
class StageDrawTests(unittest.TestCase):
    def check(self, case):
        result = subprocess.run([NODE, ROOT / 'tests/stage_draw_contract.mjs', case],
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr.decode())

    def test_all_positions_reject_nonfinite_and_out_of_range_without_drawing(self):
        self.check('validation')

    def test_cached_strings_preserve_color_clamps_and_every_canvas_assignment(self):
        self.check('style')

    def test_frame_ownership_active_handler_and_attempt_budget_not_cached(self):
        self.check('guards')
